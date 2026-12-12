"""What a failed update leaves behind: the running app, the Compose file and the report."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from typing import Any
from unittest import mock

from tests.update_from_wud_helpers import UpdateFromWudRunnerTestCase, safe_name

from wudup.updater_lifecycle import StackLifecycleExecutor
from wudup.web_models import RunVerificationItem
from wudup.web_run_verification import verification_from_run_records
from wudup.web_runs import _event_from_row, _pending_update_from_row

# Keeps each container on the image its Compose file names, in the state that
# image is set to run in, the way a real `compose up` would.
TRACK_CONTAINERS_HOOK = r"""#!/usr/bin/env bash
set -Eeuo pipefail
root="${FAKE_DOCKER_ROOT:?}"
file="$2"
shift 2
status=0
for service in "$@"; do
  [[ "$service" == -* || ! -f "$root/stacks/app/cids-$service.txt" ]] && continue
  cid="cid-$service"
  image="$(awk -v wanted="$service" '
    /^  [A-Za-z0-9_.-]+:/ {svc = $1; sub(/:$/, "", svc)}
    /^    image:/ && svc == wanted {print $2}' "$file")"
  safe="$(printf '%s' "$image" | sed 's/[^A-Za-z0-9._-]/_/g')"
  cp "$root/images/$safe.id" "$root/containers/$cid.image-id"
  printf '%s\n' "$image" > "$root/containers/$cid.image-ref"
  state="running|healthy|0|0"
  [[ -f "$root/images/$safe.state" ]] && state="$(cat "$root/images/$safe.state")"
  printf '/%s|%s\n' "$cid" "$state" > "$root/containers/$cid.summary"
  [[ "$*" == *--wait* && "$state" != running\|healthy* && "$state" != running\|none* ]] && status=1
