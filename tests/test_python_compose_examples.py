from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from ruamel.yaml import YAML

REPO_ROOT = Path(__file__).resolve().parents[1]
SECRET_PATH = "/run/secrets/wud_api_password"
EXAMPLES = REPO_ROOT / "docs" / "examples"
COMPOSE_EXAMPLES = (
    "docker-compose.example.yml",
    "docker-compose.webui.yml",
    "docker-compose.hardened.yml",
    "docker-compose.build.yml",
)
# The WebUI examples keep only fixed container paths and Compose defaults that
# differ from WUDup's own; every other setting comes from .env via env_file.
WEBUI_ENVIRONMENT = {
    "docker-compose.webui.yml": {
        "DOCKER_BASE",
        "HOST_DOCKER_BASE",
        "HOST_HOME",
        "WUD_OUT_FILE",
        "WUD_LOG_DIR",
        "WUD_DB_PATH",
        "WUD_WEB_PORT",
        "WUD_API_STARTUP_WAIT_SECONDS",
        "OUT_UID",
        "OUT_GID",
        "WUD_API_AUTH_BASIC_USER",
        "WUD_API_AUTH_BASIC_PASSWORD_FILE",
    },
    "docker-compose.hardened.yml": {
        "DOCKER_HOST",
        "DOCKER_BASE",
        "HOST_DOCKER_BASE",
        "HOST_HOME",
        "WUD_OUT_FILE",
        "WUD_LOG_DIR",
        "WUD_DB_PATH",
        "HOME",
        "WUD_WEB_PORT",
        "WUD_API_STARTUP_WAIT_SECONDS",
        "OUT_UID",
        "OUT_GID",
        "WUD_API_AUTH_BASIC_USER",
        "WUD_API_AUTH_BASIC_PASSWORD_FILE",
    },
}


def _load(name: str) -> dict:
    return YAML(typ="safe").load((EXAMPLES / name).read_text(encoding="utf-8"))


def _docker_compose_available() -> bool:
    if shutil.which("docker") is None:
        return False
    result = subprocess.run(
        ["docker", "compose", "version"],
        capture_output=True,
        check=False,
    )
    return result.returncode == 0


