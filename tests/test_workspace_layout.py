from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from kicad_manager.catalog_store import openbase
from kicad_manager.storage_layout import create_workspace


class WorkspaceLayoutTests(TestCase):
    def test_standalone_and_catalog_storage(self):
        with TemporaryDirectory() as temp:
            root = create_workspace(Path(temp) / "workspace")
            symbols = root / "symbols" / "Test.kicad_sym"
            symbols.write_text("(kicad_symbol_lib)")
            create_workspace(root)
            self.assertFalse(list(root.rglob("*.sqlite")))
            with patch("kicad_manager.catalog_store.HOME", Path(temp) / "settings"):
                database, dbl, registry = openbase(root)
                self.assertEqual(database.parent, root / "catalogs" / "default")
                self.assertTrue(dbl.is_file())
                self.assertEqual(openbase(database.parent)[0], database)
                key = "a" * 32
                registry.state["libraries"][key] = {"name": "Deneme", "archived": False}
                second, _ = registry.open(key, creating=True)
                registry.save()
                self.assertEqual(second.parent, root / "catalogs" / key)
                self.assertEqual(openbase(second.parent)[0], second)
            self.assertEqual(symbols.read_text(), "(kicad_symbol_lib)")
