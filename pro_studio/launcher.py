"""Cross-platform 1-click desktop & CLI shortcut installer for Studio 3D Pro."""

from __future__ import annotations

import argparse
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Optional, Sequence

from pro_studio.cli import DEFAULT_PORT, get_project_root

APP_ID = "studio-3d-pro"
APP_NAME = "Studio 3D Pro"
APP_COMMENT = "Game-Ready 3D & 2D Pixel Art Studio (Clean Restart, No Cache)"


def resolve_python_executable(
    project_root: Optional[Path] = None,
    *,
    home_dir: Optional[Path] = None,
) -> Path:
    """Resolve the virtualenv Python used by Pro without dereferencing venv symlinks."""
    root = Path(project_root or get_project_root()).resolve()
    home = Path(home_dir or Path.home()).resolve()

    candidates: list[Path] = []
    for env_var in ("PRO_VENV", "HUNYUAN_VENV"):
        raw = os.environ.get(env_var, "").strip()
        if raw:
            candidates.append(Path(raw) / "bin" / "python")
            candidates.append(Path(raw) / "Scripts" / "python.exe")

    candidates.extend(
        [
            root / ".venv" / "bin" / "python",
            home / "Hunyuan3D-2" / "venv" / "bin" / "python",
            root / ".venv" / "Scripts" / "python.exe",
            home / "Hunyuan3D-2" / "venv" / "Scripts" / "python.exe",
        ]
    )
    for candidate in candidates:
        if candidate.is_file():
            return Path(os.path.abspath(str(candidate)))
    return Path(os.path.abspath(sys.executable))


def render_linux_desktop_entry(
    *,
    python_exe: Path,
    project_root: Path,
    port: int = DEFAULT_PORT,
    icon_name: str = APP_ID,
) -> str:
    """Render an XDG .desktop entry that restarts Pro cleanly inside an OOM-isolated scope."""
    py = str(python_exe)
    exec_cmd = (
        "sh -c 'export PYTHONDONTWRITEBYTECODE=1; "
        "if command -v systemd-run >/dev/null 2>&1 "
        "&& systemd-run --user --scope -q true 2>/dev/null; then "
        f'exec systemd-run --user --scope -q "{py}" -B -u -m pro_studio.cli --port {port}; '
        f'else exec "{py}" -B -u -m pro_studio.cli --port {port}; fi\''
    )
    return "\n".join(
        [
            "[Desktop Entry]",
            "Version=1.0",
            "Type=Application",
            f"Name={APP_NAME}",
            f"Comment={APP_COMMENT} (Port {port})",
            f"Exec={exec_cmd}",
            f"Path={project_root}",
            f"Icon={icon_name}",
            "Terminal=false",
            "Categories=Graphics;3DGraphics;",
            "StartupNotify=true",
            "",
        ]
    )


def render_linux_cli_wrapper(*, python_exe: Path, project_root: Path, port: int = DEFAULT_PORT) -> str:
    """Render a global ~/.local/bin/studio-3d-pro wrapper callable without activating the venv."""
    return "\n".join(
        [
            "#!/usr/bin/env bash",
            "set -euo pipefail",
            f'cd "{project_root}"',
            "export PYTHONDONTWRITEBYTECODE=1",
            f'export PRO_PORT="${{PRO_PORT:-{port}}}"',
            f'exec "{python_exe}" -B -u -m pro_studio.cli "$@"',
            "",
        ]
    )


def render_macos_command(*, python_exe: Path, project_root: Path, port: int = DEFAULT_PORT) -> str:
    """Render a double-clickable macOS .command launcher."""
    return "\n".join(
        [
            "#!/usr/bin/env bash",
            "set -euo pipefail",
            f'cd "{project_root}"',
            "export PYTHONDONTWRITEBYTECODE=1",
            f'exec "{python_exe}" -B -u -m pro_studio.cli --port {port}',
            "",
        ]
    )


def render_windows_bat(*, python_exe: Path, project_root: Path, port: int = DEFAULT_PORT) -> str:
    """Render a Windows .bat launcher."""
    return "\r\n".join(
        [
            "@echo off",
            f'cd /d "{project_root}"',
            "set PYTHONDONTWRITEBYTECODE=1",
            f'"{python_exe}" -B -u -m pro_studio.cli --port {port} %*',
            "",
        ]
    )


def render_windows_vbs(*, bat_path: Path) -> str:
    """Render a windowless VBScript wrapper so Windows double-click opens no black console."""
    escaped = str(bat_path).replace('"', '""')
    return "\r\n".join(
        [
            'Set WshShell = CreateObject("WScript.Shell")',
            f'WshShell.Run """{escaped}""", 0, False',
            "",
        ]
    )


