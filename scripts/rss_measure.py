"""Compile and invoke the portable C wait4 RSS launcher.

License: MITNC-1.0 (LicenseRef-MITNC-1.0), source-available.
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import signal
import subprocess
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
SOURCE = HERE / "rss_measure.c"
_DEFAULT_BUILD: tempfile.TemporaryDirectory[str] | None = None
_DEFAULT_LAUNCHER: pathlib.Path | None = None


class RssMeasureError(RuntimeError):
    """Raised when the launcher cannot compile, run, or parse a measurement."""


def cc_bin() -> str:
    return os.environ.get("CC", "cc") or "cc"


def compile_launcher(build_dir: str | pathlib.Path) -> pathlib.Path:
    """Compile scripts/rss_measure.c into build_dir and return the binary path."""
    dest_dir = pathlib.Path(build_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    binary = dest_dir / "rss_measure"
    if not SOURCE.is_file():
        raise RssMeasureError(f"missing launcher source {SOURCE}")
    cmd = [cc_bin(), "-std=c11", "-O2", "-Wall", "-Wextra", str(SOURCE), "-o", str(binary)]
    try:
        built = subprocess.run(
            cmd,
            text=True,
            capture_output=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RssMeasureError(f"failed to compile RSS launcher: {exc}") from exc
    if built.returncode != 0 or not binary.is_file():
        detail = (built.stderr or built.stdout or "").strip()
        raise RssMeasureError(f"RSS launcher compile failed (exit {built.returncode}): {detail}")
    binary.chmod(0o755)
    return binary


def default_launcher() -> pathlib.Path:
    """Return a process-lifetime compiled launcher outside the repository."""
    global _DEFAULT_BUILD, _DEFAULT_LAUNCHER
    if _DEFAULT_LAUNCHER is not None and _DEFAULT_LAUNCHER.is_file():
        return _DEFAULT_LAUNCHER
    _DEFAULT_BUILD = tempfile.TemporaryDirectory(prefix="krait-rss-measure-")
    _DEFAULT_LAUNCHER = compile_launcher(_DEFAULT_BUILD.name)
    return _DEFAULT_LAUNCHER


def true_command() -> list[str]:
    if pathlib.Path("/bin/true").is_file():
        return ["/bin/true"]
    found = shutil.which("true")
    if found:
        return [found]
    return ["sh", "-c", "true"]


def _parse_result(path: pathlib.Path) -> tuple[float, int, int, int, str]:
    if not path.is_file():
        raise RssMeasureError(f"launcher wrote no JSON at {path}")
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise RssMeasureError("launcher JSON was empty")
    try:
        data = json.loads(text.splitlines()[-1])
    except json.JSONDecodeError as exc:
        raise RssMeasureError(f"launcher JSON was malformed: {text}") from exc
    try:
        wall_ms = float(data["wall_ms"])
        maxrss_kb = int(data["maxrss_kb"])
        exit_code = int(data["exit_code"])
        exec_errno = int(data.get("exec_errno", 0))
    except (KeyError, TypeError, ValueError) as exc:
        raise RssMeasureError(f"launcher JSON missing fields: {data}") from exc
    if maxrss_kb < 0 or wall_ms < 0:
        raise RssMeasureError(f"launcher reported negative metrics: {data}")
    if exec_errno < 0:
        raise RssMeasureError(f"launcher reported negative exec_errno: {data}")
    raw_stage = data.get("exec_stage", None)
    if raw_stage is None:
        exec_stage = ""
    elif isinstance(raw_stage, str):
        exec_stage = raw_stage
    else:
        raise RssMeasureError(f"launcher reported non-string exec_stage: {data}")
    return wall_ms, maxrss_kb, exit_code, exec_errno, exec_stage


def run_measured(
    cmd: list[str],
    cwd: str | pathlib.Path | None = None,
    timeout: float = 120.0,
    capture_stdout_path: str | None = None,
    capture_stderr_path: str | None = None,
    check: bool = True,
    launcher: str | pathlib.Path | None = None,
) -> tuple[float, int, int]:
    """Run cmd under the C wait4 launcher. Returns (wall_ms, maxrss_kb, returncode)."""
    if not cmd:
        raise RssMeasureError("run_measured requires a non-empty command")
    if timeout <= 0:
        raise RssMeasureError("timeout must be positive")
    binary = pathlib.Path(launcher) if launcher is not None else default_launcher()
    if not binary.is_file():
        raise RssMeasureError(f"launcher binary missing: {binary}")

    with tempfile.TemporaryDirectory(prefix="krait-rss-run-") as td:
        result_path = pathlib.Path(td) / "result.json"
        stdout_path = capture_stdout_path if capture_stdout_path else "/dev/null"
        stderr_path = capture_stderr_path if capture_stderr_path else "/dev/null"
        timeout_ms = max(1, int(timeout * 1000.0))
        launch = [
            str(binary),
            "--out",
            str(result_path),
            "--stdout",
            stdout_path,
            "--stderr",
            stderr_path,
            "--timeout-ms",
            str(timeout_ms),
        ]
        if cwd is not None:
            launch.extend(["--cwd", str(cwd)])
        launch.append("--")
        launch.extend(cmd)
        try:
            proc = subprocess.run(
                launch,
                text=True,
                capture_output=True,
                check=False,
                timeout=timeout + 5.0,
                start_new_session=True,
            )
        except subprocess.TimeoutExpired as exc:
            if exc.pid:
                try:
                    os.killpg(exc.pid, signal.SIGKILL)
                except OSError:
                    pass
            raise RssMeasureError(f"launcher timed out after {timeout}s: {cmd[0]}") from exc
        except OSError as exc:
            raise RssMeasureError(f"failed to start launcher: {exc}") from exc
        # Parse JSON even when the launcher exits 126 (exec/setup pipe error):
        # wrappers may drop stderr, so exec_errno/exec_stage in JSON is durable.
        try:
            wall_ms, maxrss_kb, exit_code, exec_errno, exec_stage = _parse_result(
                result_path
            )
        except RssMeasureError:
            if proc.returncode not in (0, 126):
                detail = (proc.stderr or proc.stdout or "").strip()
                raise RssMeasureError(
                    f"launcher exited {proc.returncode}: {detail}"
                ) from None
            raise
        # Launcher exits 126 only on exec/setup pipe failure. A child that
        # itself exits 126 (exec_errno=0, launcher rc=0) is a normal exit.
        if exec_errno != 0 or proc.returncode == 126:
            stderr_detail = (proc.stderr or "").strip()
            stage_part = f" exec_stage={exec_stage}" if exec_stage else ""
            stderr_part = f" stderr={stderr_detail}" if stderr_detail else ""
            raise RssMeasureError(
                f"exec failed for {cmd[0]}: exec_errno={exec_errno} "
                f"exit_code={exit_code}{stage_part}{stderr_part}"
            )
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            raise RssMeasureError(f"launcher exited {proc.returncode}: {detail}")
    if check and exit_code != 0:
        raise RssMeasureError(f"{cmd[0]} exited {exit_code}")
    return wall_ms, maxrss_kb, exit_code


def measure_floor_kb(launcher: str | pathlib.Path | None = None) -> int:
    """Return the launcher maxrss_kb for a trivial true binary."""
    _wall, maxrss_kb, rc = run_measured(
        true_command(),
        timeout=10.0,
        check=True,
        launcher=launcher,
    )
    if rc != 0:
        raise RssMeasureError(f"true exited {rc}")
    return maxrss_kb