class ComposeExampleEnvFileTests(unittest.TestCase):
    def test_wudup_service_loads_optional_dotenv(self) -> None:
        for name in COMPOSE_EXAMPLES:
            with self.subTest(name=name):
                wudup = _load(name)["services"]["wudup"]
                self.assertEqual(
                    wudup["env_file"],
                    [{"path": "${WUDUP_ENV_FILE:-.env}", "required": False}],
                )

    def test_wud_service_never_loads_dotenv(self) -> None:
        for name in COMPOSE_EXAMPLES:
            with self.subTest(name=name):
                self.assertNotIn("env_file", _load(name)["services"]["wud"])

    def test_wud_image_is_pinned_to_the_tested_version(self) -> None:
        for name in COMPOSE_EXAMPLES:
            with self.subTest(name=name):
                self.assertEqual(
                    _load(name)["services"]["wud"]["image"], "getwud/wud:9.11.0"
                )

    def test_only_long_running_services_restart(self) -> None:
        # Outside the WebUI examples, wudup runs the one-shot doctor command.
        for name in COMPOSE_EXAMPLES:
            for service, config in _load(name)["services"].items():
                with self.subTest(name=name, service=service):
                    one_shot = service == "wudup" and name not in WEBUI_ENVIRONMENT
                    self.assertEqual(
                        config.get("restart"), None if one_shot else "unless-stopped"
                    )

    def test_webui_examples_keep_only_fixed_environment(self) -> None:
        for name, expected in WEBUI_ENVIRONMENT.items():
            with self.subTest(name=name):
                environment = _load(name)["services"]["wudup"]["environment"]
                self.assertEqual(set(environment), expected)
                self.assertEqual(environment["WUD_OUT_FILE"], "/out/images.todo")

    def test_host_docker_base_matches_the_mounted_docker_base(self) -> None:
        # WUDup maps stacks from DOCKER_BASE to HOST_DOCKER_BASE, so both must
        # come from the same interpolation as the stack mount, never from .env.
        for name in COMPOSE_EXAMPLES:
            with self.subTest(name=name):
                environment = _load(name)["services"]["wudup"]["environment"]
                self.assertEqual(
                    environment["HOST_DOCKER_BASE"], environment["DOCKER_BASE"]
                )

    def test_wud_reads_its_password_from_the_shared_secret(self) -> None:
        for name in COMPOSE_EXAMPLES:
            with self.subTest(name=name):
                example = _load(name)
                wud = example["services"]["wud"]
                self.assertEqual(
                    wud["environment"]["WUD_AUTH_ADMIN_PASSWORD__FILE"],
                    SECRET_PATH,
                )
                self.assertNotIn("WUD_AUTH_ADMIN_PASSWORD", wud["environment"])
                self.assertEqual(wud["secrets"], ["wud_api_password"])
                self.assertEqual(
                    example["secrets"],
                    {
                        "wud_api_password": {
                            "file": "${WUDUP_SECRETS_DIR:-./secrets}/wud_api_password"
                        }
                    },
                )

    def test_webui_wudup_signs_in_with_the_same_secret(self) -> None:
        # One password file serves WUD's bootstrap and WUDup's API client, so
        # the user must also match WUD's administrator.
        for name in WEBUI_ENVIRONMENT:
            with self.subTest(name=name):
                services = _load(name)["services"]
                wudup = services["wudup"]
                self.assertEqual(wudup["secrets"], ["wud_api_password"])
                self.assertEqual(
                    wudup["environment"]["WUD_API_AUTH_BASIC_PASSWORD_FILE"],
                    SECRET_PATH,
                )
                self.assertEqual(
                    wudup["environment"]["WUD_API_AUTH_BASIC_USER"],
                    services["wud"]["environment"]["WUD_AUTH_ADMIN_USER"],
                )

    @unittest.skipUnless(_docker_compose_available(), "docker compose unavailable")
    def test_dotenv_reaches_wudup_and_fixed_paths_win(self) -> None:
        with tempfile.TemporaryDirectory(prefix="wudup-compose.") as tmp:
            project = Path(tmp)
            shutil.copy(EXAMPLES / "docker-compose.webui.yml", project / "docker-compose.yml")
            (project / ".env").write_text(
                "\n".join(
                    (
                        "HOST_DOCKER_BASE=/srv/stacks",
                        "WUD_COMPOSE_IGNORE_PATHS=old,archive",
                        "WUD_OUT_FILE=/elsewhere/images.todo",
                        "WUD_DB_PATH=/elsewhere/wudup.sqlite",
                        "WUD_WEB_PORT=8080",
                        "WUD_AUTH_ADMIN_USER=example-admin",
                        "WUD_AUTH_ADMIN_PASSWORD=example-only",
                        "WUD_API_AUTH_BASIC_USER=stale-user",
                    )
                )
                + "\n",
                encoding="utf-8",
            )
            result = subprocess.run(
                ["docker", "compose", "config", "--format", "json"],
                cwd=project,
                capture_output=True,
                text=True,
                check=True,
            )
        services = json.loads(result.stdout)["services"]
        wudup = services["wudup"]["environment"]
        self.assertEqual(wudup["WUD_COMPOSE_IGNORE_PATHS"], "old,archive")
        self.assertEqual(wudup["DOCKER_BASE"], "/srv/stacks")
        self.assertEqual(wudup["HOST_DOCKER_BASE"], "/srv/stacks")
        self.assertEqual(wudup["WUD_OUT_FILE"], "/out/images.todo")
        self.assertEqual(wudup["WUD_DB_PATH"], "/logs/wudup.sqlite")
        self.assertEqual(wudup["WUD_WEB_PORT"], "8080")
        self.assertNotIn("WUD_COMPOSE_IGNORE_PATHS", services["wud"]["environment"])
        self.assertNotIn("WUD_AUTH_ADMIN_PASSWORD", services["wud"]["environment"])
        self.assertEqual(services["wud"]["environment"]["WUD_AUTH_ADMIN_USER"], "example-admin")
        self.assertEqual(wudup["WUD_API_AUTH_BASIC_USER"], "example-admin")
        self.assertEqual(
            wudup["WUD_API_AUTH_BASIC_PASSWORD_FILE"], "/run/secrets/wud_api_password"
        )

    @unittest.skipUnless(_docker_compose_available(), "docker compose unavailable")
    def test_examples_render_without_dotenv(self) -> None:
        for name in COMPOSE_EXAMPLES:
            with self.subTest(name=name), tempfile.TemporaryDirectory(
                prefix="wudup-compose."
            ) as tmp:
                project = Path(tmp)
                shutil.copy(EXAMPLES / name, project / "docker-compose.yml")
                result = subprocess.run(
                    ["docker", "compose", "config", "--format", "json"],
                    cwd=project,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
