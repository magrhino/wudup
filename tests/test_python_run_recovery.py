"""Recovery of update runs that were killed before they could clean up."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import textwrap
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock

from tests.update_from_wud_helpers import UpdateFromWudRunnerTestCase

from wudup import run_recovery, web_run_recovery
from wudup.command import CommandError, CommandResult, CommandRunner
from wudup.compose import ComposeCli, ComposeStack
from wudup.db import init_db, insert_update_run, open_db
from wudup.docker_cli import DockerCli
from wudup.file_ops import OwnerConfig
from wudup.run_lock import RunLockUnknown, acquire_run_lock, run_lock_is_dead
from wudup.web_config import load_web_settings

WUD_LINE = "repo/app:latest\n"
START_CALL = "\tstart cid-app\n"


class KilledUpdateTests(UpdateFromWudRunnerTestCase):
    def setUp(self) -> None:
        super().setUp()
        (self.fake_root / "track-state").touch()
        self.wud_file.write_text(WUD_LINE, encoding="utf-8")
        self.stack_dir = self.make_stack("app", [("app", "repo/app:latest", "cid-app")])
        self.set_image_state("repo/app:latest", "old", "sha256:old")
        self.set_image_after_pull("repo/app:latest", "new", "sha256:new")
        (self.fake_root / "containers" / "cid-app.image-id").write_text(
            "old\n", encoding="utf-8"
        )

    # --- helpers -----------------------------------------------------------

    def _kill_update(self, *args: str, state: str = "exited") -> None:
        """SIGKILL a real updater process after its stop, before its up."""
        (self.fake_root / "kill-updater-on-up").touch()
        result = self.run_python("--yes", *args)
        self.assertEqual(result.returncode, -signal.SIGKILL, result.stderr)
        self.assertEqual(self._state(), state)
        run = self._runs()[-1]
        self.assertEqual((run["status"], run["finished_at"]), ("started", None))
        self.assertEqual(self._pending()[-1][0], "in_progress")
        (self.fake_root / "calls.log").write_text("", encoding="utf-8")

    def _state(self) -> str:
        row = (self.fake_root / "compose-runtime.tsv").read_text(encoding="utf-8")
        fields = row.splitlines()[0].split("\t")
        return fields[5] if len(fields) > 5 else "running"

    def _operator(self, command: str) -> None:
        subprocess.run(
            ["docker", "compose", "-f", "docker-compose.yml", command, "app"],
            cwd=self.stack_dir, env=self.env, check=True, capture_output=True,
        )

    def _runs(self) -> list[Any]:
        return self.db_rows("SELECT * FROM update_runs ORDER BY id")

    def _set_metadata(self, metadata_json: str) -> None:
        with open_db(self.db_path) as conn, conn:
            conn.execute("UPDATE update_runs SET metadata_json = ?", (metadata_json,))

    def _pending_tag_update(self) -> Path:
        compose_file = self.stack_dir / "docker-compose.yml"
        compose_file.write_text(
            compose_file.read_text(encoding="utf-8").replace("latest", "1.0"),
            encoding="utf-8",
        )
        self.set_image_state("repo/app:1.0", "old", "sha256:old")
        self.set_image_after_pull("repo/app:2.0", "new", "sha256:new")
        self.wud_file.write_text("repo/app:1.0 tag=2.0\n", encoding="utf-8")
        return compose_file

    def _metadata(self, index: int = 0) -> dict[str, Any]:
        return json.loads(self._runs()[index]["metadata_json"])

    def _pending(self) -> list[tuple[str, str]]:
        return [
            (row["status"], row["status_reason"])
            for row in self.db_rows("SELECT * FROM pending_updates ORDER BY id")
        ]

    def _database_dump(self) -> list[tuple[Any, ...]]:
        return [
            tuple(row)
            for table in ("update_runs", "pending_updates")
            for row in self.db_rows(f"SELECT * FROM {table} ORDER BY id")
        ]

    def _start_webui(self, *, mutations: bool) -> str:
        """Run the WebUI's startup recovery and return what it logged."""
        settings = load_web_settings({
            **self.env,
            "DOCKER_BASE": str(self.base),
            "WUD_OUT_FILE": str(self.wud_file),
            "WUD_LOG_DIR": str(self.log_dir),
            "WUD_WEB_MUTATIONS_ENABLED": "true" if mutations else "false",
        })
        settings = replace(settings, command_env=self.env)
        with self.assertLogs("wudup.web_run_recovery", "WARNING") as logs:
            web_run_recovery.recover_at_startup(settings)
        return "\n".join(logs.output)

    # --- a killed run ------------------------------------------------------

    def test_next_update_brings_the_service_back(self) -> None:
        self._kill_update()
        self.wud_file.write_text(WUD_LINE, encoding="utf-8")

        result = self.run_python("--yes")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self._state(), "running")
        self.assertIn(START_CALL, self.calls())
        self.assertNotIn("--no-start", self.calls())
        self.assertNotIn("will remain stopped", result.stdout)
        killed, retried = self._runs()
        self.assertEqual(killed["status"], "failure")
        self.assertTrue(killed["finished_at"])
        self.assertEqual(retried["status"], "success")
        self.assertEqual(
            self._pending(), [("failed", "run-abandoned"), ("resolved", "updated")]
        )
        error = self._metadata()["error"]
        self.assertIn("WUDup stopped before this update finished", error)
        self.assertIn("Started again after an update left it stopped: app/app.", error)
        for index in (0, 1):
            self.assertNotIn("unfinished_stacks", self._metadata(index))
            self.assertNotIn("run_lock", self._metadata(index))
        self.assertEqual(list(self.db_path.parent.glob(".*.lock")), [])

    def test_next_run_with_nothing_pending_still_brings_the_service_back(self) -> None:
        self._kill_update()
        self.assertEqual(self.wud_file.read_text(encoding="utf-8"), "")

        result = self.run_python("--yes")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._state(), "running")
        self.assertEqual(self._runs()[0]["status"], "failure")

    def test_webui_startup_brings_the_service_back(self) -> None:
        self._kill_update()

        output = self._start_webui(mutations=True)

        self.assertEqual(self._state(), "running")
        self.assertEqual(self._runs()[0]["status"], "failure")
        self.assertIn("app/app", output)

    def test_read_only_webui_and_dry_run_change_nothing(self) -> None:
        self._kill_update()
        self.wud_file.write_text(WUD_LINE, encoding="utf-8")
        before = self._database_dump()

        web_output = self._start_webui(mutations=False)
        dry_run = self.run_python("--dry-run")

        self.assertEqual(dry_run.returncode, 0, dry_run.stderr)
        for output, why in (
            (web_output, "the WebUI is read-only"),
            (dry_run.stdout, "this is a dry run"),
        ):
            self.assertIn("app/app", output)
            self.assertIn(f"Nothing was changed, because {why}", output)
        self.assertEqual(self._state(), "exited")
        self.assertNotIn(START_CALL, self.calls())
        self.assertEqual(self._database_dump(), before)

    def test_unconfirmed_run_changes_nothing(self) -> None:
        self._kill_update()
        self.wud_file.write_text(WUD_LINE, encoding="utf-8")
        before = self._database_dump()

        result = self.run_python()

        self.assertEqual(result.returncode, 1)
        self.assertIn("this run is not confirmed yet", result.stdout)
        self.assertEqual(self._state(), "exited")
        self.assertEqual(self._database_dump(), before)

    def test_interrupted_run_is_recovered_too(self) -> None:
        def interrupt(*_args: Any, **_kwargs: Any) -> None:
            raise KeyboardInterrupt

        with (
            mock.patch.object(ComposeCli, "up", interrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.run_direct()
        self.assertEqual(self._state(), "exited")
        self.assertEqual(self._runs()[0]["status"], "failure")

        status, _stdout, _stderr = self.run_direct()

        self.assertEqual(status, 0)
        self.assertEqual(self._state(), "running")
        self.assertNotIn("--no-start", self.calls())

    def test_killed_tag_update_names_the_saved_compose_file(self) -> None:
        compose_file = self._pending_tag_update()
        self._kill_update("--allow-tag-updates")
        (backup,) = self.stack_dir.glob(".docker-compose.yml.backup.*")

        self._start_webui(mutations=True)

        self.assertEqual(self._state(), "running")
        self.assertIn("repo/app:2.0", compose_file.read_text(encoding="utf-8"))
        self.assertIn("repo/app:1.0", backup.read_text(encoding="utf-8"))
        error = self._metadata()["error"]
        self.assertIn("may name a version that was never checked", error)
        self.assertIn(backup.name, error)
        self.assertNotIn(str(self.stack_dir), error)

    # --- services the run did not stop -------------------------------------

    def test_service_the_operator_stopped_before_the_update_stays_stopped(self) -> None:
        self._operator("stop")
        (self.fake_root / "kill-updater-on-up").touch()
        self.assertEqual(self.run_python("--yes").returncode, -signal.SIGKILL)

        self._start_webui(mutations=True)

        self.assertEqual(self._runs()[0]["status"], "failure")
        self.assertEqual(self._state(), "exited")
        self.assertNotIn(START_CALL, self.calls())

    def test_service_the_operator_stopped_after_the_kill_stays_stopped(self) -> None:
        self._kill_update()
        self._operator("start")
        self._operator("stop")
        self.wud_file.write_text(WUD_LINE, encoding="utf-8")

        result = self.run_python("--yes")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self._state(), "exited")
        self.assertNotIn(START_CALL, self.calls())
        self.assertIn("--no-start", self.calls())

    def test_container_that_stopped_long_after_the_kill_stays_stopped(self) -> None:
        self._kill_update()
        later = datetime.now(UTC) + timedelta(hours=1)
        (self.fake_root / "containers" / "cid-app.finished-at").write_text(
            later.isoformat(), encoding="utf-8"
        )

        self._start_webui(mutations=True)

        self.assertEqual(self._state(), "exited")
        self.assertNotIn("unfinished_stacks", self._metadata())

    # --- services that cannot be started -----------------------------------

    def test_failed_start_is_kept_reported_and_retried(self) -> None:
        self._kill_update()
        self.wud_file.write_text(WUD_LINE, encoding="utf-8")
        start_fail = self.fake_root / "start_fail"
        start_fail.write_text("port is already allocated\n", encoding="utf-8")

        refused = self.run_python("--yes")

        self.assertEqual(refused.returncode, 1)
        self.assertIn("port is already allocated", refused.stdout + refused.stderr)
        self.assertIn("docker-compose.yml start app", refused.stdout + refused.stderr)
        self.assertEqual(self._state(), "exited")
        self.assertNotIn("--no-start", self.calls())
        self.assertEqual(self._pending()[-1], ("failed", "service-awaiting-restart"))
        self.assertEqual(self.wud_file.read_text(encoding="utf-8"), WUD_LINE)

        start_fail.unlink()
        retried = self.run_python("--yes")

        self.assertEqual(retried.returncode, 0, retried.stdout + retried.stderr)
        self.assertEqual(self._state(), "running")

    def test_replacement_that_was_never_started_is_started(self) -> None:
        self._kill_update()
        cids = self.fake_root / "stacks" / "app" / "cids-app.txt"
        cids.write_text("cid-new\n", encoding="utf-8")
        runtime = self.fake_root / "compose-runtime.tsv"
        runtime.write_text(
            runtime.read_text(encoding="utf-8").replace("exited", "created"),
            encoding="utf-8",
        )

        self._start_webui(mutations=True)

        self.assertIn("\tstart cid-new\n", self.calls())
        self.assertEqual(self._state(), "running")

    def test_docker_being_unreachable_keeps_the_record(self) -> None:
        self._kill_update()
        (self.fake_root / "ps_fail").touch()

        self._start_webui(mutations=True)

        self.assertEqual(self._runs()[0]["status"], "failure")
        self.assertIn("unfinished_stacks", self._metadata())
        (self.fake_root / "ps_fail").unlink()
        self._start_webui(mutations=True)
        self.assertEqual(self._state(), "running")

    def test_nothing_is_stopped_when_it_cannot_be_recorded(self) -> None:
        with mock.patch.object(
            run_recovery, "record_running_containers", side_effect=ValueError("bad output")
        ):
            status, stdout, stderr = self.run_direct()

        self.assertEqual(status, 1)
        self.assertIn("so none was stopped", stdout + stderr)
        self.assertNotIn(" stop app", self.calls())
        self.assertEqual(self._state(), "running")

    # --- failed updates that could not bring a service back ----------------

    def _fail_update_and_restart(self, *args: str) -> str:
        """Let the recreate and the restart after it both fail."""
        failures = [
            self.fake_root / "stacks" / "app" / name for name in ("up_fail", "start_fail")
        ]
        for failure in failures:
            failure.touch()
        result = self.run_python("--yes", *args)
        for failure in failures:
            failure.unlink()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self._state(), "exited")
        self.assertEqual(self._runs()[-1]["status"], "failure")
        (self.fake_root / "calls.log").write_text("", encoding="utf-8")
        return result.stdout + result.stderr

    def test_rerun_after_a_double_failure_starts_and_updates_the_service(self) -> None:
        output = self._fail_update_and_restart()
        self.assertIn("Service(s) app are still down after the failed update", output)
        (entry,) = self._metadata()["unfinished_stacks"]
        self.assertEqual([item["service"] for item in entry["containers"]], ["app"])

        result = self.run_python("--yes")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(START_CALL, self.calls())
        self.assertNotIn("--no-start", self.calls())
        self.assertNotIn("will remain stopped", result.stdout)
        self.assertEqual(self._state(), "running")
        for index in (0, 1):
            self.assertNotIn("unfinished_stacks", self._metadata(index))

    def test_double_failure_of_a_tag_update_keeps_the_record(self) -> None:
        self._pending_tag_update()
        self._fail_update_and_restart("--allow-tag-updates")
        (entry,) = self._metadata()["unfinished_stacks"]
        self.assertNotIn("compose_backup", entry)

        self._start_webui(mutations=True)

        self.assertEqual(self._state(), "running")

    def test_repeated_failures_after_a_double_failure_can_be_ended(self) -> None:
        self._fail_update_and_restart()
        start_fail = self.fake_root / "start_fail"
        start_fail.write_text("port is already allocated\n", encoding="utf-8")
        first = self._metadata()

        for _attempt in range(2):
            refused = self.run_python("--yes")
            self.assertEqual(refused.returncode, 1)
            self.assertIn("could not start them again", refused.stdout + refused.stderr)
            self.assertIn("docker compose rm", refused.stdout + refused.stderr)
            self.assertEqual(self.wud_file.read_text(encoding="utf-8"), WUD_LINE)
            self.assertEqual(self._metadata(), first)
            self.assertNotIn("unfinished_stacks", self._metadata(-1))

        # The operator removes the container to keep the service stopped.
        cids = self.fake_root / "stacks" / "app" / "cids-app.txt"
        cids.unlink()
        runtime = self.fake_root / "compose-runtime.tsv"
        row = runtime.read_text(encoding="utf-8")
        runtime.write_text("", encoding="utf-8")
        removed = self.run_python("--yes")
        self.assertIn(
            "up --no-start for a service you keep stopped",
            removed.stdout + removed.stderr,
        )
        self.assertNotIn("unfinished_stacks", self._metadata())

        cids.write_text("cid-new\n", encoding="utf-8")
        (self.fake_root / "containers" / "cid-new.image-id").write_text(
            "new\n", encoding="utf-8"
        )
        runtime.write_text(row.replace("exited", "created"), encoding="utf-8")
        start_fail.unlink()
        kept = self.run_python("--yes")

        self.assertEqual(kept.returncode, 0, kept.stdout + kept.stderr)
        self.assertIn("will remain stopped", kept.stdout)
        self.assertEqual(self._state(), "created")

    def test_service_stopped_on_purpose_after_a_double_failure_stays_stopped(
        self,
    ) -> None:
        self._fail_update_and_restart()
        self._operator("start")
        self._operator("stop")

        result = self.run_python("--yes")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self._state(), "exited")
        self.assertNotIn(START_CALL, self.calls())
        self.assertNotIn("unfinished_stacks", self._metadata())

    def test_service_already_stopped_is_not_recorded_by_a_failed_update(self) -> None:
        self._operator("stop")
        self._fail_update_and_restart()

        self.assertNotIn("unfinished_stacks", self._metadata())

    def test_failed_update_whose_service_runs_again_leaves_no_record(self) -> None:
        up_fail = self.fake_root / "stacks" / "app" / "up_fail"
        up_fail.touch()

        for mode in ("stop", "live"):
            with self.subTest(mode=mode):
                self.assertEqual(self.run_python("--yes", "--mode", mode).returncode, 1)
                self.assertEqual(self._state(), "running")
                self.assertNotIn("unfinished_stacks", self._metadata(-1))

    def test_record_is_kept_when_docker_cannot_be_asked_after_a_failure(self) -> None:
        with mock.patch.object(
            run_recovery, "_container_to_start", side_effect=ValueError("bad output")
        ):
            (self.fake_root / "stacks" / "app" / "up_fail").touch()
            (self.fake_root / "stacks" / "app" / "start_fail").touch()
            status, stdout, stderr = self.run_direct()

        self.assertEqual(status, 1)
        self.assertIn("Could not check which services are running", stdout + stderr)
        self._start_webui(mutations=True)
        self.assertEqual(self._state(), "running")

    # --- recreating services after excluding a tag -------------------------

    def _exclude_tag(self) -> tuple[str, ...]:
        self._pending_tag_update()
        return ("--exclude-tag-lines", "1", "--recreate-excluded-services")

    def test_killed_exclusion_recreate_is_recovered(self) -> None:
        self._kill_update(*self._exclude_tag(), state="running")
        self._operator("stop")  # Compose stops the old container during up.

        self._start_webui(mutations=True)

        self.assertIn(START_CALL, self.calls())
        self.assertEqual(self._state(), "running")
        self.assertNotIn("unfinished_stacks", self._metadata())

    def test_exclusion_recreate_leaves_a_stopped_service_stopped(self) -> None:
        self._operator("stop")
        self._kill_update(*self._exclude_tag())

        self.assertNotIn("unfinished_stacks", self._metadata())
        self._start_webui(mutations=True)

        self.assertEqual(self._state(), "exited")
        self.assertNotIn(START_CALL, self.calls())

    def test_finished_exclusion_recreate_leaves_no_record(self) -> None:
        result = self.run_python("--yes", *self._exclude_tag())

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(" up -d ", self.calls())
        self.assertNotIn("unfinished_stacks", self._metadata())

    def test_exclusion_recreate_changes_nothing_when_it_cannot_be_recorded(self) -> None:
        self._pending_tag_update()
        with mock.patch.object(
            run_recovery, "record_running_containers", side_effect=ValueError("bad output")
        ):
            status, stdout, stderr = self.run_direct(
                exclude_tag_lines="1", recreate_excluded_services=True
            )

        self.assertEqual(status, 1)
        self.assertIn("so none was stopped", stdout + stderr)
        self.assertNotIn(" up -d ", self.calls())

    def test_failed_exclusion_recreate_is_not_adopted_by_the_same_run(self) -> None:
        """An update of the same stack must not take the service for stopped."""
        self.make_stack(
            "duo", [("one", "repo/one:1.0", "cid-one"), ("two", "repo/two:latest", "cid-two")]
        )
        for image in ("repo/one:1.0", "repo/two:latest"):
            self.set_image_state(image, "old", "sha256:old")
        self.set_image_after_pull("repo/two:latest", "new", "sha256:new")
        self.wud_file.write_text("repo/one:1.0 tag=2.0\nrepo/two:latest\n", encoding="utf-8")
        real_up = ComposeCli.up

        def up(compose: ComposeCli, *args: Any, **kwargs: Any) -> Any:
            if args[2] != ("one",):
                return real_up(compose, *args, **kwargs)
            compose.stop(*args[:3])
            raise CommandError(CommandResult(("docker",), 1, "", "port in use"))

        with mock.patch.object(ComposeCli, "up", up):
            self.run_direct(exclude_tag_lines="1", recreate_excluded_services=True)

        (entry,) = self._metadata()["unfinished_stacks"]
        self.assertEqual([item["service"] for item in entry["containers"]], ["one"])

    # --- overlapping processes ---------------------------------------------

    def test_record_written_after_recovery_first_read_the_run_is_kept(self) -> None:
        """A run can record a stack and be killed while recovery is busy."""
        self._kill_update()
        (row,) = self._runs()
        complete = row["metadata_json"]
        early = json.loads(complete)
        del early["unfinished_stacks"]
        self._set_metadata(json.dumps(early))
        real_take_over = run_recovery._take_over

        def take_over(*args: Any) -> bool:
            self._set_metadata(complete)
            return real_take_over(*args)

        with mock.patch.object(run_recovery, "_take_over", take_over):
            self._start_webui(mutations=True)

        self.assertEqual(self._state(), "running")
        self.assertIn("Started again", self._metadata()["error"])

    def test_two_processes_can_recover_the_same_run(self) -> None:
        self._kill_update()
        (self.fake_root / "start_fail").touch()
        self._start_webui(mutations=True)
        (self.fake_root / "start_fail").unlink()
        real_start = DockerCli.start_container
        nested: list[str] = []

        def start(docker: DockerCli, *args: Any, **kwargs: Any) -> Any:
            if not nested:
                nested.append("running")
                nested.append(self._start_webui(mutations=True))
                raise CommandError(CommandResult(("docker", "start"), None, 1, "", "conflict"))
            return real_start(docker, *args, **kwargs)

        with mock.patch.object(DockerCli, "start_container", start):
            self._start_webui(mutations=True)

        self.assertEqual(self._state(), "running")
        self.assertNotIn("unfinished_stacks", self._metadata())
        self.assertEqual(self._metadata()["error"].count("Started again"), 1)

    def test_service_another_live_run_stopped_is_left_to_that_run(self) -> None:
        self._kill_update()
        (row,) = self._runs()
        lock = acquire_run_lock(self.db_path, OwnerConfig())
        assert lock is not None
        self.addCleanup(lock.release)
        with open_db(self.db_path) as conn:
            insert_update_run(
                conn, mode="stop",
                metadata_json=run_recovery.run_metadata(row["metadata_json"], lock),
            )

        self._start_webui(mutations=True)

        self.assertNotIn(START_CALL, self.calls())
        self.assertEqual(self._state(), "exited")
        self.assertEqual(
            [run["status"] for run in self._runs()], ["failure", "started"]
        )
        self.assertIn("unfinished_stacks", self._metadata(1))
        self.assertIn("unfinished_stacks", self._metadata(0))

        # The other run ends without this service, so the first record counts.
        with open_db(self.db_path) as conn, conn:
            conn.execute(
                "UPDATE update_runs SET status = 'success', finished_at = started_at, "
                "metadata_json = '{}' WHERE id = 2"
            )
        self._start_webui(mutations=True)
        self.assertEqual(self._state(), "running")

    # --- what is recorded --------------------------------------------------

    def test_paused_service_is_unpaused(self) -> None:
        self._kill_update("--mode", "pause", state="paused")

        self._start_webui(mutations=True)

        self.assertIn("\tunpause cid-app\n", self.calls())
        self.assertEqual(self._state(), "running")

    def test_service_the_operator_paused_is_not_unpaused(self) -> None:
        for paused_before_the_run in (True, False):
            with self.subTest(paused_before_the_run=paused_before_the_run):
                if paused_before_the_run:
                    self._operator("pause")
                self._record_app(pausing=paused_before_the_run)
                if not paused_before_the_run:
                    self._operator("pause")

                self._start_webui(mutations=True)

                self.assertNotIn("\tunpause cid-app\n", self.calls())
                self.assertEqual(self._state(), "paused")
                self._operator("unpause")

    def test_paused_service_the_run_stopped_is_started(self) -> None:
        self._operator("pause")
        self._record_app()
        self._operator("stop")

        self._start_webui(mutations=True)

        self.assertIn(START_CALL, self.calls())
        self.assertEqual(self._state(), "running")

    def _record_app(self, *, pausing: bool = False) -> None:
        """Leave a dead run that recorded the app service."""
        stack = ComposeStack(
            0, self.stack_dir, "docker-compose.yml", "app", (), (), project_name="app"
        )
        with (
            mock.patch.dict(os.environ, self.env),
            open_db(self.db_path) as conn,
        ):
            init_db(conn)
            run_id = insert_update_run(
                conn, mode="stop", metadata_json=json.dumps({"run_lock": "0" * 32})
            )
            run_recovery.record_running_containers(
                conn, run_id, stack, ("app",), DockerCli(), pausing=pausing
            )

    def test_dependencies_compose_can_recreate_are_recorded(self) -> None:
        services = {
            "vpn": {"image": "repo/vpn:latest"},
            "web": {
                "image": "repo/web:latest",
                "network_mode": "service:vpn",
                "depends_on": {"db": {"condition": "service_started"}},
            },
            "db": {"image": "repo/db:latest"},
            "other": {"image": "repo/other:latest"},
        }
        self.make_stack(
            "media",
            [(name, item["image"], f"cid-{name}") for name, item in services.items()],
        )
        (self.fake_root / "stacks" / "media" / "config_json").write_text(
            json.dumps({"name": "media", "services": services}), encoding="utf-8"
        )
        self.set_image_state("repo/vpn:latest", "old", "sha256:old")
        self.set_image_after_pull("repo/vpn:latest", "new", "sha256:new")
        self.wud_file.write_text("repo/vpn:latest\n", encoding="utf-8")
        (self.fake_root / "kill-updater-on-up").touch()

        self.assertEqual(self.run_python("--yes").returncode, -signal.SIGKILL)

        (entry,) = self._metadata()["unfinished_stacks"]
        self.assertEqual(
            {item["service"] for item in entry["containers"]}, {"vpn", "web", "db"}
        )

    def test_failed_record_of_a_tag_update_changes_no_container(self) -> None:
        compose_file = self._pending_tag_update()
        before = compose_file.read_text(encoding="utf-8")

        with mock.patch.object(
            run_recovery, "record_running_containers", side_effect=ValueError("bad output")
        ):
            status, stdout, stderr = self.run_direct(allow_tag_updates=True)

        self.assertEqual(status, 1)
        self.assertIn("so none was stopped", stdout + stderr)
        self.assertNotRegex(self.calls(), r"yml (?:stop|up -d)")
        self.assertEqual(compose_file.read_text(encoding="utf-8"), before)

    def test_repeated_failed_starts_do_not_grow_the_history(self) -> None:
        self._kill_update()
        cids = self.fake_root / "stacks" / "app" / "cids-app.txt"
        self.assertEqual(cids.read_text(encoding="utf-8"), "cid-app\n")
        (self.fake_root / "start_fail").touch()
        real_states = DockerCli.compose_project_run_states

        def with_leftover(*args: Any, **kwargs: Any) -> Any:
            states = real_states(*args, **kwargs)
            return (*states, replace(states[0], id="cid-new", status="created"))

        with mock.patch.object(DockerCli, "compose_project_run_states", with_leftover):
            self._start_webui(mutations=True)
            first = self._metadata()
            self._start_webui(mutations=True)

        self.assertIn("left an unused new container", first["error"])
        self.assertEqual(self._metadata(), first)

    # --- runs that are still alive -----------------------------------------

    def test_live_run_is_left_alone_and_its_service_is_not_adopted(self) -> None:
        """A second run starts while the first one is between stop and up."""
        real_up = ComposeCli.up
        seen: list[str] = []

        def up(compose: ComposeCli, *args: Any, **kwargs: Any) -> Any:
            self.wud_file.write_text(WUD_LINE, encoding="utf-8")
            other = self.run_python("--yes")
            seen.append(other.stdout + other.stderr)
            self.assertEqual(other.returncode, 1)
            self.assertIsNone(self._runs()[0]["finished_at"])
            self.assertEqual(self._pending()[0][0], "in_progress")
            self.assertEqual(self._state(), "exited")
            return real_up(compose, *args, **kwargs)

        with mock.patch.object(ComposeCli, "up", up):
            status, _stdout, _stderr = self.run_direct()

        self.assertEqual(status, 0)
        self.assertEqual(len(seen), 1)
        self.assertIn("is still running, was cut off", seen[0])
        self.assertNotIn("--no-start", self.calls())
        self.assertEqual(self._state(), "running")
        self.assertEqual([run["status"] for run in self._runs()], ["success", "failure"])


