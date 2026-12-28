"""Subprocess helpers for the Python updater."""

from __future__ import annotations

import codecs
import errno
import os
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import threading
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO, TypedDict

from . import request_scope
from .container_identity import running_in_container

try:  # pragma: no cover - platform availability is covered by fallback tests.
    import fcntl
    import pty
    import termios
except ImportError:  # pragma: no cover - Windows fallback.
    fcntl = None  # type: ignore[assignment]
    pty = None  # type: ignore[assignment]
    termios = None  # type: ignore[assignment]


CommandArg = str | os.PathLike[str]
STREAM_TAIL_LINES = 200
MAX_WINSIZE_VALUE = 65535
INTERRUPTED_PROCESS_GRACE_SECONDS = 2.0


@dataclass(frozen=True)
class CommandResult:
    args: tuple[str, ...]
    cwd: Path | None
    returncode: int
    stdout: str = ""
    stderr: str = ""
    stdout_truncated: bool = False
    stderr_truncated: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    @property
    def stdout_lines(self) -> list[str]:
        return self.stdout.splitlines()

    @property
    def stderr_lines(self) -> list[str]:
        return self.stderr.splitlines()

    @property
    def display(self) -> str:
        return display_command(self.args)


class CommandError(RuntimeError):
    """Raised when a checked subprocess exits unsuccessfully."""

    def __init__(self, result: CommandResult) -> None:
        super().__init__(
            f"Command failed with exit code {result.returncode}: {result.display}"
        )
        self.result = result


