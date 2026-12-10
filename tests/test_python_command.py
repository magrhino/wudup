from __future__ import annotations

import os
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.test_python_compose_examples import _docker_compose_available

from wudup.command import (
    CommandError,
    CommandResult,
    CommandRunner,
    _signal_process,
    _terminate_interrupted_process,
)
from wudup.compose import ComposeCli


class CommandRunnerTests(unittest.TestCase):
    def test_command_result_properties(self) -> None:
        result = CommandResult(
            args=("echo", "hello"),
            cwd=None,
            returncode=0,
            stdout="hello\nworld\n",
            stderr="error1\nerror2",
        )
        self.assertTrue(result.ok)
        self.assertEqual(result.stdout_lines, ["hello", "world"])
        self.assertEqual(result.stderr_lines, ["error1", "error2"])
        self.assertEqual(result.display, "echo hello")

    def test_command_error_formatting(self) -> None:
        result = CommandResult(
            args=("false",),
            cwd=None,
            returncode=1,
        )
        error = CommandError(result)
        self.assertEqual(str(error), "Command failed with exit code 1: false")
        self.assertIs(error.result, result)

    @mock.patch("wudup.command.subprocess.run")
    def test_capture_success(self, run_mock: mock.Mock) -> None:
        run_mock.return_value = mock.Mock(
            returncode=0,
            stdout="captured out",
            stderr="captured err",
        )
        runner = CommandRunner()

        result = runner.capture(["ls", "-l"])

        self.assertTrue(result.ok)
        self.assertEqual(result.stdout, "captured out")
        self.assertEqual(result.stderr, "captured err")
        run_mock.assert_called_once()
        self.assertEqual(run_mock.call_args.args[0], ("ls", "-l"))

    @mock.patch("wudup.command.subprocess.run")
    def test_capture_failure_raises(self, run_mock: mock.Mock) -> None:
        run_mock.return_value = mock.Mock(
            returncode=2,
            stdout="",
            stderr="bad usage",
        )
        runner = CommandRunner()

        with self.assertRaises(CommandError) as cm:
            runner.capture(["ls", "--bad"])

        self.assertEqual(cm.exception.result.returncode, 2)
        self.assertEqual(cm.exception.result.stderr, "bad usage")

    @mock.patch("wudup.command.subprocess.run")
    def test_capture_failure_no_check(self, run_mock: mock.Mock) -> None:
        run_mock.return_value = mock.Mock(
            returncode=2,
            stdout="",
            stderr="bad usage",
        )
        runner = CommandRunner()

        result = runner.capture(["ls", "--bad"], check=False)

        self.assertFalse(result.ok)
        self.assertEqual(result.returncode, 2)

    @mock.patch("wudup.command.subprocess.run")
    def test_capture_os_error_handling(self, run_mock: mock.Mock) -> None:
        run_mock.side_effect = FileNotFoundError("No such file or directory")
        runner = CommandRunner()

        result = runner.capture(["nonexistent"], check=False)

        self.assertFalse(result.ok)
        self.assertEqual(result.returncode, 127)
        self.assertEqual(result.stderr, "No such file or directory")

    @mock.patch("wudup.command.subprocess.run")
    def test_capture_permission_error_handling(self, run_mock: mock.Mock) -> None:
        run_mock.side_effect = PermissionError("Permission denied")
        runner = CommandRunner()

        result = runner.capture(["/root/secret"], check=False)

        self.assertEqual(result.returncode, 126)

    @mock.patch("wudup.command.subprocess.run")
    def test_capture_timeout_returns_timeout_result(self, run_mock: mock.Mock) -> None:
        run_mock.side_effect = subprocess.TimeoutExpired(
            cmd=("slow",),
            timeout=2,
            output="partial out",
            stderr="partial err",
        )
        runner = CommandRunner()

        result = runner.capture(["slow"], check=False, timeout_seconds=2)

        self.assertFalse(result.ok)
        self.assertEqual(result.returncode, 124)
        self.assertEqual(result.stdout, "partial out")
        self.assertEqual(result.stderr, "partial err")
        self.assertEqual(run_mock.call_args.kwargs["timeout"], 2)

    @mock.patch("wudup.command.subprocess.run")
    def test_capture_timeout_decodes_bytes_output_and_stderr(
        self,
        run_mock: mock.Mock,
    ) -> None:
        run_mock.side_effect = subprocess.TimeoutExpired(
            cmd=("slow",),
            timeout=2,
            output=b"partial out bytes",
            stderr=b"partial err bytes",
        )
        runner = CommandRunner()

        result = runner.capture(["slow"], check=False, timeout_seconds=2)

        self.assertFalse(result.ok)
        self.assertEqual(result.returncode, 124)
        self.assertEqual(result.stdout, "partial out bytes")
        self.assertEqual(result.stderr, "partial err bytes")

    @mock.patch("wudup.command.subprocess.run")
    def test_capture_timeout_handles_none_output_and_stderr(
        self,
        run_mock: mock.Mock,
    ) -> None:
        run_mock.side_effect = subprocess.TimeoutExpired(
            cmd=("slow",),
            timeout=2,
            output=None,
            stderr=None,
        )
        runner = CommandRunner()

        result = runner.capture(["slow"], check=False, timeout_seconds=2)

        self.assertFalse(result.ok)
        self.assertEqual(result.returncode, 124)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "command timed out")

    @mock.patch("wudup.command.subprocess.run")
    def test_capture_lines(self, run_mock: mock.Mock) -> None:
        run_mock.return_value = mock.Mock(
            returncode=0,
            stdout="line1\nline2\n",
            stderr="",
        )
        runner = CommandRunner()

        lines = runner.capture_lines(["echo"])

        self.assertEqual(lines, ["line1", "line2"])

    @mock.patch("wudup.command.subprocess.run")
    def test_run_success(self, run_mock: mock.Mock) -> None:
        run_mock.return_value = mock.Mock(returncode=0)
        runner = CommandRunner()

        result = runner.run(["echo", "hello"])

        self.assertTrue(result.ok)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")

    @mock.patch("wudup.command.subprocess.run")
    def test_run_os_error_handling(self, run_mock: mock.Mock) -> None:
        run_mock.side_effect = FileNotFoundError("Missing")
        runner = CommandRunner()

        with self.assertRaises(CommandError) as cm:
            runner.run(["missing"])

        self.assertEqual(cm.exception.result.returncode, 127)
        self.assertIsInstance(cm.exception.__cause__, FileNotFoundError)

    @mock.patch("wudup.command.subprocess.run")
    def test_capture_check_chains_os_error(self, run_mock: mock.Mock) -> None:
        run_mock.side_effect = FileNotFoundError("Missing")
        runner = CommandRunner()

        with self.assertRaises(CommandError) as cm:
            runner.capture(["missing"], check=True)

        self.assertEqual(cm.exception.result.returncode, 127)
        self.assertIsInstance(cm.exception.__cause__, FileNotFoundError)

    @mock.patch("wudup.command.os.read")
    @mock.patch("wudup.command.os.close")
    @mock.patch("wudup.command.subprocess.Popen")
    def test_run_in_pty_success(
        self,
        popen_mock: mock.Mock,
        close_mock: mock.Mock,
        read_mock: mock.Mock,
    ) -> None:
        import wudup.command

        if getattr(wudup.command, "pty", None) is None:
            self.skipTest("pty not available on this platform")

        with mock.patch("wudup.command.pty.openpty") as openpty_mock:
            openpty_mock.return_value = (10, 11)
            read_mock.side_effect = [b"pty output", b""]
            process_mock = mock.Mock()
            process_mock.wait.return_value = 0
            popen_mock.return_value = process_mock

            with mock.patch("wudup.command._copy_terminal_size"), mock.patch("sys.stdout"):
                runner = CommandRunner()
                result = runner.run_in_pty(["some-command"])

        self.assertTrue(result.ok)
        self.assertEqual(result.stdout, "pty output")
        close_mock.assert_has_calls([mock.call(11), mock.call(10)], any_order=True)
        popen_mock.assert_called_once()
        self.assertEqual(popen_mock.call_args.kwargs["stdout"], 11)

    def test_run_in_pty_fallback_on_oserror(self) -> None:
        import wudup.command

        if getattr(wudup.command, "pty", None) is None:
            self.skipTest("pty not available on this platform")

        with mock.patch("wudup.command.pty.openpty") as openpty_mock:
            openpty_mock.side_effect = OSError("no pty")
            runner = CommandRunner()

            with mock.patch.object(runner, "run_streaming") as streaming_mock:
                streaming_mock.return_value = CommandResult(args=("foo",), cwd=None, returncode=0)
                result = runner.run_in_pty(["foo"])

        self.assertTrue(result.ok)
        streaming_mock.assert_called_once()

    @mock.patch("wudup.command.os.close")
    @mock.patch("wudup.command.subprocess.Popen")
    def test_run_in_pty_returns_error_when_child_cannot_start(
        self,
        popen_mock: mock.Mock,
        close_mock: mock.Mock,
    ) -> None:
        import wudup.command

        if getattr(wudup.command, "pty", None) is None:
            self.skipTest("pty not available on this platform")

        popen_mock.side_effect = FileNotFoundError("missing command")
        with (
            mock.patch("wudup.command.pty.openpty", return_value=(10, 11)),
            mock.patch("wudup.command._copy_terminal_size"),
        ):
            result = CommandRunner().run_in_pty(["missing"], check=False)

        self.assertFalse(result.ok)
        self.assertEqual(result.returncode, 127)
        close_mock.assert_has_calls([mock.call(11), mock.call(10)], any_order=True)

    @mock.patch("wudup.command.os.close")
    @mock.patch("wudup.command.subprocess.Popen")
    def test_run_in_pty_terminates_child_when_interrupted(
        self,
        popen_mock: mock.Mock,
        close_mock: mock.Mock,
    ) -> None:
        import wudup.command

        if getattr(wudup.command, "pty", None) is None:
            self.skipTest("pty not available on this platform")

        with mock.patch("wudup.command.pty.openpty") as openpty_mock:
            openpty_mock.return_value = (10, 11)
            read_mock = mock.Mock(side_effect=[b""])
            process_mock = mock.Mock()
            process_mock.poll.return_value = None
            process_mock.wait.side_effect = [KeyboardInterrupt, 0]
            popen_mock.return_value = process_mock

            with (
                mock.patch("wudup.command.os.read", read_mock),
                mock.patch("wudup.command._copy_terminal_size"),
                mock.patch("sys.stdout"),
                self.assertRaises(KeyboardInterrupt),
            ):
                CommandRunner().run_in_pty(["some-command"])

        process_mock.terminate.assert_called_once()
        process_mock.kill.assert_not_called()
        process_mock.wait.assert_has_calls(
            [mock.call(), mock.call(timeout=2.0)],
        )
        close_mock.assert_has_calls([mock.call(11), mock.call(10)], any_order=True)

    @mock.patch("wudup.command.subprocess.Popen")
    def test_run_streaming_success(self, popen_mock: mock.Mock) -> None:
        process_mock = mock.Mock()
        process_mock.stdout = ["out1\n", "out2\n"]
        process_mock.stderr = ["err1\n"]
        process_mock.wait.return_value = 0
        popen_mock.return_value = process_mock

        runner = CommandRunner()

        with mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            result = runner.run_streaming(["streaming_command"])

        self.assertTrue(result.ok)
        self.assertEqual(result.stdout, "out1\nout2\n")
        self.assertEqual(result.stderr, "err1\n")
        self.assertNotIn("start_new_session", popen_mock.call_args.kwargs)

    @unittest.skipUnless(os.name == "posix", "process groups are POSIX-only")
    @mock.patch("wudup.command.subprocess.Popen")
    def test_isolated_runner_starts_new_session(
        self,
        popen_mock: mock.Mock,
    ) -> None:
        process_mock = mock.Mock()
        process_mock.stdout = []
        process_mock.stderr = []
        process_mock.wait.return_value = 0
        popen_mock.return_value = process_mock

        with mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            CommandRunner(isolate_process_group=True).run_streaming(
                ["streaming_command"]
            )

        self.assertTrue(popen_mock.call_args.kwargs["start_new_session"])

    @mock.patch("wudup.command.subprocess.Popen")
    def test_run_streaming_oserror(self, popen_mock: mock.Mock) -> None:
        popen_mock.side_effect = FileNotFoundError("Missing streaming")
        runner = CommandRunner()

        result = runner.run_streaming(["missing"], check=False)

        self.assertFalse(result.ok)
        self.assertEqual(result.returncode, 127)

    @mock.patch("wudup.command.subprocess.Popen")
    def test_run_streaming_terminates_child_when_interrupted(
        self,
        popen_mock: mock.Mock,
    ) -> None:
        process_mock = mock.Mock()
        process_mock.stdout = []
        process_mock.stderr = []
        process_mock.poll.return_value = None
        process_mock.wait.side_effect = [KeyboardInterrupt, 0]
        popen_mock.return_value = process_mock

        with (
            mock.patch("sys.stdout"),
            mock.patch("sys.stderr"),
            self.assertRaises(KeyboardInterrupt),
        ):
            CommandRunner().run_streaming(["streaming_command"])

        process_mock.terminate.assert_called_once()
        process_mock.kill.assert_not_called()
        process_mock.wait.assert_has_calls(
            [mock.call(), mock.call(timeout=2.0)],
        )

    @mock.patch("wudup.command.subprocess.Popen")
    def test_run_streaming_kills_child_if_termination_times_out(
        self,
        popen_mock: mock.Mock,
    ) -> None:
        process_mock = mock.Mock()
        process_mock.stdout = []
        process_mock.stderr = []
        process_mock.poll.return_value = None
        process_mock.wait.side_effect = [
            KeyboardInterrupt,
            KeyboardInterrupt,
            subprocess.TimeoutExpired(cmd=("streaming_command",), timeout=2),
            KeyboardInterrupt,
            0,
        ]
        popen_mock.return_value = process_mock

        with (
            mock.patch("sys.stdout"),
            mock.patch("sys.stderr"),
            self.assertRaises(KeyboardInterrupt),
        ):
            CommandRunner().run_streaming(["streaming_command"])

        process_mock.terminate.assert_called_once()
        process_mock.kill.assert_called_once()
        process_mock.wait.assert_has_calls(
            [
                mock.call(),
                mock.call(timeout=2.0),
                mock.call(timeout=2.0),
                mock.call(),
                mock.call(),
            ],
        )

    @unittest.skipUnless(os.name == "posix", "process groups are POSIX-only")
    @mock.patch("wudup.command.os.killpg")
    def test_interrupted_cleanup_signals_process_group(
        self,
        killpg_mock: mock.Mock,
    ) -> None:
        process_mock = mock.Mock(pid=1234)
        process_mock.poll.return_value = None
        process_mock.wait.return_value = 0

        _terminate_interrupted_process(process_mock, process_group=True)

        killpg_mock.assert_called_once_with(1234, signal.SIGTERM)
        process_mock.terminate.assert_not_called()

    def test_interrupted_cleanup_skips_already_exited_process(self) -> None:
        process_mock = mock.Mock()
        process_mock.poll.return_value = 0

        _terminate_interrupted_process(process_mock)

        process_mock.terminate.assert_not_called()
        process_mock.kill.assert_not_called()
        process_mock.wait.assert_not_called()

    @unittest.skipUnless(os.name == "posix", "process groups are POSIX-only")
    @mock.patch("wudup.command.os.killpg", side_effect=OSError("group is gone"))
    def test_signal_process_falls_back_when_group_signal_fails(
        self,
        killpg_mock: mock.Mock,
    ) -> None:
        process_mock = mock.Mock(pid=1234)

        _signal_process(
            process_mock,
            signal.SIGTERM,
            process_mock.terminate,
            process_group=True,
        )

        killpg_mock.assert_called_once_with(1234, signal.SIGTERM)
        process_mock.terminate.assert_called_once_with()

    def test_signal_process_ignores_fallback_oserror(self) -> None:
        process_mock = mock.Mock(pid=None)
        fallback = mock.Mock(side_effect=OSError("already gone"))

        _signal_process(process_mock, signal.SIGTERM, fallback)

        fallback.assert_called_once_with()

    @mock.patch("wudup.command.subprocess.run")
    def test_cwd_and_env_passing(self, run_mock: mock.Mock) -> None:
        run_mock.return_value = mock.Mock(returncode=0)
        runner = CommandRunner(env={"BASE": "1"})

        with mock.patch.dict(os.environ, {"OS_VAR": "2"}, clear=True):
            runner.capture(
                ["pwd"],
                cwd=Path("/srv/wud"),
                env={"CALL_VAR": "3"},
            )

        run_mock.assert_called_once()
        kwargs = run_mock.call_args.kwargs
        self.assertEqual(kwargs["cwd"], "/srv/wud")
        self.assertEqual(kwargs["env"]["OS_VAR"], "2")
        self.assertEqual(kwargs["env"]["BASE"], "1")
        self.assertEqual(kwargs["env"]["CALL_VAR"], "3")

    @mock.patch("wudup.command.subprocess.run")
    def test_compose_commands_drop_wudup_deployment_env(
        self, run_mock: mock.Mock
    ) -> None:
        run_mock.return_value = mock.Mock(returncode=0)
        project_env = {
            "COMPOSE_PROJECT_NAME": "wudup",
            "COMPOSE_FILE": "docker-compose.yml",
            "COMPOSE_PATH_SEPARATOR": ":",
            "COMPOSE_PROFILES": "extras",
            "COMPOSE_ENV_FILES": ".env",
            "COMPOSE_DISABLE_ENV_FILE": "1",
            "WUD_AUTH_ADMIN_USER": "admin",
            "WUD_AUTH_ADMIN_PASSWORD": "example-wud-admin-password",
        }

        with mock.patch.dict(
            os.environ,
            {**project_env, "COMPOSE_PARALLEL_LIMIT": "2", "OS_VAR": "1"},
            clear=True,
        ):
            CommandRunner().capture(["/usr/bin/docker", "compose", "-f", "a.yml", "ps"])
            CommandRunner(env={"BASE": "1"}).run(["docker", "compose", "up", "-d"])
            CommandRunner().capture(["docker", "ps"])

        compose_capture, compose_run, docker_ps = (
            call.kwargs["env"] for call in run_mock.call_args_list
        )
        for env in (compose_capture, compose_run):
            self.assertTrue(set(project_env).isdisjoint(env))
            self.assertEqual(env["COMPOSE_PARALLEL_LIMIT"], "2")
            self.assertEqual(env["OS_VAR"], "1")
        self.assertEqual(compose_run["BASE"], "1")
        self.assertIsNone(docker_ps)

    @mock.patch("wudup.command.subprocess.run")
    def test_compose_commands_inherit_env_when_nothing_to_drop(
        self, run_mock: mock.Mock
    ) -> None:
        run_mock.return_value = mock.Mock(returncode=0)

        with mock.patch.dict(os.environ, {"OS_VAR": "1"}, clear=True):
            CommandRunner().capture(["docker", "compose", "ps"])

        self.assertIsNone(run_mock.call_args.kwargs["env"])

    def _compose_env(
        self, run_mock: mock.Mock, environ: dict[str, str], *, in_container: bool = True
    ) -> dict[str, str]:
        run_mock.return_value = mock.Mock(returncode=0)
        with (
            mock.patch.dict(os.environ, environ, clear=True),
            mock.patch("wudup.command.running_in_container", return_value=in_container),
        ):
            CommandRunner().capture(["docker", "compose", "config"])
            env = run_mock.call_args.kwargs["env"]
            CommandRunner().capture(["docker", "ps"])
        # Only Compose gets a changed environment.
        self.assertIsNone(run_mock.call_args.kwargs["env"])
        return environ if env is None else env

    @mock.patch("wudup.command.subprocess.run")
    def test_compose_uses_the_host_home(self, run_mock: mock.Mock) -> None:
        with tempfile.TemporaryDirectory(prefix="wudup-home.") as home:
            environ = {"HOME": home, "HOST_HOME": "/home/me", "OS_VAR": "1"}

            # Compose's environment overrides a stack's own .env, so it gets
            # nothing that only WUDup needs.
            self.assertEqual(
                self._compose_env(run_mock, environ), {"HOME": "/home/me", "OS_VAR": "1"}
            )

            (Path(home) / ".docker").mkdir()
            env = self._compose_env(run_mock, environ)

        self.assertEqual(env["HOME"], "/home/me")
        self.assertEqual(env["DOCKER_CONFIG"], f"{home}/.docker")

    @mock.patch("wudup.command.subprocess.run")
    def test_compose_never_reads_the_operators_docker_config(
        self, run_mock: mock.Mock
    ) -> None:
        with tempfile.TemporaryDirectory(prefix="wudup-home.") as host_home:
            (Path(host_home) / ".docker").mkdir()
            env = self._compose_env(run_mock, {"HOME": "/tmp", "HOST_HOME": host_home})

        self.assertEqual(env["HOME"], host_home)
        self.assertEqual(env["DOCKER_CONFIG"], "/tmp/.docker")

    @mock.patch("wudup.command.subprocess.run")
    def test_host_home_keeps_a_configured_docker_config(
        self, run_mock: mock.Mock
    ) -> None:
        env = self._compose_env(
            run_mock,
            {"HOME": "/tmp", "HOST_HOME": "/home/me", "DOCKER_CONFIG": "/config"},
        )

        self.assertEqual(env["DOCKER_CONFIG"], "/config")

    @mock.patch("wudup.command.subprocess.run")
    def test_unusable_host_home_is_ignored(self, run_mock: mock.Mock) -> None:
        for value in ("", " ", "home/me", "C:\\Users\\me"):
            with self.subTest(value=value):
                env = self._compose_env(run_mock, {"HOME": "/tmp", "HOST_HOME": value})

                self.assertEqual(env, {"HOME": "/tmp"})

    @mock.patch("wudup.command.subprocess.run")
    def test_compose_gets_the_stacks_folder_as_pwd(self, run_mock: mock.Mock) -> None:
        environ = {"PWD": "/app", "OLDPWD": "/", "OS_VAR": "1"}

        # Compose fills in the folder it runs in.
        for in_container in (True, False):
            with self.subTest(in_container=in_container):
                env = self._compose_env(run_mock, environ, in_container=in_container)
                self.assertEqual(env, {"OS_VAR": "1"})

        # With HOST_DOCKER_BASE that folder is WUDup's path, not the host's.
        with mock.patch.dict(os.environ, environ, clear=True):
            CommandRunner().capture([
                "docker", "compose", "--project-directory", "/srv/docker/app",
                "-f", "compose.yml", "config",
            ])
        self.assertEqual(
            run_mock.call_args.kwargs["env"], {"OS_VAR": "1", "PWD": "/srv/docker/app"}
        )

    @mock.patch("wudup.command.subprocess.run")
    def test_compose_drops_only_the_container_hostname(
        self, run_mock: mock.Mock
    ) -> None:
        environ = {"HOSTNAME": "b7517fc98add", "OS_VAR": "1"}

        env = self._compose_env(run_mock, environ)
        self.assertEqual(env, {"OS_VAR": "1"})
        env = self._compose_env(run_mock, environ, in_container=False)
        self.assertEqual(env["HOSTNAME"], "b7517fc98add")

    @unittest.skipUnless(_docker_compose_available(), "docker compose unavailable")
    def test_real_compose_resolves_home_paths_from_host_home(self) -> None:
        docker_config = os.environ.get("DOCKER_CONFIG") or str(Path.home() / ".docker")
        with tempfile.TemporaryDirectory(prefix="wudup-home.") as tmp:
            (Path(tmp) / "compose.yml").write_text(
                "services:\n  app:\n    image: alpine\n    volumes:\n"
                "      - ~/one:/one\n      - ${HOME}/two:/two\n"
                "      - ${WUDUP_TEST_MISSING:-/srv/three}:/three\n",
                encoding="utf-8",
            )

            def sources(**env: str) -> list[str]:
                runner = CommandRunner(
                    env={"HOME": "/tmp", "DOCKER_CONFIG": docker_config, **env}
                )
                mounts = ComposeCli(runner=runner).service_bind_mounts(tmp, "compose.yml")
                return [mount.source for mount in mounts]

            self.assertEqual(sources(HOST_HOME=""), ["/srv/three", "/tmp/one", "/tmp/two"])
            self.assertEqual(
                sources(HOST_HOME="/home/me"),
                ["/home/me/one", "/home/me/two", "/srv/three"],
            )

    @unittest.skipUnless(_docker_compose_available(), "docker compose unavailable")
    def test_real_compose_resolves_pwd_to_the_stacks_folder(self) -> None:
        docker_config = os.environ.get("DOCKER_CONFIG") or str(Path.home() / ".docker")
        with tempfile.TemporaryDirectory(prefix="wudup-pwd.") as tmp:
            stack, host_stack = Path(tmp).resolve() / "stack", Path(tmp).resolve() / "host"
            for directory in (stack, host_stack):
                directory.mkdir()
                (directory / "compose.yml").write_text(
                    "services:\n  app:\n    image: alpine\n    volumes:\n"
                    "      - ${PWD}/data:/data\n",
                    encoding="utf-8",
                )
                # The shell's PWD beats a stack's .env, so Compose's must too.
                (directory / ".env").write_text("PWD=/elsewhere\n", encoding="utf-8")
            runner = CommandRunner(env={"PWD": "/app", "DOCKER_CONFIG": docker_config})

            def sources(project_directory: Path | None = None) -> list[str]:
                mounts = ComposeCli(runner=runner).service_bind_mounts(
                    stack, "compose.yml", project_directory=project_directory
                )
                return [mount.source for mount in mounts]

            self.assertEqual(sources(), [f"{stack}/data"])
            self.assertEqual(sources(host_stack), [f"{host_stack}/data"])


if __name__ == "__main__":
    unittest.main()
