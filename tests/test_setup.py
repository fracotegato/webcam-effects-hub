import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import hub


def make_zip(path: Path, top: str, files: dict[str, str]) -> None:
    with zipfile.ZipFile(path, "w") as z:
        for name, text in files.items():
            z.writestr(f"{top}/{name}" if top else name, text)


class SourcesTests(unittest.TestCase):
    def test_gitmodules_urls_cover_every_app(self):
        urls = hub.submodule_urls()
        for app in hub.CONFIG["apps"].values():
            self.assertIn(f"apps/{app['dir']}", urls)
            self.assertTrue(urls[f"apps/{app['dir']}"].startswith("https://github.com/"))

    def test_extract_zip_strips_the_top_folder_and_replaces_the_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive, dest = Path(tmp) / "a.zip", Path(tmp) / "apps" / "demo"
            make_zip(archive, "demo-main", {"main.py": "print(1)", "sub/x.txt": "x"})
            dest.mkdir(parents=True)
            (dest / "stale.txt").write_text("old")
            hub.extract_zip(archive, dest)
            self.assertEqual((dest / "main.py").read_text(), "print(1)")
            self.assertTrue((dest / "sub" / "x.txt").exists())
            self.assertFalse((dest / "stale.txt").exists())

    def test_apps_missing_follows_the_entry_file(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict("os.environ", {"HUB_APPS_DIR": tmp}):
            self.assertEqual(hub.apps_missing(), list(hub.CONFIG["apps"]))
            app = hub.CONFIG["apps"]["vanish"]
            (Path(tmp) / app["dir"]).mkdir()
            (Path(tmp) / app["dir"] / app["entry"]).write_text("")
            self.assertNotIn("vanish", hub.apps_missing())

    def test_fetch_downloads_when_there_is_no_git(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict("os.environ", {"HUB_APPS_DIR": tmp}):
            def fake_download(app_id, url):
                app = hub.CONFIG["apps"][app_id]
                (Path(tmp) / app["dir"]).mkdir(parents=True, exist_ok=True)
                (Path(tmp) / app["dir"] / app["entry"]).write_text("")
            with mock.patch.object(hub.shutil, "which", return_value=None), \
                    mock.patch.object(hub, "download_app", side_effect=fake_download) as download:
                hub.fetch([])
            self.assertEqual(download.call_count, len(hub.CONFIG["apps"]))
            self.assertEqual(hub.apps_missing(), [])


class PythonTests(unittest.TestCase):
    def test_current_python_is_used_when_supported(self):
        with mock.patch.object(hub.sys, "version_info", (3, 14, 1)):
            self.assertEqual(hub.find_python(), [hub.sys.executable])

    def test_unsupported_python_uses_the_launcher_or_explains(self):
        with mock.patch.object(hub.sys, "version_info", (3, 9, 0)):
            with mock.patch.object(hub.subprocess, "run", return_value=mock.Mock(returncode=0)):
                self.assertEqual(hub.find_python(), ["py", "-3.14"])
            with mock.patch.object(hub.subprocess, "run", side_effect=FileNotFoundError):
                with self.assertRaises(SystemExit) as raised:
                    hub.find_python()
                self.assertIn("setup.bat", str(raised.exception))

    def test_doctor_counts_failures(self):
        with mock.patch.object(hub, "obs_virtualcam_installed", return_value=False), \
                mock.patch.object(hub, "apps_missing", return_value=list(hub.CONFIG["apps"])), \
                mock.patch("builtins.print"):
            self.assertGreaterEqual(hub.doctor(), 1 + len(hub.CONFIG["apps"]))


if __name__ == "__main__":
    unittest.main()
