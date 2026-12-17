import gc
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from kicad_manager.native_part_ui import NativePartWindow
from kicad_manager.native_parts import NativeParts
from kicad_manager.symbol_library import SymbolLibrary
from kicad_manager.catalog_store import LibraryRegistry
from kicad_manager.main_window import CategoryWindow
from kicad_manager.storage_layout import create_workspace


class NativePartTests(TestCase):
    def setUp(self):
        self.addCleanup(gc.collect)

    def test_partial_footprint_update_keeps_description_and_models(self):
        with TemporaryDirectory() as temp, patch("kicad_manager.native_parts.HOME", Path(temp)):
            folder = Path(temp) / "A.pretty"
            folder.mkdir()
            target = folder / "X.kicad_mod"
            target.write_text('(footprint "X" (descr "keep") (model "A.step") (model "B.step"))')
            store = NativeParts(folder)
            store.save(target.name, "X", {"footprint": "A:X", "mpn": "New"})
            self.assertEqual(store.records[target.name]["mpn"], "New")
            self.assertIn('(descr "keep") (model "A.step") (model "B.step")', target.read_text())
            store.save(target.name, "X", {"footprint": "A:X", "description": ""})
            self.assertNotIn("(descr ", target.read_text())


    def test_workspace_pages_use_the_active_native_library(self):
        with TemporaryDirectory() as temp:
            root = create_workspace(Path(temp))
            reg = LibraryRegistry(root)
            reg.state = {"active": None, "libraries": {}}
            path = root / "symbols" / "Company.kicad_sym"
            lib = SymbolLibrary.create(path)
            with patch("kicad_manager.symbol_library.HOME", root):
                lib.add("J1", {"Value":"Connector", "Reference":"J"})
            (root / ".kpm-active-library").write_text("symbols/Company.kicad_sym")
            win = tk.Tk()
            win.withdraw()
            try:
                view = CategoryWindow(win, None, None, reg)
                self.assertEqual(view.catalog.snap.parts["J1"]["symbol"], "Company:J1")
                self.assertEqual(set(view.pages), {"Katalog", "Tüm Parçalar", "Kütüphaneler", "Projeden Aktar", "Tedarikçi Arama", "API Ayarları"})
                for name in view.pages:
                    view.navigate(name)
                    self.assertEqual(view.pages[name].winfo_manager(), "pack")
                self.assertFalse(list(root.rglob("parts.sqlite")))
            finally:
                win.destroy()

    def test_supplier_form_round_trip_without_catalog(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            sym = SymbolLibrary.create(folder / "Demo.kicad_sym")
            fp = folder / "Demo.pretty"
            fp.mkdir()
            root = tk.Tk()
            root.withdraw()
            self.addCleanup(root.destroy)
            product = SimpleNamespace(code="C123", mpn="Custom123", details={"Üretici": "Acme"},
                                      description="Test part", datasheet="https://example.org/sheet")
            for path, key in ((sym.path, "Custom123"), (fp, "Custom123.kicad_mod")):
                with self.subTest(path=path), patch("kicad_manager.native_parts.HOME", folder), \
                        patch("kicad_manager.symbol_library.HOME", folder), \
                        patch.dict(NativePartWindow.standard_libraries, {"symbol": []}):
                    editor = tk.Toplevel(root)
                    view = NativePartWindow(editor, path, editor.destroy)
                    view.apply_product("lcsc", product)
                    view.save()
                    editor.destroy()
                    self.assertEqual(view.selected, key)
                    values = NativeParts(path).records[key]
                    for field, value in (("lcsc", product.code), ("mpn", product.mpn),
                                         ("maker", "Acme"), ("datasheet", product.datasheet)):
                        self.assertEqual(values[field], value)
            self.assertFalse(list(folder.rglob("*.sqlite")))
