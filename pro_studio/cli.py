"""CLI entrypoint for studio-3d-pro with clean restart and zero-cache startup."""

from __future__ import annotations

import argparse
import atexit
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Callable, Optional, Sequence

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8750
_PRO_CMDLINE_MARKERS = ("pro_studio.cli", "app_pro:app", "app_pro.py")
_PID_RE = re.compile(r"pid=(\d+)")


def get_project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def get_pid_file(project_root: Optional[Path] = None) -> Path:
    env_path = os.environ.get("PRO_PID_FILE", "").strip()
    if env_path:
        return Path(env_path).resolve()
    root = Path(project_root or get_project_root()).resolve()
    return root / "outputs" / "pro_studio.pid"


def _resolve_default_port() -> int:
    raw = os.environ.get("PRO_PORT", str(DEFAULT_PORT)).strip()
    try:
        port = int(raw)
        if 1 <= port <= 65535:
            return port
    except ValueError:
        pass
    return DEFAULT_PORT


def is_server_running(host: str, port: int, *, timeout: float = 0.6) -> bool:
    """Return True when /health responds with HTTP 200."""
    url = f"http://{host}:{port}/health"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def is_port_in_use(host: str, port: int, *, timeout: float = 0.3) -> bool:
    """Check whether something is currently accepting TCP connections on host:port."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _read_process_cmdline(pid: int) -> str:
    """Read the command line for a PID without raising if the process vanished."""
    proc_cmdline = Path(f"/proc/{pid}/cmdline")
    if proc_cmdline.exists():
        try:
            raw = proc_cmdline.read_bytes()
            return raw.replace(b"\x00", b" ").decode("utf-8", errors="ignore").strip()
        except OSError:
            return ""
    try:
        result = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            check=False,
            capture_output=True,
            text=True,
            timeout=1.5,
        )
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _is_pro_cmdline(cmdline: str) -> bool:
    """Match only studio-3d-pro processes so Free (studio.cli) is never killed."""
    if not cmdline:
        return False
    lowered = cmdline.lower()
    return any(marker in lowered for marker in _PRO_CMDLINE_MARKERS)


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _find_pids_listening_on_port(port: int) -> list[int]:
    """Best-effort lookup of PIDs listening on the given TCP port."""
    pids: set[int] = set()
    if shutil.which("lsof"):
        try:
            result = subprocess.run(
                ["lsof", f"-tiTCP:{port}", "-sTCP:LISTEN"],
                check=False,
                capture_output=True,
                text=True,
                timeout=2.0,
            )
            for line in result.stdout.splitlines():
                token = line.strip()
                if token.isdigit():
                    pids.add(int(token))
        except (OSError, subprocess.SubprocessError):
            pass
    elif shutil.which("ss"):
        try:
            result = subprocess.run(
                ["ss", "-tlnpH", f"sport = :{port}"],
                check=False,
                capture_output=True,
                text=True,
                timeout=2.0,
            )
            for match in _PID_RE.finditer(result.stdout):
                pids.add(int(match.group(1)))
        except (OSError, subprocess.SubprocessError):
            pass
    return sorted(pids)


def _read_pid_file(pid_file: Path) -> Optional[int]:
    if not pid_file.is_file():
        return None
    try:
        token = pid_file.read_text(encoding="utf-8").strip()
        return int(token) if token.isdigit() else None
    except OSError:
        return None


def _remove_pid_file_if_owned(pid_file: Path, expected_pid: int) -> None:
    if _read_pid_file(pid_file) == expected_pid:
        try:
            pid_file.unlink(missing_ok=True)
        except OSError:
            pass


def _write_pid_file(pid_file: Path, pid: int) -> None:
    pid_file.parent.mkdir(parents=True, exist_ok=True)
    pid_file.write_text(f"{pid}\n", encoding="utf-8")


def stop_existing_instance(
    host: str,
    port: int,
    *,
    pid_file: Path,
    timeout_s: float = 5.0,
    kill_wait_s: float = 2.0,
    current_pid: Optional[int] = None,
    cmdline_reader: Callable[[int], str] = _read_process_cmdline,
    port_pids_finder: Callable[[int], list[int]] = _find_pids_listening_on_port,
    port_checker: Callable[[str, int], bool] = is_port_in_use,
    alive_checker: Callable[[int], bool] = _is_pid_alive,
    signaler: Callable[[int, int], None] = os.kill,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> list[int]:
    """Stop any previous studio-3d-pro instance before launching fresh.

    Only processes whose command line identifies studio-3d-pro are signaled.
    Raises RuntimeError if the port remains held by an unrelated process.
    """
    self_pid = os.getpid() if current_pid is None else current_pid
    candidates: list[int] = []
    seen: set[int] = set()

    recorded = _read_pid_file(pid_file)
    if recorded is not None and recorded != self_pid and recorded not in seen:
        candidates.append(recorded)
        seen.add(recorded)

    for pid in port_pids_finder(port):
        if pid != self_pid and pid not in seen:
            candidates.append(pid)
            seen.add(pid)

    targets: list[int] = []
    for pid in candidates:
        if not alive_checker(pid):
            continue
        if _is_pro_cmdline(cmdline_reader(pid)):
            targets.append(pid)

    stopped: list[int] = []
    for pid in targets:
        try:
            signaler(pid, signal.SIGTERM)
            stopped.append(pid)
        except ProcessLookupError:
            pass

    if targets:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if not any(alive_checker(pid) for pid in targets) and not port_checker(host, port):
                break
            sleep_fn(0.1)

        remaining = [pid for pid in targets if alive_checker(pid)]
        for pid in remaining:
            try:
                signaler(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if remaining:
            kill_deadline = time.monotonic() + kill_wait_s
            while time.monotonic() < kill_deadline:
                if not any(alive_checker(pid) for pid in remaining) and not port_checker(host, port):
                    break
                sleep_fn(0.1)

    if recorded is not None and not alive_checker(recorded):
        try:
            pid_file.unlink(missing_ok=True)
        except OSError:
            pass

    if port_checker(host, port):
        raise RuntimeError(
            f"Port {port} on {host} is already in use by another process. "
            "Stop that process or launch Studio 3D Pro with --port <other-port>."
        )

    return stopped


def _open_browser_when_ready(
    host: str,
    port: int,
    *,
    cache_bust: str,
    max_wait_s: float = 30.0,
) -> None:
    url = f"http://{host}:{port}/?v={cache_bust}"
    deadline = time.monotonic() + max_wait_s
    while time.monotonic() < deadline:
        if is_server_running(host, port, timeout=0.5):
            webbrowser.open(url)
            return
        time.sleep(0.25)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="studio-3d-pro",
        description="Launch Studio 3D Pro cleanly with fresh code and zero browser cache (default port 8750).",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("PRO_HOST", DEFAULT_HOST),
        help=f"Bind address (default: {DEFAULT_HOST}).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=_resolve_default_port(),
        help=f"HTTP port (default: {DEFAULT_PORT}, or PRO_PORT env var).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Start the server without opening the default web browser.",
    )
    parser.add_argument(
        "--no-restart",
        action="store_true",
        help="Reuse an already running Studio 3D Pro instance instead of restarting cleanly.",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Enable uvicorn auto-reload when Python source files change.",
    )
    parser.add_argument(
        "--install-shortcut",
        action="store_true",
        help="Install a 1-click desktop / application menu shortcut for this OS and exit.",
    )
    parser.add_argument(
        "--uninstall-shortcut",
        action="store_true",
        help="Remove the installed desktop / application menu shortcut and exit.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not (1 <= args.port <= 65535):
        parser.error("--port must be between 1 and 65535.")

    if args.install_shortcut:
        from pro_studio.launcher import install_desktop_shortcut

        created = install_desktop_shortcut(port=args.port)
        for path in created:
            print(f"Installed launcher: {path}")
        return 0

    if args.uninstall_shortcut:
        from pro_studio.launcher import uninstall_desktop_shortcut

        removed = uninstall_desktop_shortcut()
        if removed:
            for path in removed:
                print(f"Removed launcher: {path}")
        else:
            print("No installed desktop launcher found.")
        return 0

    project_root = get_project_root()
    os.chdir(project_root)

    # Always run with fresh source code (no stale .pyc bytecode) and a unique cache-bust token.
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ.setdefault("MALLOC_ARENA_MAX", "2")
    os.environ.setdefault("MALLOC_TRIM_THRESHOLD_", "65536")
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    cache_bust = str(int(time.time() * 1000))
    os.environ["PRO_CACHE_BUST"] = cache_bust
    os.environ["PRO_HOST"] = args.host
    os.environ["PRO_PORT"] = str(args.port)

    pid_file = get_pid_file(project_root)
    url = f"http://{args.host}:{args.port}/?v={cache_bust}"

    if args.no_restart and is_server_running(args.host, args.port):
        print(f"Studio 3D Pro is already running at http://{args.host}:{args.port}")
        if not args.no_browser:
            webbrowser.open(url)
        return 0

    try:
        stopped = stop_existing_instance(args.host, args.port, pid_file=pid_file)
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if stopped:
        print(f"Restarted cleanly: stopped previous instance(s) {stopped}")

    current_pid = os.getpid()
    _write_pid_file(pid_file, current_pid)
    atexit.register(_remove_pid_file_if_owned, pid_file, current_pid)

    print("Starting Studio 3D Pro (clean restart, no cache)...")
    print(f"Web UI : {url}")
    print(f"Outputs: {os.environ.get('PRO_OUTPUT_DIR', str(project_root / 'outputs' / 'pro'))}")
    print(f"Log    : {os.environ.get('PRO_LOG_FILE', str(project_root / 'outputs' / 'pro_studio.log'))}")

    if not args.no_browser:
        opener = threading.Thread(
            target=_open_browser_when_ready,
            args=(args.host, args.port),
            kwargs={"cache_bust": cache_bust},
            daemon=True,
        )
        opener.start()

    import uvicorn

    try:
        uvicorn.run(
            "app_pro:app",
            host=args.host,
            port=args.port,
            log_level="info",
            reload=args.reload,
        )
    finally:
        _remove_pid_file_if_owned(pid_file, current_pid)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
