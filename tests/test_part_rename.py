"""Renaming a company library symbol without replacing related assets."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from kicad_manager.library_index import LibraryEntry
from kicad_manager.native_parts import NativeParts, native_snapshot
from kicad_manager.sexpr import ch, field, v
from kicad_manager.symbol_library import property_text


OLD = "RS-05K104JT"
NEW = "100K %1 0805"


class PartRenameTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = self.root = Path(temp.name)
        for module in ("geometry", "symbol_library", "native_parts"):
            patch = mock.patch("kicad_manager." + module + ".HOME", root / "backup")
            patch.start()
            self.addCleanup(patch.stop)
        self.path = root / "Company.kicad_sym"
        incoming = property_text("KPM Alternatives", json.dumps([OLD, "Z"]))
        outgoing = property_text("KPM Alternatives", json.dumps(["Z"]))
        source = f'''(kicad_symbol_lib (version 20251024)
 (symbol "A" {incoming})
 (symbol "{OLD}"
   (property "Reference" "R")
   (property "Value" "{OLD}")
   (property "MPN" "ARG05BTC1003")
   (property "LCSC" "C118844")
   (property "Footprint" "Company:R0805")
   (property "3D Model" "models/R0805.step")
   (property "ki_keywords" "resistor")
   (property "Package" "0805" (hide yes))
   {outgoing}
   (symbol "{OLD}_0_1" (rectangle (start -1 -1) (end 1 1)))
   (symbol "{OLD}_1_1" (pin passive line (at 0 0 0))))
 (symbol "Derived" (extends "{OLD}") (property "Value" "Variant"))
 (symbol "Z" (property "Description" "{OLD}"))
)'''
        self.original = source.replace("\n", "\r\n").encode("utf-8-sig")
        self.path.write_bytes(self.original)
        self.store = NativeParts(self.path)

    def test_rename_keeps_physical_drawing_and_updates_only_local_links(self):
        previous = self.store.records[OLD].copy()
        self.assertEqual(self.store.save(OLD, NEW, previous), NEW)
        row = native_snapshot(self.path).parts[NEW]
        self.assertEqual(row["symbol"], f"Company:{NEW}")
        for key in ("resistance", "mpn", "lcsc", "footprint", "model_3d", "custom_properties"):
            self.assertEqual(row[key], previous[key])
        lib = self.store.symbols
        self.assertNotIn(OLD, lib.symbols)
        self.assertEqual([n[1] for n in ch(lib.symbols[NEW], "symbol")], [NEW + "_0_1", NEW + "_1_1"])
        self.assertEqual(v(lib.symbols["Derived"], "extends"), NEW)
        self.assertEqual(field(lib.symbols["Z"], "Description"), OLD)
        self.assertIn('(property "Package" "0805" (hide yes))', lib.text)
        self.assertIn('(pin passive line (at 0 0 0))', lib.text)
        self.assertEqual(self.store.alternatives(NEW), {"A", "Z"})
        self.assertEqual(self.store.alternatives("A"), {"Z"})
        self.assertTrue(self.path.read_bytes().startswith(b"\xef\xbb\xbf"))
        backup, = (self.root / "backup").rglob("*_Company.kicad_sym")
        self.assertEqual(backup.read_bytes(), self.original)

        # Move to the other end of the sort order. "Z" had no alternatives property.
        self.store.save(NEW, "ZZ", {"symbol": "Company:ZZ"})
        self.assertEqual(self.store.alternatives("ZZ"), set())
        self.assertEqual(self.store.alternatives("A"), {"Z", "ZZ"})
        self.assertEqual(self.store.alternatives("Z"), {"ZZ"})

    def test_rename_and_property_edits_are_one_commit(self):
        self.assertEqual(self.store.records["Derived"]["custom_properties"], {})
        self.store.save(OLD, NEW, {"custom_properties": {"Tolerans": "%1"}, "resistance": "100K"})
        reloaded = NativeParts(self.path)
        self.assertEqual(reloaded.records[NEW]["custom_properties"], {"Tolerans": "%1"})
        self.assertEqual(reloaded.records[NEW]["resistance"], "100K")
        self.assertEqual(reloaded.records["Derived"]["custom_properties"], {})
        self.assertEqual(reloaded.records["Derived"]["mpn"], "ARG05BTC1003")
        self.assertEqual(reloaded.records["Derived"]["resistance"], "Variant")
        self.assertEqual(field(reloaded.symbols.symbols[NEW], "ki_keywords"), "resistor")

    def test_rename_with_explicit_drawing_replacement_keeps_unseen_source_fields(self):
        source = self.root / "Other.kicad_sym"
        source.write_text('(kicad_symbol_lib (version 20251024) (symbol "Replacement" '
                          '(property "Vendor Field" "Extra") (symbol "Replacement_1_1")))', "utf8")
        choice = LibraryEntry("Other", "Replacement", source, self.root, "Other")
        values = dict(self.store.records[OLD], symbol=choice.ref)
        self.store.save(OLD, NEW, values, choice=choice)
        self.assertEqual(self.store.records[NEW]["custom_properties"], {"Package": "0805", "Vendor Field": "Extra"})
        self.assertEqual(self.store.alternatives(NEW), {"A", "Z"})

    def test_rejected_changes_leave_original_intact(self):
        for name, changes in (("A", {}), ("Bad:name", {}), ("", {}), (NEW, {"symbol": "Other:Drawing"}),
                              (NEW, {"custom_properties": {"MPN": "abc"}})):
            with self.subTest(name=name, changes=changes):
                with self.assertRaises(ValueError):
                    self.store.save(OLD, name, changes)
                self.assertEqual(self.path.read_bytes(), self.original)
        self.path.write_bytes(self.original + b"\n")
        with self.assertRaisesRegex(ValueError, "değişti"):
            self.store.save(OLD, NEW, {})
        self.assertEqual(self.path.read_bytes(), self.original + b"\n")

    def test_footprint_file_name_cannot_be_changed_by_symbol_editing(self):
        library = self.root / "Company.pretty"
        library.mkdir()
        path = library / "R0805.kicad_mod"
        path.write_bytes(b'(footprint "R0805")')
        with self.assertRaisesRegex(ValueError, "footprint"):
            NativeParts(library).save(path.name, NEW, {})
        self.assertEqual(list(library.iterdir()), [path])