class CommandRunner:
    """Small subprocess wrapper with explicit argv lists and optional base env."""

    def __init__(
        self,
        env: Mapping[str, str] | None = None,
        *,
        isolate_process_group: bool = False,
    ) -> None:
        self._env = dict(env) if env is not None else None
        self._isolate_process_group = isolate_process_group
        # Kept open in commands, so a run's lock lasts as long as its commands.
        self.inherited_descriptors: tuple[int, ...] = ()

    def capture(
        self,
        args: Sequence[CommandArg],
        *,
        cwd: str | Path | None = None,
        env: Mapping[str, str] | None = None,
        check: bool = True,
        timeout_seconds: float | None = None,
    ) -> CommandResult:
        """Run a command and capture stdout/stderr as text."""

        argv = normalize_args(args)
        cwd_path = Path(cwd) if cwd is not None else None
        merged_env = self._command_env(argv, env)

        def execute() -> tuple[CommandResult, OSError | None]:
            with request_scope.timed(_timing_phase(argv)):
                return self._capture_once(argv, cwd_path, merged_env, timeout_seconds)

        if _is_reusable_read(argv):
            result, os_error = request_scope.reuse_read(
                (
                    argv,
                    cwd_path,
                    None if merged_env is None else tuple(sorted(merged_env.items())),
                    timeout_seconds,
                ),
                execute,
            )
        else:
            result, os_error = execute()
        if check and not result.ok:
            raise CommandError(result) from os_error
        return result

    def _capture_once(
        self,
        argv: tuple[str, ...],
        cwd_path: Path | None,
        merged_env: dict[str, str] | None,
        timeout_seconds: float | None,
    ) -> tuple[CommandResult, OSError | None]:
        os_error: OSError | None = None
        try:
            # Security audit: argv stays a tuple and shell=False is the subprocess default.
            completed = subprocess.run(  # nosemgrep
                argv,
                cwd=str(cwd_path) if cwd_path is not None else None,
                env=merged_env,
                stdin=subprocess.DEVNULL,
                pass_fds=self.inherited_descriptors,
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout_seconds,
            )
            result = CommandResult(
                args=argv,
                cwd=cwd_path,
                returncode=completed.returncode,
                stdout=completed.stdout,
                stderr=completed.stderr,
            )
        except subprocess.TimeoutExpired as exc:
            result = CommandResult(
                args=argv,
                cwd=cwd_path,
                returncode=124,
                stdout=_decode_timeout_output(exc.stdout),
                stderr=_decode_timeout_output(exc.stderr) or "command timed out",
            )
        except OSError as exc:
            os_error = exc
            result = _result_from_os_error(argv, cwd_path, exc)
        return result, os_error

    def capture_lines(
        self,
        args: Sequence[CommandArg],
        *,
        cwd: str | Path | None = None,
        env: Mapping[str, str] | None = None,
        check: bool = True,
        timeout_seconds: float | None = None,
    ) -> list[str]:
        """Run a command and return stdout split into lines."""

        return self.capture(
            args,
            cwd=cwd,
            env=env,
            check=check,
            timeout_seconds=timeout_seconds,
        ).stdout_lines

    def run(
        self,
        args: Sequence[CommandArg],
        *,
        cwd: str | Path | None = None,
        env: Mapping[str, str] | None = None,
        check: bool = True,
    ) -> CommandResult:
        """Run a command without capturing output."""

        argv = normalize_args(args)
        cwd_path = Path(cwd) if cwd is not None else None
        os_error: OSError | None = None
        try:
            completed = subprocess.run(
                argv,
                cwd=str(cwd_path) if cwd_path is not None else None,
                env=self._command_env(argv, env),
                stdin=subprocess.DEVNULL,
                pass_fds=self.inherited_descriptors,
                check=False,
            )
            result = CommandResult(
                args=argv,
                cwd=cwd_path,
                returncode=completed.returncode,
            )
        except OSError as exc:
            os_error = exc
            result = _result_from_os_error(argv, cwd_path, exc)
        if check and not result.ok:
            raise CommandError(result) from os_error
        return result

    def run_in_pty(
        self,
        args: Sequence[CommandArg],
        *,
        cwd: str | Path | None = None,
        env: Mapping[str, str] | None = None,
        check: bool = True,
    ) -> CommandResult:
        """Run a mutating command.

        Attach stdout/stderr to a real PTY so tools such as Docker Compose keep
        their native progress UI while still returning a bounded output tail.
        """

        if os.name != "posix" or pty is None:
            return self.run_streaming(args, cwd=cwd, env=env, check=check)

        argv = normalize_args(args)
        cwd_path = Path(cwd) if cwd is not None else None
        tail = _TextTail(STREAM_TAIL_LINES)
        decoder = codecs.getincrementaldecoder("utf-8")("replace")

        try:
            master_fd, slave_fd = pty.openpty()
        except OSError:
            return self.run_streaming(args, cwd=cwd, env=env, check=check)

        _copy_terminal_size(slave_fd, sys.stdout)
        try:
            process = subprocess.Popen(
                argv,
                cwd=str(cwd_path) if cwd_path is not None else None,
                env=self._command_env(argv, env),
                stdin=subprocess.DEVNULL,
                pass_fds=self.inherited_descriptors,
                stdout=slave_fd,
                stderr=slave_fd,
                close_fds=True,
                **_process_group_popen_kwargs(self._isolate_process_group),
            )
        except OSError as exc:
            os.close(slave_fd)
            os.close(master_fd)
            result = _result_from_os_error(argv, cwd_path, exc)
            if check and not result.ok:
                raise CommandError(result) from exc
            return result

        try:
            os.close(slave_fd)
            while True:
                try:
                    chunk = os.read(master_fd, 4096)
                except OSError as exc:
                    if exc.errno == errno.EINTR:
                        continue
                    if exc.errno == errno.EIO:
                        break
                    raise
                if not chunk:
                    break
                _write_stream_bytes(sys.stdout, chunk)
                tail.feed(decoder.decode(chunk))

            returncode = process.wait()
            tail.feed(decoder.decode(b"", final=True))
            tail.close()
        except BaseException:
            _terminate_interrupted_process(
                process,
                process_group=self._isolate_process_group,
            )
            raise
        finally:
            os.close(master_fd)

        result = CommandResult(
            args=argv,
            cwd=cwd_path,
            returncode=returncode,
            stdout=tail.text,
            stderr="",
            stdout_truncated=tail.truncated,
            stderr_truncated=False,
        )
        if check and not result.ok:
            raise CommandError(result)
        return result

    def run_streaming(
        self,
        args: Sequence[CommandArg],
        *,
        cwd: str | Path | None = None,
        env: Mapping[str, str] | None = None,
        check: bool = True,
        tail_lines: int = STREAM_TAIL_LINES,
    ) -> CommandResult:
        """Run a command, stream output live, and keep a bounded output tail."""

        argv = normalize_args(args)
        cwd_path = Path(cwd) if cwd is not None else None
        stdout_tail: deque[str] = deque(maxlen=tail_lines)
        stderr_tail: deque[str] = deque(maxlen=tail_lines)
        stdout_count = [0]
        stderr_count = [0]
        threads: list[threading.Thread] = []
        try:
            process = subprocess.Popen(
                argv,
                cwd=str(cwd_path) if cwd_path is not None else None,
                env=self._command_env(argv, env),
                stdin=subprocess.DEVNULL,
                pass_fds=self.inherited_descriptors,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                **_process_group_popen_kwargs(self._isolate_process_group),
            )
        except OSError as exc:
            result = _result_from_os_error(argv, cwd_path, exc)
            if check and not result.ok:
                raise CommandError(result) from exc
            return result

        try:
            threads = [
                threading.Thread(
                    target=_stream_pipe,
                    args=(process.stdout, sys.stdout, stdout_tail, stdout_count),
                    daemon=True,
                ),
                threading.Thread(
                    target=_stream_pipe,
                    args=(process.stderr, sys.stderr, stderr_tail, stderr_count),
                    daemon=True,
                ),
            ]
            for thread in threads:
                thread.start()
            returncode = process.wait()
            for thread in threads:
                thread.join()
        except BaseException:
            _terminate_interrupted_process(
                process,
                process_group=self._isolate_process_group,
            )
            for thread in threads:
                thread.join(timeout=INTERRUPTED_PROCESS_GRACE_SECONDS)
            raise

        result = CommandResult(
            args=argv,
            cwd=cwd_path,
            returncode=returncode,
            stdout="".join(stdout_tail),
            stderr="".join(stderr_tail),
            stdout_truncated=stdout_count[0] > tail_lines,
            stderr_truncated=stderr_count[0] > tail_lines,
        )
        if check and not result.ok:
            raise CommandError(result)
        return result

    def environment_key(self) -> tuple[tuple[str, str], ...] | None:
        """Hashable identity of this runner's base environment overrides."""

        return None if self._env is None else tuple(sorted(self._env.items()))

    def _command_env(
        self,
        argv: tuple[str, ...],
        env: Mapping[str, str] | None,
    ) -> dict[str, str] | None:
        merged = self._merged_env(env)
        if not _is_compose_command(argv):
            return merged
        source = os.environ if merged is None else merged
        excluded = _COMPOSE_EXCLUDED_ENV | _WUDUP_PATH_ENV
        if running_in_container():
            excluded |= _CONTAINER_ENV
        host_home = _host_home(source)
        project_directory = _compose_project_directory(argv)
        if not host_home and not project_directory and excluded.isdisjoint(source):
            return merged
        compose_env = {
            name: value for name, value in source.items() if name not in excluded
        }
        if project_directory:
            # Compose fills in PWD from the folder it runs in, which is WUDup's
            # path for the stack; the host's is the project directory.
            compose_env["PWD"] = project_directory
        if host_home:
            # The Docker CLI finds registry logins and plugins under HOME, so
            # keep it on WUDup's own Docker config when either home has one.
            # Everything set here overrides a stack's own .env.
            docker_config = Path(source.get("HOME") or Path.home()) / ".docker"
            if not source.get("DOCKER_CONFIG") and (
                docker_config.is_dir() or Path(host_home, ".docker").is_dir()
            ):
                compose_env["DOCKER_CONFIG"] = str(docker_config)
            compose_env["HOME"] = host_home
        return compose_env

    def _merged_env(self, env: Mapping[str, str] | None) -> dict[str, str] | None:
        if self._env is None and env is None:
            return None
        merged = os.environ.copy()
        if self._env is not None:
            merged.update(self._env)
        if env is not None:
            merged.update(env)
        return merged


