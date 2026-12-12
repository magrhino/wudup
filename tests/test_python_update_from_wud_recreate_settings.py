from __future__ import annotations

import json

from tests.update_from_wud_helpers import UpdateFromWudRunnerTestCase


class UpdateFromWudRecreateSettingsTests(UpdateFromWudRunnerTestCase):
    """An update must not recreate an app with moved data or blanked settings."""

    def setUp(self) -> None:
        super().setUp()
        # WUDup's own home inside the container.
        self.env["HOME"] = "/tmp"
        self.env.pop("HOST_HOME", None)
        self.wud_file.write_text("repo/app:latest\n", encoding="utf-8")
        self.make_stack("app", [("app", "repo/app:latest", "cid-app")])
        self.set_image_state("repo/app:latest", "old", "sha256:old")
        self.set_image_after_pull("repo/app:latest", "new", "sha256:new")

    def set_compose_service(self, **service: object) -> None:
        """Set what Compose resolves the app to; ``@HOME@`` follows Compose's HOME."""
        config = {
            "name": "app",
            "services": {"app": {"image": "repo/app:latest", **service}},
        }
        (self.fake_root / "stacks" / "app" / "config_json").write_text(
            json.dumps(config), encoding="utf-8"
        )

    def set_container(self, *, env: list[str] | None = None, **mounts: str) -> None:
        details = {
            "Service": "app",
            "Env": env or [],
            "Mounts": [
                {"Type": "bind", "Source": source, "Destination": f"/{target}"}
                for target, source in mounts.items()
            ],
            "Binds": None,
            "RequestedMounts": None,
        }
        (self.fake_root / "containers" / "cid-app.settings.json").write_text(
            json.dumps(details), encoding="utf-8"
        )

    def set_home_mount(self) -> None:
        """An app that mounts ~/appdata and was started from /home/me."""
        self.set_compose_service(
            volumes=[{"type": "bind", "source": "@HOME@/appdata", "target": "/data"}]
        )
        self.set_container(data="/home/me/appdata")

    def assert_nothing_changed(self) -> None:
        self.assertEqual(
            self.wud_file.read_text(encoding="utf-8"), "repo/app:latest\n"
        )
        self.assertNotRegex(self.calls(), r"compose -f \S+ (?:pull|stop|pause|up -d)")

    def assert_blocked(self, *expected: str) -> None:
        result = self.run_python("--yes")

        self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
        self.assert_nothing_changed()
        for text in expected:
            self.assertIn(text, result.stderr)
        report = self.latest_error_report().read_text(encoding="utf-8")
        self.assertIn("reason=recreate-settings-changed", report)
        pending = self.db_rows("SELECT * FROM pending_updates")
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["status"], "failed")
        self.assertEqual(pending[0]["status_reason"], "recreate-settings-changed")

    def assert_updated(self) -> None:
        result = self.run_python("--yes")

        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertRegex(self.calls(), r"compose -f docker-compose.yml up -d .* app")

    def test_home_mount_that_would_move_to_wudups_home_is_blocked(self) -> None:
        self.set_home_mount()

        self.assert_blocked(
            "app: /data would move from /home/me/appdata to /tmp/appdata",
            "set HOST_HOME=/home/me",
        )

    def test_host_home_keeps_home_mounts_in_place(self) -> None:
        self.env["HOST_HOME"] = "/home/me"
        self.set_home_mount()

        self.assert_updated()

    def test_missing_shell_variable_that_moves_a_mount_is_blocked(self) -> None:
        self.set_compose_service(
            volumes=[
                {"type": "bind", "source": "/srv/app/fallback", "target": "/data"}
            ]
        )
        self.set_container(data="/mnt/pool/data")

        self.assert_blocked(
            "app: /data would move from /mnt/pool/data to /srv/app/fallback",
            "docker compose up -d app",
        )

    def test_missing_shell_variable_that_blanks_a_setting_is_blocked(self) -> None:
        self.set_compose_service(environment={"DB_PASSWORD": "", "TOKEN": None})
        self.set_container(env=["DB_PASSWORD=example-password", "TOKEN=example-token"])

        result = self.run_python("--yes")

        self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
        self.assert_nothing_changed()
        self.assertIn(
            "app: DB_PASSWORD and TOKEN would become blank", result.stderr
        )
        output = result.stdout + result.stderr + self.latest_error_report().read_text(
            encoding="utf-8"
        )
        self.assertNotIn("example-password", output)
        self.assertNotIn("example-token", output)

    def test_stopped_container_is_compared(self) -> None:
        stack_state = self.fake_root / "stacks" / "app"
        (stack_state / "cids-app.txt").write_text("", encoding="utf-8")
        (stack_state / "cids-all-app.txt").write_text("cid-app\n", encoding="utf-8")
        self.set_home_mount()

        self.assert_blocked("app: /data would move from /home/me/appdata")

    def test_failed_compose_render_is_blocked(self) -> None:
        # Compose cannot say what it would mount, so nothing proves the update safe.
        (self.fake_root / "stacks" / "app" / "config_json_fail").touch()

        self.assert_blocked("could not check whether recreating")

    def test_unchanged_app_is_updated(self) -> None:
        self.set_compose_service(
            volumes=[{"type": "bind", "source": "/mnt/pool/data", "target": "/data"}],
            environment={"MODE": "", "PORT": "80"},
        )
        self.set_container(data="/mnt/pool/data", env=["MODE=", "PORT=80"])

        self.assert_updated()

    def test_dry_run_warns_without_failing(self) -> None:
        self.set_home_mount()

        result = self.run_python("--dry-run")

        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn(
            "/data would move from /home/me/appdata to /tmp/appdata",
            result.stdout + result.stderr,
        )
        self.assert_nothing_changed()

    def test_dependency_that_compose_also_recreates_is_compared(self) -> None:
        self.make_shared_network_stack()

        result = self.run_python("--yes")

        self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
        self.assertIn("db: /data would move from /home/me/db to /tmp/db", result.stderr)
        self.assertNotRegex(self.calls(), r"compose -f \S+ (?:pull|stop|pause|up -d)")

    def test_service_that_compose_leaves_alone_is_not_compared(self) -> None:
        self.make_shared_network_stack(app_needs_db=False)

        result = self.run_python("--dry-run")

        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertNotIn("would change the app's data folders", result.stderr)
        self.assertIn("inspect cid-vpn", self.calls())
        self.assertNotIn("inspect cid-db", self.calls())

    def make_shared_network_stack(self, *, app_needs_db: bool = True) -> None:
        # Compose recreates changed dependencies of services that share a network.
        self.wud_file.write_text("repo/vpn:latest\n", encoding="utf-8")
        services = {
            "vpn": {"image": "repo/vpn:latest"},
            "app": {
                "image": "repo/app:latest",
                "network_mode": "service:vpn",
                "depends_on": (
                    {"db": {"condition": "service_started"}} if app_needs_db else {}
                ),
            },
            "db": {
                "image": "repo/db:latest",
                "volumes": [
                    {"type": "bind", "source": "@HOME@/db", "target": "/data"}
                ],
            },
        }
        self.make_stack(
            "app",
            [(name, item["image"], f"cid-{name}") for name, item in services.items()],
        )
        (self.fake_root / "stacks" / "app" / "config_json").write_text(
            json.dumps({"name": "app", "services": services}), encoding="utf-8"
        )
        self.set_container(data="/home/me/db")
        details = (self.fake_root / "containers" / "cid-app.settings.json").rename(
            self.fake_root / "containers" / "cid-db.settings.json"
        )
        details.write_text(
            details.read_text(encoding="utf-8").replace('"app"', '"db"'),
            encoding="utf-8",
        )
        self.set_image_state("repo/vpn:latest", "old", "sha256:old")
        self.set_image_after_pull("repo/vpn:latest", "new", "sha256:new")

    def test_tag_exclusion_is_blocked_only_when_it_recreates_the_app(self) -> None:
        self.wud_file.write_text("repo/app:latest tag=2.0\n", encoding="utf-8")
        self.set_home_mount()

        status, stdout, stderr = self.run_direct(
            exclude_tag_lines="1", recreate_excluded_services=True
        )
        self.assertEqual(status, 1, stderr + stdout)
        self.assertIn("/data would move from /home/me/appdata", stderr)
        self.assertNotIn("wud.tag.exclude", self.compose_text())

        status, stdout, stderr = self.run_direct(exclude_tag_lines="1")
        self.assertEqual(status, 0, stderr + stdout)
        self.assertIn("wud.tag.exclude", self.compose_text())

    def test_tag_exclusion_checks_every_app_it_recreates(self) -> None:
        # An exclusion also covers other stacks that use the image on another tag.
        self.wud_file.write_text("repo/app:latest tag=2.0\n", encoding="utf-8")
        other = self.make_stack("other", [("app", "repo/app:1.1", "cid-other")])
        self.set_compose_service()
        self.set_container()
        (self.fake_root / "stacks" / "other" / "config_json").write_text(
            json.dumps({
                "name": "other",
                "services": {
                    "app": {
                        "image": "repo/app:1.1",
                        "volumes": [{
                            "type": "bind", "source": "@HOME@/other", "target": "/data",
                        }],
                    }
                },
            }),
            encoding="utf-8",
        )
        (self.fake_root / "containers" / "cid-other.settings.json").write_text(
            json.dumps({
                "Service": "app", "Env": [],
                "Binds": ["/home/me/other:/data"],
                "Mounts": None, "RequestedMounts": None,
            }),
            encoding="utf-8",
        )

        status, stdout, stderr = self.run_direct(
            exclude_tag_lines="1", recreate_excluded_services=True
        )

        self.assertEqual(status, 1, stderr + stdout)
        self.assertIn(
            "[other] This update would change the app's data folders", stderr
        )
        self.assertNotIn("wud.tag.exclude", self.compose_text())
        self.assertNotIn(
            "wud.tag.exclude",
            (other / "docker-compose.yml").read_text(encoding="utf-8"),
        )
        self.assertNotRegex(self.calls(), r"compose -f \S+ up -d")

    def compose_text(self) -> str:
        return (self.base / "app" / "docker-compose.yml").read_text(encoding="utf-8")