done
exit "$status"
"""


class FailedUpdateTests(UpdateFromWudRunnerTestCase):
    def setUp(self) -> None:
        super().setUp()
        hook = self.fake_root / "post-up-hook"
        hook.write_text(TRACK_CONTAINERS_HOOK, encoding="utf-8")
        hook.chmod(0o755)

    # -- arranging ---------------------------------------------------------

    def tag_update(self) -> Path:
        """A pending app:1.0 -> app:2.0 update; the app runs 1.0."""
        return self._arrange("repo/app:1.0", "repo/app:2.0", "repo/app:1.0 tag=2.0\n")

    def same_tag_update(self) -> Path:
        """A pending app:latest -> app:latest update to a newer image."""
        return self._arrange("repo/app:latest", "repo/app:latest", "repo/app:latest\n")

    def _arrange(self, image: str, target: str, wud_line: str) -> Path:
        self.wud_file.write_text(wud_line, encoding="utf-8")
        self.wud_line = wud_line
        stack_dir = self.make_stack("app", [("app", image, "cid-app")])
        self.set_image_state(image, "old", "sha256:" + "a" * 64)
        self.set_image_after_pull(target, "new", "sha256:" + "b" * 64)
        self.set_container_image("cid-app", "old")
        return stack_dir

    def set_container_image(self, cid: str, image_id: str) -> None:
        (self.fake_root / "containers" / f"{cid}.image-id").write_text(
            f"{image_id}\n", encoding="utf-8"
        )

    def image_runs_as(self, image: str, state: str) -> None:
        """Set the status|health|restarts|exit code containers of an image reach."""
        (self.fake_root / "images" / f"{safe_name(image)}.state").write_text(
            f"{state}\n", encoding="utf-8"
        )

    def stack_flag(self, name: str) -> Path:
        flag = self.fake_root / "stacks" / "app" / name
        flag.write_text("", encoding="utf-8")
        return flag

    def use_native_wait(self) -> None:
        self.env["FAKE_COMPOSE_UP_WAIT"] = "1"

    # -- acting ------------------------------------------------------------

    def update(self, **options: Any) -> tuple[int, str]:
        runner = self.make_runner(db_path=self.db_path, **options)
        out = StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            status = runner.run()
        return status, out.getvalue()

    # -- asserting ---------------------------------------------------------

    def app_image(self) -> str:
        return (self.fake_root / "containers" / "cid-app.image-id").read_text().strip()

    def compose_image(self) -> str:
        text = (self.base / "app" / "docker-compose.yml").read_text(encoding="utf-8")
        return text.split("image: ", 1)[1].split()[0]

    def up_calls(self) -> list[str]:
        return [line for line in self.calls().splitlines() if " up -d " in line]

    def reports(self) -> dict[str, RunVerificationItem]:
        """Return what the apply panel and History show for each service."""
        summary = verification_from_run_records(
            [_pending_update_from_row(row) for row in self.db_rows("SELECT * FROM pending_updates")],
            [_event_from_row(row) for row in self.db_rows("SELECT * FROM update_events")],
        )
        return {item.service_name: item for item in summary.items}

    def assert_report(self, service: str = "app", **expected: str) -> None:
        report = self.reports()[service].model_dump()
        self.assertEqual({key: report[key] for key in expected}, expected)

    # -- failures before any container changed -------------------------------

    def test_failed_download_restores_the_file_and_leaves_the_app_alone(self) -> None:
        self.tag_update()
        self.stack_flag("pull_fail")

        status, output = self.update(allow_tag_updates=True)

        self.assertEqual(status, 1, output)
        self.assertEqual(self.compose_image(), "repo/app:1.0")
        self.assertEqual(self.app_image(), "old")
        self.assertNotRegex(self.calls(), r"compose .* (?:up -d|stop|start) ")
        self.assertIn("Stopped before changing any container", output)
        self.assertEqual(self.wud_file.read_text(encoding="utf-8"), self.wud_line)
        self.assert_report(
            image_status="failed",
            container_status="not_attempted",
            health_status="not_attempted",
            rollback_status="unchanged",
            summary="The update failed before the app was changed.",
        )

    def test_failed_same_tag_download_reports_the_app_unchanged(self) -> None:
        self.same_tag_update()
        self.stack_flag("pull_fail")

        status, output = self.update()

        self.assertEqual(status, 1, output)
        self.assertEqual(self.app_image(), "old")
        self.assert_report(
            image_status="failed",
            container_status="not_attempted",
            health_status="not_attempted",
            rollback_status="unchanged",
        )

    # -- failures after the app was recreated -------------------------------

    def test_rolled_back_update_says_so(self) -> None:
        for native_wait, health_status in ((False, "timed_out"), (True, "failed")):
            with self.subTest(native_wait=native_wait):
                self.tearDown()
                self.setUp()
                if native_wait:
                    self.use_native_wait()
                self.tag_update()
                self.image_runs_as("repo/app:2.0", "running|unhealthy|0|0")

                status, output = self.update(allow_tag_updates=True)

                self.assertEqual(status, 1, output)
                self.assertEqual(self.app_image(), "old")
                self.assertEqual(self.compose_image(), "repo/app:1.0")
                self.assert_report(
                    image_status="pulled",
                    container_status="recreated",
                    health_status=health_status,
                    rollback_status="rolled_back",
                    summary="The update failed and was rolled back to the previous version.",
                )

    def test_only_services_back_on_their_old_image_are_rolled_back(self) -> None:
        # Both services update; restoring the Compose file brings app's old tag
        # back, but worker's `latest` is now the image just downloaded.
        self.tag_update()
        self.wud_file.write_text(
            "repo/app:1.0 tag=2.0\nrepo/worker:latest\n", encoding="utf-8"
        )
        for path in (self.fake_root / "stacks" / "app").iterdir():
            path.unlink()
        (self.fake_root / "compose-runtime.tsv").unlink()
        self.make_stack(
            "app",
            [
                ("app", "repo/app:1.0", "cid-app"),
                ("worker", "repo/worker:latest", "cid-worker"),
            ],
        )
        self.set_image_state("repo/worker:latest", "old-worker")
        self.set_image_after_pull("repo/worker:latest", "new-worker")
        self.set_container_image("cid-worker", "old-worker")
        self.image_runs_as("repo/app:2.0", "running|unhealthy|0|0")

        status, output = self.update(allow_tag_updates=True)

        self.assertEqual(status, 1, output)
        worker_image = self.fake_root / "containers" / "cid-worker.image-id"
        self.assertEqual(self.app_image(), "old")
        self.assertEqual(worker_image.read_text(encoding="utf-8").strip(), "new-worker")
        self.assertIn("did not bring back the old image for: worker.", output)
        self.assert_report("app", rollback_status="rolled_back")
        self.assert_report(
            "worker",
            rollback_status="not_rolled_back",
            summary=(
                "The update failed and the app is still on the new version. "
                "Manual review needed."
            ),
        )

    def test_rollback_is_not_claimed_when_the_old_image_is_unknown(self) -> None:
        self.tag_update()
        (self.fake_root / "containers" / "cid-app.image-id").unlink()
        self.image_runs_as("repo/app:2.0", "running|unhealthy|0|0")

        status, output = self.update(allow_tag_updates=True)

        self.assertEqual(status, 1, output)
        self.assertIn("Rolled back to previous tag", output)
        self.assert_report(
            rollback_status="none",
            summary="Manual review needed.",
        )

    def test_failed_recreate_of_an_already_pulled_digest_is_not_a_health_failure(
        self,
    ) -> None:
        # Pinning a digest that is already pulled changes the image reference
        # but not the image ID, so the ID alone cannot show a recreate.
        self.use_native_wait()
        self.prepare_digest_pin_latest_update()
        for image in ("repo/app:latest", "repo/app@sha256:child"):
            self.set_image_state(image, "sha256:config", "sha256:index")
        self.set_container_image("cid-app", "sha256:config")
        (self.fake_root / "containers" / "cid-app.image-ref").write_text(
            "repo/app:latest\n", encoding="utf-8"
        )
        self.stack_flag("up_fail")

        status, stdout, stderr = self.run_direct(digest_pin_updates=True)

        self.assertEqual(status, 1, stdout + stderr)
        self.assertIn("up -d", self.calls())
        self.assert_report(container_status="failed", health_status="not_attempted")

    def test_interrupt_while_looking_for_health_checks_keeps_the_update(self) -> None:
        self.tag_update()

        with (
            mock.patch.object(
                StackLifecycleExecutor,
                "_services_without_healthcheck",
                side_effect=KeyboardInterrupt,
            ),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.update(allow_tag_updates=True)

        self.assertEqual(self.app_image(), "new")
        self.assertEqual(self.compose_image(), "repo/app:2.0")

    def test_failed_rollback_says_so(self) -> None:
        self.tag_update()
        self.image_runs_as("repo/app:2.0", "running|unhealthy|0|0")
        self.image_runs_as("repo/app:1.0", "running|unhealthy|0|0")

        status, output = self.update(allow_tag_updates=True)

        self.assertEqual(status, 1, output)
        self.assertIn("Rollback failed", output)
        self.assert_report(rollback_status="failed")

    def test_unhealthy_same_tag_update_reports_no_rollback(self) -> None:
        self.use_native_wait()
        self.same_tag_update()
        self.image_runs_as("repo/app:latest", "running|unhealthy|0|0")

        status, output = self.update()

        self.assertEqual(status, 1, output)
        self.assertEqual(self.app_image(), "new")
        self.assert_report(
            image_status="pulled",
            container_status="recreated",
            health_status="failed",
            rollback_status="none",
        )

    def test_container_that_never_started_is_a_failed_recreate(self) -> None:
        self.use_native_wait()
        self.same_tag_update()
        self.image_runs_as("repo/app:latest", "created|none|0|0")

        status, output = self.update()

        self.assertEqual(status, 1, output)
        self.assert_report(
            image_status="pulled",
            container_status="failed",
            health_status="not_attempted",
            rollback_status="none",
        )

    def test_failed_recreate_leaves_health_unchecked(self) -> None:
        for flag in ("up_fail", "ps_fail_after_up"):
            with self.subTest(flag=flag):
                self.tearDown()
                self.setUp()
                self.use_native_wait()
                self.same_tag_update()
                if flag == "up_fail":
                    self.stack_flag("up_fail")
                else:
                    # Docker stops answering, so nothing proves the recreate worked.
                    hook = self.fake_root / "post-up-hook"
                    hook.write_text(
                        '#!/usr/bin/env bash\n: > "$FAKE_DOCKER_ROOT/stacks/app/ps_fail"\nexit 1\n',
                        encoding="utf-8",
                    )

                status, output = self.update()

                self.assertEqual(status, 1, output)
                self.assert_report(
                    image_status="pulled",
                    container_status="failed",
                    health_status="not_attempted",
                )

    # -- what "healthy" was based on ----------------------------------------

    def test_app_without_a_health_check_is_not_reported_healthy(self) -> None:
        self.same_tag_update()
        self.image_runs_as("repo/app:latest", "running|none|0|0")

        status, output = self.update()

        self.assertEqual(status, 0, output)
        self.assertIn("No health check is defined for: app", output)
        self.assert_report(
            image_status="new_image_running",
            container_status="recreated",
            health_status="no_healthcheck",
        )
        self.assertFalse(self.reports()["app"].follow_up_needed)

    def test_app_with_a_health_check_is_reported_healthy(self) -> None:
        self.same_tag_update()

        status, output = self.update()

        self.assertEqual(status, 0, output)
        self.assert_report(health_status="passed")