# Compose options WUDup itself passes before the Compose subcommand. Anything
# else before a subcommand makes the command ineligible for reuse.
_COMPOSE_OPTIONS_WITH_VALUE = frozenset(
    {"-f", "--file", "-p", "--project-name", "--project-directory", "--env-file"}
)
# Compose reads these to choose a project's name, files, profiles, and env
# files, or to skip the project's .env. In WUDup's environment they describe
# the WUDup deployment itself, so they must not retarget the stacks WUDup runs
# Compose for.
_COMPOSE_PROJECT_ENV = frozenset(
    {
        "COMPOSE_DISABLE_ENV_FILE",
        "COMPOSE_ENV_FILES",
        "COMPOSE_FILE",
        "COMPOSE_PATH_SEPARATOR",
        "COMPOSE_PROFILES",
        "COMPOSE_PROJECT_NAME",
    }
)
# WUD's bootstrap administrator reaches WUDup's environment through the Compose
# .env file. Keep it out of managed stacks, which could otherwise interpolate it.
_WUD_BOOTSTRAP_ENV = frozenset({"WUD_AUTH_ADMIN_PASSWORD", "WUD_AUTH_ADMIN_USER"})
_COMPOSE_EXCLUDED_ENV = _COMPOSE_PROJECT_ENV | _WUD_BOOTSTRAP_ENV
# Docker sets HOSTNAME to WUDup's container ID, which would override a stack's
# own .env. On a host it is the operator's own variable.
_CONTAINER_ENV = frozenset({"HOSTNAME"})
HOST_HOME_ENV = "HOST_HOME"
# Where WUDup runs, and what it gives Compose as HOME instead.
_WUDUP_PATH_ENV = frozenset({"OLDPWD", "PWD", HOST_HOME_ENV})
_REUSABLE_DOCKER_READS = frozenset({"inspect", "ps", "version"})
_REUSABLE_COMPOSE_READS = frozenset({"config", "ps", "version"})


