"""Exercise the selector inventory without using the user's KiCad configuration."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from kicad_manager.library_index import scan_libraries
from kicad_manager.storage_layout import LAYOUT_MARKER, create_workspace


class LibraryIndexTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = create_workspace(Path(temp.name))
        self.stock = self.root / "stock"
        self.config = self.root / "settings" / "10.0"
        self.config.mkdir(parents=True)
        (self.stock / "symbols").mkdir(parents=True)
        (self.stock / "footprints").mkdir()
        env = mock.patch.dict("os.environ", KICAD_CONFIG_HOME=str(self.config.parent),
                              KICAD10_SYMBOL_DIR=str(self.stock / "symbols"),
                              KICAD10_FOOTPRINT_DIR=str(self.stock / "footprints"))
        env.start()
        self.addCleanup(env.stop)

    @staticmethod
    def make_symbol(path, name):
        path.write_text(f'(kicad_symbol_lib (symbol "{name}"))', "utf8")

    def test_global_stock_aliases_disabled_libraries_and_missing_files(self):
        self.make_symbol(self.stock / "symbols" / "Stock.kicad_sym", "A")
        self.make_symbol(self.stock / "symbols" / "Renamed.kicad_sym", "B")
        self.make_symbol(self.stock / "symbols" / "Off.kicad_sym", "C")
        self.make_symbol(self.root / "symbols" / "User.kicad_sym", "A")
        (self.config / "sym-lib-table").write_text(
            '(sym_lib_table (lib (name "Custom") (type "KiCad") (uri "${KIPRJMOD}/symbols/User.kicad_sym"))'
            '(lib (name "Off") (type "KiCad") (uri "${KICAD10_SYMBOL_DIR}/Off.kicad_sym") (disabled))'
            '(lib (name "Other") (type "KiCad") (uri "${KICAD10_SYMBOL_DIR}/Renamed.kicad_sym"))'
            '(lib (name "Gone") (type "KiCad") (uri "missing.kicad_sym")))', "utf8")
        entries, notes = scan_libraries("symbol", "Global", self.root)
        self.assertEqual([entry.ref for entry in entries], ["Custom:A", "Other:B", "Stock:A"])
        self.assertEqual(entries[0].physical_ref, "User:A")
        self.assertEqual(entries[0].root, self.root)
        self.assertEqual(entries[1].library, self.stock / "symbols" / "Renamed.kicad_sym")
        self.assertEqual(len(notes), 1)
        self.assertIn("Gone", notes[0])

    def test_footprint_alias_and_library_table_indirection(self):
        user = self.root / "footprints" / "User.pretty"
        stock = self.stock / "footprints" / "Stock.pretty"
        for folder in (user, stock):
            folder.mkdir()
            (folder / "Pkg.kicad_mod").write_text('(footprint "Pkg")')
        (self.config / "fp-lib-table").write_text('(fp_lib_table (lib (type Table) (uri "child.table")))')
        (self.root / "child.table").write_text(
            f'(fp_lib_table (lib (name "Custom") (type KiCad) (uri {json.dumps(user.as_posix())})))')
        entries, notes = scan_libraries("footprint", "Global", self.root)
        self.assertEqual(notes, [])
        self.assertEqual([entry.ref for entry in entries], ["Custom:Pkg", "Stock:Pkg"])
        self.assertEqual(entries[0].physical_ref, "User:Pkg")
        self.assertEqual(entries[0].library, user)
        local, notes = scan_libraries("footprint", "Yerel", self.root)
        self.assertEqual([entry.ref for entry in local], ["User:Pkg"])

    def test_symbol_listing_ignores_nested_units_and_refreshes_changes(self):
        path = self.root / "symbols" / "A.kicad_sym"
        path.write_text(r'''(kicad_symbol_lib ; (symbol "Fake")
        (symbol "Part" (property "Value" "test (\"quoted\")") (symbol "Part_0_1"))
        (symbol "Derived" (extends "Part")) (symbol "Second" (symbol "Second_1_1")))''', "utf8")
        bad = self.root / "symbols" / "Bad.kicad_sym"
        bad.write_text('(kicad_symbol_lib (symbol "MissingEnd")')
        entries, notes = scan_libraries("symbol", "Yerel", self.root)
        self.assertEqual([entry.name for entry in entries], ["Derived", "Part", "Second"])
        self.assertEqual(len(notes), 1)
        self.assertIn("Bad", notes[0])
        self.make_symbol(path, "Changed")
        self.assertEqual(scan_libraries("symbol", "Yerel", self.root)[0][0].ref, "A:Changed")

    def test_legacy_and_central_database_assets_do_not_mask_workspace(self):
        self.make_symbol(self.root / "symbols" / "A.kicad_sym", "Local")
        dbs = []
        for label in ("Central", "Legacy"):
            db = self.root / label / "parts.sqlite"
            db.parent.mkdir()
            if label == "Central":
                (db.parent / LAYOUT_MARKER).touch()
            base = db.parent if label == "Central" else db.parent / "assets"
            (base / "symbols").mkdir(parents=True)
            self.make_symbol(base / "symbols" / "A.kicad_sym", "Component")
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("CREATE TABLE catalog_libraries(alias,kind,filename)")
                conn.execute("INSERT INTO catalog_libraries VALUES (?, 'symbols', 'A.kicad_sym')", (label,))
            dbs.append((db, label))
        missing = self.root / "missing.sqlite"
        entries, notes = scan_libraries("symbol", "Yerel", self.root, dbs + [(missing, "Missing")])
        self.assertEqual(len(notes), 1)
        self.assertFalse(missing.exists())
        self.assertEqual([e.ref for e in entries], ["A:Local", "Central:Component", "Legacy:Component"])
        self.assertEqual([e.root for e in entries], [self.root, self.root / "Central", self.root / "Legacy"])
        self.assertEqual(len({e.group for e in entries}), 3)

    def test_no_limit_on_large_stock_libraries(self):
        source = "".join(f'(symbol "S{i:05}" (symbol "S{i:05}_0_1"))' for i in range(22784))
        (self.stock / "symbols" / "Large.kicad_sym").write_text(f"(kicad_symbol_lib {source})", "utf8")
        entries, notes = scan_libraries("symbol", "Global", self.root)
        self.assertFalse(notes)
        self.assertEqual(len(entries), 22784)
        self.assertEqual(entries[-1].ref, "Large:S22783")

    def test_kicad_format_and_mixed_indentation_have_the_same_top_level_symbols(self):
        path = self.stock / "symbols" / "Device.kicad_sym"
        source = ('(kicad_symbol_lib\n\t(generator "kicad_symbol_editor")\n\t(symbol "R"\n'
                  '\t\t(symbol "R_0_1")\n\t)\n\t(symbol "R2" (extends "R"))\n)')
        for text in (source, source.replace('\t(symbol "R2"', '  (symbol "R2"')):
            path.write_text(text, "utf8")
            entries, notes = scan_libraries("symbol", "Global", self.root)
            self.assertFalse(notes)
            self.assertEqual([entry.ref for entry in entries], ["Device:R", "Device:R2"])
