import json
import subprocess
from concurrent.futures import Future
import tempfile
import shutil
import threading
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from kicad_manager import catalog_store, catalog_sync, github
from kicad_manager.github_ui import GitHubTab


class GitHubTabTests(unittest.TestCase):
    def test_checkout_success_survives_settings_write_error_and_can_retry(self):
        try:
            window = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        window.withdraw()
        self.addCleanup(window.destroy)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = root / "missing" / "github.json"
            tab = GitHubTab(tk.Frame(window), settings, Mock())
            tab.worker = Mock()
            tab.job = Future()
            url = "https://github.com/example/catalog.git"
            tab.job.set_result(("Depo klonlandı.", url, root))
            with patch("kicad_manager.github_ui.local_checkout", return_value=(url, str(root))):
                tab.poll()
                self.assertIn("Depo klonlandı.", tab.status.get())
                self.assertIn("Ayarlar kaydedilemedi", tab.status.get())
                settings.parent.mkdir()
                self.assertTrue(tab.save())
                self.assertEqual(json.loads(settings.read_text())["checkout"], str(root))

    def test_repository_probe_reports_missing_and_present_packages(self):
        files = ["parts.sqlite", catalog_sync.MANIFEST, catalog_sync.LAYOUT_MARKER, ".gitattributes"]
        tree = b"".join(f"100644 blob abc\t{catalog_sync.BUNDLE}/{name}\n".encode() for name in files)
        with patch.object(github.shutil, "which", return_value="git"), patch.object(github.subprocess, "run") as run:
            for output, expected in [(tree, "dosyaları mevcut"), (b"", "Bulunamadı")]:
                run.side_effect = [Mock(returncode=0, stdout=b"HEAD"), Mock(), Mock(stdout=output)]
                message = github.probe_github_repository("https://github.com/example/catalog.git")
                self.assertIn("okunabiliyor", message)
                self.assertIn(expected, message)

    @unittest.skipUnless(shutil.which("git"), "Git gerekli")
    def test_checkout_display_and_saved_path_follow_actual_origin(self):
        try:
            window = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        window.withdraw()
        self.addCleanup(window.destroy)
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            settings = directory / "github.json"
            # A minimal working tree with no objects or read-only Git files.
            metadata = directory / ".git"
            (metadata / "objects").mkdir(parents=True)
            (metadata / "refs").mkdir()
            (metadata / "HEAD").write_text("ref: refs/heads/main\n")
            origin = "git@github.com:Example/First.git"
            subprocess.run(["git", "-C", tmp, "config", "--local", "remote.origin.url", origin], check=True)
            settings.write_text(json.dumps({"repository": "example/first", "checkout": tmp}))
            tab = GitHubTab(tk.Frame(window), settings, Mock())
            self.assertEqual(Path(tab.checkout_path.get()), directory)
            tab.repository.set("example/second")
            self.assertEqual(tab.checkout_path.get(), "")
            tab.repository.set("example/first")
            self.assertEqual(Path(tab.checkout_path.get()), directory)
            subprocess.run(["git", "-C", tmp, "config", "--local", "remote.origin.url",
                            "https://github.com/example/second.git"], check=True)
            tab.save()
            self.assertEqual(json.loads(settings.read_text())["checkout"], "")
            self.assertEqual(tab.checkout_path.get(), "")

    def test_account_status_distinguishes_login_and_network_failure(self):
        with patch.object(github.shutil, "which", return_value="gh"), patch.object(github.subprocess, "run") as run:
            run.return_value = Mock(returncode=0, stdout='{"login":"example","name":"Example User"}')
            message, profile = github.github_account()
            self.assertIn("@example (Example User)", message)
            self.assertEqual(profile, "https://github.com/example")
            for detail, expected in [("run gh auth login", "oturumu yok"), ("network error", "doğrulanamadı")]:
                run.return_value = Mock(returncode=1, stderr=detail)
                message, profile = github.github_account()
                self.assertIn(expected, message)
                self.assertFalse(profile)

    def test_download_previews_changes_once_and_respects_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "local"
            catalog_store.create_layout(folder)
            database, _ = catalog_store.prepare_catalog(folder)
            repo = root / "repo"
            repo.mkdir()
            remote = repo / catalog_sync.BUNDLE
            model = folder / "models" / "case.step"
            model.write_bytes(b"sample")
            catalog_sync.write_bundle(database, remote, root / "backup")
            model.unlink()
            url = "https://github.com/example/catalog.git"
            state = folder / "github-publish.local.json"
            github.write_github_state(state, {}, url, "previous", github.fingerprint(database))
            original = state.read_bytes()
            self.assertTrue(json.loads(original)[url]["synced_at"])
            def clone(args, **options):
                shutil.copytree(repo, args[-1])
            with patch.object(github.subprocess, "run", side_effect=clone), patch.object(github.shutil, "which", return_value="git"), patch.object(catalog_sync, "HOME", root):
                confirm = Mock(return_value=False)
                self.assertIn("iptal", github.download_github_catalog(url, database, confirm))
                self.assertEqual(confirm.call_args.args[:2], (url, database))
                self.assertIn("Eklenecek · models/case.step", confirm.call_args.args[2])
                self.assertFalse(model.exists())
                self.assertEqual(state.read_bytes(), original)
                local_only = model.with_name("local.step")
                local_only.write_bytes(b"local")
                self.assertIn("hem yerel katalog hem GitHub", github.download_github_catalog(url, database, confirm))
                self.assertEqual(confirm.call_count, 1)
                destination = root / "copies"
                destination.mkdir()
                comparison = github.compare_catalogs(url, database, destination)
                self.assertIn("hem yerel katalog hem GitHub", comparison.summary)
                self.assertIn("Yalnız yerel · Dosya · models/local.step", comparison.lines)
                self.assertIn("Yalnız GitHub · Dosya · models/case.step", comparison.lines)
                self.assertEqual(next(destination.iterdir()).joinpath("models/case.step").read_bytes(), b"sample")
                self.assertFalse(model.exists())
                self.assertEqual(state.read_bytes(), original)
                self.assertEqual(local_only.read_bytes(), b"local")
                local_only.unlink()
                confirm.return_value = True
                self.assertIn("güncellendi", github.download_github_catalog(url, database, confirm))
                self.assertEqual(model.read_bytes(), b"sample")
                github.download_github_catalog(url, database, confirm)
                self.assertEqual(confirm.call_count, 2)

    def test_connection_button_recovers_after_success_and_failure(self):
        try:
            window = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        window.withdraw()
        self.addCleanup(window.destroy)
        with tempfile.TemporaryDirectory() as folder:
            completed = Mock()
            tab = GitHubTab(tk.Frame(window), Path(folder) / "github.json", completed)
            tab.repository.set("example/catalog")
            for failure in (False, True):
                with self.subTest(failure=failure):
                    release = threading.Event()

                    def probe(url):
                        release.wait(timeout=3)
                        if failure:
                            raise RuntimeError("probe failed")
                        return "ok"

                    with patch("kicad_manager.github_ui.probe_github_repository", side_effect=probe) as operation:
                        tab.test_button.invoke()
                        try:
                            self.assertTrue(tab.test_button.instate(["disabled"]))
                        finally:
                            release.set()
                        tab.job.exception(timeout=3)
                        tab.after_cancel(tab.timer)
                        tab.poll()
                        operation.assert_called_once_with("https://github.com/example/catalog.git")
                    self.assertIn("probe failed" if failure else "ok", tab.status.get())
                    self.assertTrue(tab.test_button.instate(["!disabled"]))
                    self.assertIsNone(tab.worker)
            self.assertEqual(completed.call_count, 2)
