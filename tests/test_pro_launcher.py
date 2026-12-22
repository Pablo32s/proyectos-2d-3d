"""Unit tests for studio-3d-pro CLI restart logic, desktop installer, and anti-cache headers."""

from __future__ import annotations

import os
import signal
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from pro_studio import cli, launcher
from pro_studio.api.app_factory import (
    _inject_asset_version,
    _should_disable_cache,
    create_pro_app,
)


class ProCliRestartTests(unittest.TestCase):
    def test_is_pro_cmdline_matches_only_pro_processes(self) -> None:
        self.assertTrue(launcher_cmd_check("/venv/bin/python -B -u -m pro_studio.cli --port 8750"))
        self.assertTrue(launcher_cmd_check("python -m uvicorn app_pro:app --port 8750"))
        self.assertTrue(launcher_cmd_check("python app_pro.py"))
        self.assertFalse(launcher_cmd_check("/venv/bin/python -u -m studio.cli --port 8742"))
        self.assertFalse(launcher_cmd_check("python -m http.server 8750"))
        self.assertFalse(launcher_cmd_check(""))

    def test_parser_defaults_port_8750_and_clean_restart(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PRO_PORT", None)
            args = cli.build_parser().parse_args([])
        self.assertEqual(args.port, 8750)
        self.assertFalse(args.no_restart)
        self.assertFalse(args.reload)
        self.assertFalse(args.no_browser)

    def test_stop_existing_instance_stops_pid_file_and_port_pro_process(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pid_file = Path(tmp) / "pro_studio.pid"
            pid_file.write_text("4242\n", encoding="utf-8")

            signals_sent: list[tuple[int, int]] = []
            alive = {4242: True, 5151: True}

            def fake_kill(pid: int, sig: int) -> None:
                signals_sent.append((pid, sig))
                alive[pid] = False

            def fake_cmdline(pid: int) -> str:
                if pid == 4242:
                    return "/venv/bin/python -B -u -m pro_studio.cli --port 8750"
                if pid == 5151:
                    return "/venv/bin/python app_pro.py"
                return ""

            stopped = cli.stop_existing_instance(
                "127.0.0.1",
                8750,
                pid_file=pid_file,
                current_pid=9999,
                cmdline_reader=fake_cmdline,
                port_pids_finder=lambda _p: [5151],
                port_checker=lambda _h, _p: any(alive.values()),
                alive_checker=lambda pid: alive.get(pid, False),
                signaler=fake_kill,
                sleep_fn=lambda _s: None,
            )

            self.assertEqual(stopped, [4242, 5151])
            self.assertEqual(
                signals_sent,
                [(4242, signal.SIGTERM), (5151, signal.SIGTERM)],
            )
            self.assertFalse(pid_file.exists())

    def test_stop_existing_instance_escalates_to_sigkill(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pid_file = Path(tmp) / "pro_studio.pid"
            pid_file.write_text("4242\n", encoding="utf-8")

            signals_sent: list[tuple[int, int]] = []
            alive = {4242: True}

            def fake_kill(pid: int, sig: int) -> None:
                signals_sent.append((pid, sig))
                if sig == signal.SIGKILL:
                    alive[pid] = False

            stopped = cli.stop_existing_instance(
                "127.0.0.1",
                8750,
                pid_file=pid_file,
                timeout_s=0.0,
                kill_wait_s=0.2,
                current_pid=9999,
                cmdline_reader=lambda _p: "python -m pro_studio.cli --port 8750",
                port_pids_finder=lambda _p: [],
                port_checker=lambda _h, _p: alive[4242],
                alive_checker=lambda pid: alive.get(pid, False),
                signaler=fake_kill,
                sleep_fn=lambda _s: None,
            )

            self.assertEqual(stopped, [4242])
            self.assertEqual(
                signals_sent,
                [(4242, signal.SIGTERM), (4242, signal.SIGKILL)],
            )

    def test_stop_existing_instance_refuses_to_kill_unrelated_process(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pid_file = Path(tmp) / "pro_studio.pid"
            pid_file.write_text("7777\n", encoding="utf-8")
            signals_sent: list[tuple[int, int]] = []

            with self.assertRaises(RuntimeError) as ctx:
                cli.stop_existing_instance(
                    "127.0.0.1",
                    8750,
                    pid_file=pid_file,
                    current_pid=9999,
                    cmdline_reader=lambda _p: "/venv/bin/python -u -m studio.cli --port 8742",
                    port_pids_finder=lambda _p: [8888],
                    port_checker=lambda _h, _p: True,
                    alive_checker=lambda _p: True,
                    signaler=lambda pid, sig: signals_sent.append((pid, sig)),
                    sleep_fn=lambda _s: None,
                )

            self.assertIn("8750", str(ctx.exception))
            self.assertEqual(signals_sent, [])


def launcher_cmd_check(cmdline: str) -> bool:
    return cli._is_pro_cmdline(cmdline)


class ProLauncherInstallerTests(unittest.TestCase):
    def _make_fake_project(self, root: Path) -> None:
        ui_dir = root / "pro_studio" / "ui"
        ui_dir.mkdir(parents=True, exist_ok=True)
        (ui_dir / "app-icon.svg").write_text("<svg></svg>", encoding="utf-8")

    def test_linux_install_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            project_root = base / "repo"
            home_dir = base / "home"
            fake_python = base / "venv" / "bin" / "python"
            fake_python.parent.mkdir(parents=True, exist_ok=True)
            fake_python.write_text("#!/bin/sh\n", encoding="utf-8")
            self._make_fake_project(project_root)

            created = launcher.install_desktop_shortcut(
                port=8750,
                python_exe=fake_python,
                project_root=project_root,
                home_dir=home_dir,
                platform_name="linux",
            )

            desktop_path = home_dir / ".local" / "share" / "applications" / "studio-3d-pro.desktop"
            icon_path = (
                home_dir
                / ".local"
                / "share"
                / "icons"
                / "hicolor"
                / "scalable"
                / "apps"
                / "studio-3d-pro.svg"
            )
            wrapper_path = home_dir / ".local" / "bin" / "studio-3d-pro"

            self.assertEqual(set(created), {desktop_path, icon_path, wrapper_path})
            desktop_text = desktop_path.read_text(encoding="utf-8")
            self.assertIn("Name=Studio 3D Pro", desktop_text)
            self.assertIn("PYTHONDONTWRITEBYTECODE=1", desktop_text)
            self.assertIn("-B -u -m pro_studio.cli --port 8750", desktop_text)
            self.assertIn("systemd-run --user --scope", desktop_text)
            self.assertTrue(desktop_path.stat().st_mode & stat.S_IXUSR)

            wrapper_text = wrapper_path.read_text(encoding="utf-8")
            self.assertIn("PYTHONDONTWRITEBYTECODE=1", wrapper_text)
            self.assertIn('PRO_PORT="${PRO_PORT:-8750}"', wrapper_text)
            self.assertIn("-B -u -m pro_studio.cli", wrapper_text)
            self.assertTrue(wrapper_path.stat().st_mode & stat.S_IXUSR)

            removed = launcher.uninstall_desktop_shortcut(
                project_root=project_root,
                home_dir=home_dir,
                platform_name="linux",
            )
            self.assertEqual(set(removed), {desktop_path, icon_path, wrapper_path})
            self.assertFalse(desktop_path.exists())
            self.assertFalse(wrapper_path.exists())

    def test_macos_and_windows_install_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            project_root = base / "repo"
            home_dir = base / "home"
            fake_python = Path("/opt/venv/bin/python")
            self._make_fake_project(project_root)

            mac_created = launcher.install_desktop_shortcut(
                port=8751,
                python_exe=fake_python,
                project_root=project_root,
                home_dir=home_dir,
                platform_name="darwin",
            )
            self.assertEqual(len(mac_created), 1)
            mac_text = mac_created[0].read_text(encoding="utf-8")
            self.assertIn("PYTHONDONTWRITEBYTECODE=1", mac_text)
            self.assertIn("--port 8751", mac_text)
            self.assertEqual(
                launcher.uninstall_desktop_shortcut(
                    project_root=project_root,
                    home_dir=home_dir,
                    platform_name="darwin",
                ),
                mac_created,
            )

            win_created = launcher.install_desktop_shortcut(
                port=8752,
                python_exe=Path(r"C:\venv\Scripts\python.exe"),
                project_root=project_root,
                home_dir=home_dir,
                platform_name="win32",
            )
            self.assertEqual(len(win_created), 2)
            bat_text = (project_root / "Studio 3D Pro.bat").read_text(encoding="utf-8")
            self.assertIn("set PYTHONDONTWRITEBYTECODE=1", bat_text)
            self.assertIn("--port 8752", bat_text)
            self.assertEqual(
                set(
                    launcher.uninstall_desktop_shortcut(
                        project_root=project_root,
                        home_dir=home_dir,
                        platform_name="win32",
                    )
                ),
                set(win_created),
            )

    def test_resolve_python_prefers_env_and_local_venv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            project_root = base / "repo"
            home_dir = base / "home"
            env_py = base / "custom-venv" / "bin" / "python"
            env_py.parent.mkdir(parents=True, exist_ok=True)
            env_py.write_text("", encoding="utf-8")

            with mock.patch.dict(os.environ, {"PRO_VENV": str(base / "custom-venv")}, clear=False):
                resolved = launcher.resolve_python_executable(project_root, home_dir=home_dir)
            self.assertEqual(resolved, env_py.resolve())


class ProAntiCacheHeadersTests(unittest.TestCase):
    def test_inject_asset_version_preserves_fragments_and_skips_query(self) -> None:
        html = (
            '<use href="/pro-static/sprite.svg#icon-cube"></use>'
            '<script src="/pro-static/pixel_art.js" defer></script>'
            '<script src="/pro-static/other.js?v=keep" defer></script>'
        )
        out = _inject_asset_version(html, "12345")
        self.assertIn('/pro-static/sprite.svg?v=12345#icon-cube', out)
        self.assertIn('/pro-static/pixel_art.js?v=12345', out)
        self.assertIn('/pro-static/other.js?v=keep', out)

    def test_should_disable_cache_scopes_to_ui_and_pro_api(self) -> None:
        self.assertTrue(_should_disable_cache("/"))
        self.assertTrue(_should_disable_cache("/free"))
        self.assertTrue(_should_disable_cache("/pro-static/pixel_art.js"))
        self.assertTrue(_should_disable_cache("/api/pro/status"))
        self.assertFalse(_should_disable_cache("/pro-outputs/item/file.png"))

    def test_mounted_pro_app_serves_no_cache_headers_and_versioned_assets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app = create_pro_app(
                pro_output_dir=base / "pro",
                free_output_dir=base / "free",
                log_path=base / "pro.log",
            )
            client = TestClient(app)

            with mock.patch.dict(os.environ, {"PRO_CACHE_BUST": "999999"}, clear=False):
                root = client.get("/")
            self.assertEqual(root.status_code, 200)
            self.assertIn("no-store", root.headers.get("cache-control", ""))
            self.assertEqual(root.headers.get("pragma"), "no-cache")
            self.assertEqual(root.headers.get("expires"), "0")
            self.assertIn("/pro-static/pixel_art.js?v=999999", root.text)
            self.assertIn("/pro-static/sprite.svg?v=999999", root.text)

            js_resp = client.get("/pro-static/pixel_art.js")
            self.assertEqual(js_resp.status_code, 200)
            self.assertIn("no-store", js_resp.headers.get("cache-control", ""))


if __name__ == "__main__":
    unittest.main()
