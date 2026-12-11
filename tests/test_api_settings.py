import os
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
import unittest
from unittest.mock import patch

from kicad_manager import api_settings


@unittest.skipUnless(os.name == "nt", "Windows DPAPI")
class ApiSettingsTests(unittest.TestCase):
    def test_save_reopen_update_and_clear(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "supplier-api.dat"
            with patch.object(api_settings, "settings_path", return_value=path), patch.dict(
                    os.environ, {"MOUSER_API_KEY": "env-example"}):
                root = tk.Tk()
                root.withdraw()
                try:
                    page = api_settings.ApiSettingsTab(root)
                    values = dict(zip(api_settings.FIELDS, ("example-key", "example-id", "example-secret")))
                    for key, value in values.items():
                        page.values[key].set(value)
                    page.save()
                    self.assertNotIn(b"example-secret", path.read_bytes())
                    self.assertEqual(api_settings.search_credentials(), values)
                    page.destroy()
                    page = api_settings.ApiSettingsTab(root)
                    self.assertEqual({k: v.get() for k, v in page.values.items()}, values)
                    page.values["MOUSER_API_KEY"].set("")
                    page.save()
                    self.assertEqual(api_settings.search_credentials()["MOUSER_API_KEY"], "env-example")
                    for var in page.values.values():
                        var.set("")
                    page.save()
                    self.assertFalse(path.exists())
                finally:
                    root.destroy()