class RunOwnershipTests(UpdateFromWudRunnerTestCase):
    def _insert_run(self, **changes: Any) -> int:
        with open_db(self.db_path) as conn:
            init_db(conn)
            return insert_update_run(conn, mode="stop", **changes)

    def _recover(self) -> None:
        run_recovery.recover_cut_off_runs(
            self.db_path, docker=mock.Mock(), log=mock.Mock()
        )

    def _status(self, run_id: int) -> str:
        (row,) = self.db_rows("SELECT status FROM update_runs WHERE id = ?", (run_id,))
        return str(row["status"])

    def test_run_without_a_lock_is_closed_only_after_a_day(self) -> None:
        now = datetime.now(UTC)
        recent = self._insert_run(started_at=(now - timedelta(hours=23)).isoformat())
        old = self._insert_run(started_at=(now - timedelta(hours=25)).isoformat())
        dry_run = self._insert_run(
            started_at=(now - timedelta(days=9)).isoformat(), dry_run=True
        )

        self._recover()

        self.assertEqual(self._status(recent), "started")
        self.assertEqual(self._status(old), "failure")
        self.assertEqual(self._status(dry_run), "started")
        (row,) = self.db_rows("SELECT * FROM update_runs WHERE id = ?", (old,))
        self.assertIn("did not record its steps", row["metadata_json"])

    def test_held_lock_keeps_even_an_old_run_open(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        lock = acquire_run_lock(self.db_path, OwnerConfig())
        assert lock is not None
        run_id = self._insert_run(
            started_at="2020-01-01T00:00:00+00:00",
            metadata_json=run_recovery.run_metadata("{}", lock),
        )

        self._recover()
        self.assertEqual(self._status(run_id), "started")
        self.assertTrue(lock.path.exists())

        os.close(lock.descriptor)
        self._recover()
        self.assertEqual(self._status(run_id), "failure")
        self.assertFalse(lock.path.exists())

    def test_unusable_lock_name_is_never_turned_into_a_path(self) -> None:
        for token in ("", "../../other", "A" * 32):
            with self.subTest(token=token), self.assertRaises(RunLockUnknown):
                run_lock_is_dead(self.db_path, token)

    def test_run_counts_as_alive_while_its_command_still_works(self) -> None:
        """A killed updater can leave a ``docker compose stop`` behind."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        script = textwrap.dedent("""
            import sys
            from pathlib import Path
            from wudup.command import CommandRunner
            from wudup.file_ops import OwnerConfig
            from wudup.run_lock import acquire_run_lock
            lock = acquire_run_lock(Path(sys.argv[1]), OwnerConfig())
            print(lock.token, flush=True)
            runner = CommandRunner()
            runner.inherited_descriptors = (lock.descriptor,)
            getattr(runner, sys.argv[2])(["sh", "-c", 'kill -9 $PPID; exec sleep 60 & echo $! > "$0"; wait', sys.argv[3]])
        """)
        for method in ("capture", "run", "run_in_pty", "run_streaming"):
            with self.subTest(method=method):
                pid_file = Path(self.tmp.name) / f"{method}.pid"
                with subprocess.Popen(
                    [sys.executable, "-c", script, str(self.db_path), method, str(pid_file)],
                    env=self.env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                ) as process:
                    assert process.stdout is not None
                    token = process.stdout.readline().strip()
                    self.assertEqual(process.wait(timeout=20), -signal.SIGKILL)
                    self.assertFalse(run_lock_is_dead(self.db_path, token))
                    self._kill_leftover(pid_file)
                self._wait_until_dead(token)

    def _kill_leftover(self, pid_file: Path) -> None:
        CommandRunner().run([
            "sh", "-c",
            ('for _ in 1 2 3 4 5 6 7 8 9 10; do [ -s "$0" ] && break; sleep 0.2; done;'
             ' kill -9 "$(cat "$0")"'),
            pid_file,
        ])

    def _wait_until_dead(self, token: str) -> None:
        CommandRunner().run(["sleep", "0.2"])
        self.assertTrue(run_lock_is_dead(self.db_path, token))


if __name__ == "__main__":
    unittest.main()