def _host_home(environ: Mapping[str, str]) -> str:
    value = environ.get(HOST_HOME_ENV, "").strip()
    # The Compose examples fill this from the operator's shell; ignore a value
    # that is not a path on the Docker host rather than failing at startup.
    return value if os.path.isabs(value) else ""


def _compose_project_directory(argv: Sequence[str]) -> str:
    """Return the ``--project-directory`` WUDup passes to Compose, if any."""

    options = argv[2:4]
    return options[1] if len(options) == 2 and options[0] == "--project-directory" else ""


def compose_home(environ: Mapping[str, str]) -> str:
    """Return what Compose resolves ``~`` and ``${HOME}`` to for managed stacks."""

    return _host_home(environ) or environ.get("HOME") or str(Path.home())


def _timing_phase(argv: tuple[str, ...]) -> str:
    return "docker" if argv and Path(argv[0]).name == "docker" else "command"


def _compose_subcommand(tokens: Sequence[str]) -> str:
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token in _COMPOSE_OPTIONS_WITH_VALUE:
            index += 2
            continue
        if token.startswith("-"):
            return ""
        return token
    return ""


def _is_compose_command(argv: Sequence[str]) -> bool:
    return len(argv) > 1 and Path(argv[0]).name == "docker" and argv[1] == "compose"


def _is_reusable_read(argv: tuple[str, ...]) -> bool:
    """Whether a request may reuse this Docker command's earlier result.

    Only commands that read Docker or Compose state qualify, so reuse can never
    skip a pull, restart, or rewrite. Parsing fails closed: a global option or
    an option WUDup does not pass makes the command ineligible, because its
    value could otherwise be mistaken for a read subcommand.
    """

    if len(argv) < 2 or Path(argv[0]).name != "docker":
        return False
    command = argv[1]
    if command == "compose":
        return _compose_subcommand(argv[2:]) in _REUSABLE_COMPOSE_READS
    if command == "image":
        return len(argv) > 2 and argv[2] == "inspect"
    return command in _REUSABLE_DOCKER_READS


def normalize_args(args: Sequence[CommandArg]) -> tuple[str, ...]:
    return tuple(os.fspath(arg) for arg in args)


class _ProcessGroupPopenOptions(TypedDict, total=False):
    start_new_session: bool


def _process_group_popen_kwargs(
    isolate_process_group: bool,
) -> _ProcessGroupPopenOptions:
    """Return POSIX isolation options when interruption must include descendants."""

    if isolate_process_group and os.name == "posix":
        return {"start_new_session": True}
    return {}


def display_command(args: Sequence[CommandArg]) -> str:
    return shlex.join(normalize_args(args))


def _stream_pipe(
    source: TextIO | None,
    target: TextIO,
    tail: deque[str],
    count: list[int],
) -> None:
    if source is None:
        return
    for line in source:
        count[0] += 1
        tail.append(line)
        try:
            target.write(line)
            target.flush()
        except OSError:
            pass


