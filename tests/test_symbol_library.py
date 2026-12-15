import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kicad_manager.sexpr import field, raw
from kicad_manager.symbol_library import SymbolLibrary


class SymbolLibraryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        home = patch("kicad_manager.symbol_library.HOME", self.folder)
        home.start()
        self.addCleanup(home.stop)
        self.library = SymbolLibrary.create(self.folder / "target.kicad_sym")

    def test_create_update_remove(self):
        self.library.add("Örnek", {"Reference": "U", "Value": "Örnek"})
        before = self.library.path.read_bytes()
        self.library.update("Örnek", {"Description": 'USB "A"'})
        reopened = SymbolLibrary(self.library.path)
        self.assertEqual(field(reopened.symbols["Örnek"], "Description"), 'USB "A"')
        self.assertIn(before, [p.read_bytes() for p in self.folder.glob("symbol-backups/*/*.kicad_sym")])
        reopened.remove("Örnek")
        self.assertFalse(SymbolLibrary(self.library.path).symbols)

    def test_import_preserves_geometry_and_ancestors(self):
        path = self.folder / "source.kicad_sym"
        base = '(symbol "Base" (symbol "Base_1_1" (polyline (pts (xy 0 0) (xy 1 1)))))'
        path.write_text(f'(kicad_symbol_lib (version 20251024) {base} (symbol "Child" (extends "Base")))')
        source = SymbolLibrary(path)
        self.library.import_symbol(source, "Child")
        self.assertEqual(raw(self.library.text, self.library.symbols["Base"]), base)
        with self.assertRaises(ValueError):
            self.library.remove("Base")
        with self.assertRaises(ValueError):
            self.library.import_symbol(source, "Child")

    def test_external_change_and_existing_file_are_preserved(self):
        with self.assertRaises(FileExistsError):
            SymbolLibrary.create(self.library.path)
        changed = self.library.data + b"\n"
        self.library.path.write_bytes(changed)
        with self.assertRaisesRegex(ValueError, "yeniden açın"):
            self.library.add("Test", {})
        self.assertEqual(self.library.path.read_bytes(), changed)