def _make_executable(path: Path) -> None:
    mode = path.stat().st_mode
    path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def install_desktop_shortcut(
    *,
    port: int = DEFAULT_PORT,
    python_exe: Optional[Path] = None,
    project_root: Optional[Path] = None,
    home_dir: Optional[Path] = None,
    platform_name: Optional[str] = None,
) -> list[Path]:
    """Install OS-native 1-click launcher and return created file paths."""
    root = Path(project_root or get_project_root()).resolve()
    home = Path(home_dir or Path.home()).resolve()
    py = (
        Path(os.path.abspath(str(python_exe)))
        if python_exe is not None
        else resolve_python_executable(root, home_dir=home)
    )
    plat = (platform_name or sys.platform).lower()
    created: list[Path] = []

    if plat.startswith("linux"):
        apps_dir = home / ".local" / "share" / "applications"
        icons_dir = home / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps"
        bin_dir = home / ".local" / "bin"
        apps_dir.mkdir(parents=True, exist_ok=True)
        icons_dir.mkdir(parents=True, exist_ok=True)
        bin_dir.mkdir(parents=True, exist_ok=True)

        icon_src = root / "pro_studio" / "ui" / "app-icon.svg"
        icon_dst = icons_dir / f"{APP_ID}.svg"
        if icon_src.is_file():
            shutil.copy2(icon_src, icon_dst)
            created.append(icon_dst)

        desktop_path = apps_dir / f"{APP_ID}.desktop"
        desktop_path.write_text(
            render_linux_desktop_entry(
                python_exe=py,
                project_root=root,
                port=port,
                icon_name=str(icon_dst) if icon_dst.is_file() else APP_ID,
            ),
            encoding="utf-8",
        )
        _make_executable(desktop_path)
        created.append(desktop_path)

        wrapper_path = bin_dir / APP_ID
        wrapper_path.write_text(
            render_linux_cli_wrapper(python_exe=py, project_root=root, port=port),
            encoding="utf-8",
        )
        _make_executable(wrapper_path)
        created.append(wrapper_path)

        if home_dir is None:
            for cmd in (
                ["update-desktop-database", str(apps_dir)],
                ["gtk-update-icon-cache", "-q", str(home / ".local" / "share" / "icons" / "hicolor")],
            ):
                if shutil.which(cmd[0]):
                    subprocess.run(cmd, check=False, capture_output=True)
        return created

    if plat == "darwin":
        apps_dir = home / "Applications"
        apps_dir.mkdir(parents=True, exist_ok=True)
        cmd_path = apps_dir / f"{APP_NAME}.command"
        cmd_path.write_text(
            render_macos_command(python_exe=py, project_root=root, port=port),
            encoding="utf-8",
        )
        _make_executable(cmd_path)
        created.append(cmd_path)
        return created

    if plat.startswith("win") or plat == "cygwin":
        desktop_dir = home / "Desktop"
        desktop_dir.mkdir(parents=True, exist_ok=True)
        bat_path = root / f"{APP_NAME}.bat"
        bat_path.write_text(
            render_windows_bat(python_exe=py, project_root=root, port=port),
            encoding="utf-8",
        )
        created.append(bat_path)

        vbs_path = desktop_dir / f"{APP_NAME}.vbs"
        vbs_path.write_text(render_windows_vbs(bat_path=bat_path), encoding="utf-8")
        created.append(vbs_path)
        return created

    raise RuntimeError(f"Unsupported platform for desktop shortcut installation: {plat}")


def uninstall_desktop_shortcut(
    *,
    project_root: Optional[Path] = None,
    home_dir: Optional[Path] = None,
    platform_name: Optional[str] = None,
) -> list[Path]:
    """Remove previously installed OS-native launchers and return removed paths."""
    root = Path(project_root or get_project_root()).resolve()
    home = Path(home_dir or Path.home()).resolve()
    plat = (platform_name or sys.platform).lower()

    candidates: list[Path] = []
    if plat.startswith("linux"):
        candidates = [
            home / ".local" / "share" / "applications" / f"{APP_ID}.desktop",
            home / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg",
            home / ".local" / "bin" / APP_ID,
        ]
    elif plat == "darwin":
        candidates = [home / "Applications" / f"{APP_NAME}.command"]
    elif plat.startswith("win") or plat == "cygwin":
        candidates = [
            home / "Desktop" / f"{APP_NAME}.vbs",
            root / f"{APP_NAME}.bat",
        ]

    removed: list[Path] = []
    for path in candidates:
        if path.exists() or path.is_symlink():
            path.unlink()
            removed.append(path)
    return removed


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="studio-3d-pro-install",
        description="Install or remove the 1-click desktop launcher for Studio 3D Pro.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"HTTP port embedded in the desktop launcher (default: {DEFAULT_PORT}).",
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="Remove the installed desktop launcher.",
    )
    args = parser.parse_args(argv)

    if args.uninstall:
        removed = uninstall_desktop_shortcut()
        if removed:
            for path in removed:
                print(f"Removed: {path}")
        else:
            print("No installed desktop launcher found.")
        return 0

    created = install_desktop_shortcut(port=args.port)
    for path in created:
        print(f"Installed: {path}")
    print(f"Ready! Launch '{APP_NAME}' from your application menu or run '{APP_ID}'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