def _terminate_interrupted_process(
    process: subprocess.Popen,
    *,
    process_group: bool = False,
) -> None:
    """Stop and reap a child after the caller was interrupted."""

    if process.poll() is not None:
        return

    _signal_process(
        process,
        signal.SIGTERM,
        process.terminate,
        process_group=process_group,
    )

    try:
        _wait_ignoring_keyboard_interrupt(
            process,
            timeout=INTERRUPTED_PROCESS_GRACE_SECONDS,
        )
    except subprocess.TimeoutExpired:
        _signal_process(
            process,
            getattr(signal, "SIGKILL", signal.SIGTERM),
            process.kill,
            process_group=process_group,
        )
        _wait_ignoring_keyboard_interrupt(process)


def _signal_process(
    process: subprocess.Popen,
    signum: int,
    fallback: Callable[[], object],
    *,
    process_group: bool = False,
) -> None:
    """Signal a process group on POSIX, with a direct-process fallback."""

    if process_group and os.name == "posix" and isinstance(
        getattr(process, "pid", None), int
    ):
        try:
            os.killpg(process.pid, signum)
            return
        except OSError:
            pass
    try:
        fallback()
    except OSError:
        pass


def _wait_ignoring_keyboard_interrupt(
    process: subprocess.Popen,
    *,
    timeout: float | None = None,
) -> None:
    """Wait until a child is reaped, even if cleanup is interrupted again."""

    while True:
        try:
            if timeout is None:
                process.wait()
            else:
                process.wait(timeout=timeout)
            return
        except KeyboardInterrupt:
            continue


class _TextTail:
    def __init__(self, max_lines: int) -> None:
        self.max_lines = max_lines
        self.lines: deque[str] = deque(maxlen=max_lines)
        self.line_count = 0
        self.partial = ""

    def feed(self, text: str) -> None:
        if not text:
            return
        combined = self.partial + text
        parts = combined.splitlines(keepends=True)
        if combined and not combined.endswith(("\n", "\r")):
            self.partial = parts.pop() if parts else combined
        else:
            self.partial = ""
        for part in parts:
            self._append(part)
        self._flush_long_partial()

    def close(self) -> None:
        if self.partial:
            self._append(self.partial)
            self.partial = ""

    @property
    def text(self) -> str:
        return "".join(self.lines)

    @property
    def truncated(self) -> bool:
        return self.line_count > self.max_lines

    def _append(self, line: str) -> None:
        self.line_count += 1
        self.lines.append(line)

    def _flush_long_partial(self) -> None:
        while len(self.partial) > 8192:
            self._append(self.partial[:8192])
            self.partial = self.partial[8192:]


def _write_stream_bytes(target: TextIO, chunk: bytes) -> None:
    try:
        buffer = getattr(target, "buffer", None)
        if buffer is not None:
            buffer.write(chunk)
            buffer.flush()
        else:
            target.write(chunk.decode("utf-8", errors="replace"))
            target.flush()
    except OSError:
        pass


def _copy_terminal_size(slave_fd: int, stream: TextIO) -> None:
    if fcntl is None or termios is None:
        return
    try:
        size = _terminal_size_bytes(stream)
        fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, size)
    except (OSError, ValueError):
        return


def _terminal_size_bytes(stream: TextIO) -> bytes:
    fileno = getattr(stream, "fileno", None)
    if fileno is not None:
        try:
            stream_fd = fileno()
            if stream_fd >= 0:
                size = fcntl.ioctl(stream_fd, termios.TIOCGWINSZ, b"\0" * 8)
                rows, columns, _xpixels, _ypixels = struct.unpack("HHHH", size)
                if rows > 0 and columns > 0:
                    return size
        except (OSError, ValueError):
            pass

    terminal_size = shutil.get_terminal_size(fallback=(80, 24))
    lines = min(max(terminal_size.lines, 1), MAX_WINSIZE_VALUE)
    columns = min(max(terminal_size.columns, 1), MAX_WINSIZE_VALUE)
    return struct.pack("HHHH", lines, columns, 0, 0)


def _result_from_os_error(
    args: tuple[str, ...],
    cwd: Path | None,
    exc: OSError,
) -> CommandResult:
    return CommandResult(
        args=args,
        cwd=cwd,
        returncode=_os_error_returncode(exc),
        stderr=str(exc),
    )


def _decode_timeout_output(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value


def _os_error_returncode(exc: OSError) -> int:
    if isinstance(exc, FileNotFoundError):
        return 127
    if isinstance(exc, PermissionError):
        return 126
    return exc.errno or 1
