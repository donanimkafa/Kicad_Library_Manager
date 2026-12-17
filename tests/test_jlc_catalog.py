"""Offline replacement of selected JLC assets in a database library."""

from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from kicad_manager.catalog_data import registry_snapshot
from kicad_manager.catalog_store import prepare_catalog
from kicad_manager.jlc_catalog import find_existing, replace_existing
from kicad_manager.jlc_import import ReplacementRequired, transfer_selected
from kicad_manager.project_import import Component
from kicad_manager.storage_layout import asset_root


class JlcCatalogTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        patch = mock.patch("kicad_manager.catalog_assets.HOME", folder / "backup")
        patch.start()
        self.addCleanup(patch.stop)
        self.db, _ = prepare_catalog(folder / "DB")
        sym = folder / "New.kicad_sym"
        sym.write_text('(kicad_symbol_lib (version 20251024) (symbol "IC" (property "Value" "New")))')
        fp = folder / "New.pretty" / "Pkg.kicad_mod"
        fp.parent.mkdir()
        fp.write_text('(footprint "Pkg" (layer "F.Cu"))')
        self.row = Component("C123", sym, dict(lcsc="C123", mpn="IC", symbol="JLC:IC", footprint=""), "",
                             local_symbol=sym, local_fp=fp)
        self.assertIsNone(find_existing(self.db, self.row))
        self.add_record("First", "c123", "IC")

    def add_record(self, ipn, code, mpn):
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("INSERT OR IGNORE INTO categories(name) VALUES ('Sensors')")
            c.execute("INSERT INTO resistors(id,lcsc,mpn,category,symbol,footprint,model_3d,resistance,"
                      "part_code,technical_data) VALUES(?,?,?,'Sensors','Old:IC','Old:Footprint','old.step',"
                      "'Value','Custom','{}')", (ipn, code, mpn))
            c.execute("INSERT INTO kpm_manufacturers VALUES (?, 'Company')", (ipn,))

    def test_symbol_only_preserves_metadata_and_other_links(self):
        self.add_record("Other", "C321", "Alt")
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("UPDATE resistors SET technical_data=? WHERE id='First'", ('{"tolerance":2}',))
            c.execute("INSERT INTO part_alternatives VALUES ('First','Other')")
        before = registry_snapshot(self.db).parts
        existing = find_existing(self.db, self.row)
        self.assertEqual(existing[0], "First")
        replace_existing(self.db, self.row, existing, "Genel", include_model=False)
        after = registry_snapshot(self.db).parts
        self.assertNotEqual(after["First"]["symbol"], "Old:IC")
        self.assertTrue(after["First"]["symbol"].endswith(":IC"))
        before["First"]["symbol"] = after["First"]["symbol"]
        self.assertEqual(after, before)
        with closing(sqlite3.connect(self.db)) as c:
            self.assertEqual(c.execute("SELECT * FROM part_alternatives").fetchall(), [("First", "Other")])

    def test_selective_model_and_footprint_updates(self):
        model = self.db.parent.parent / "new.step"
        model.write_bytes(b"ISO-10303-21;\nHEADER;")
        self.row.values["model_3d"] = model.as_posix()
        replace_existing(self.db, self.row, find_existing(self.db, self.row), "Other", include_model=True)
        saved = registry_snapshot(self.db).parts["First"]
        self.assertEqual(saved["footprint"], "Old:Footprint")
        self.assertEqual((self.db.parent / saved["model_3d"]).read_bytes(), model.read_bytes())
        self.row.values.update(model_3d="", footprint="JLC:Pkg")
        replace_existing(self.db, self.row, find_existing(self.db, self.row), "Other", include_model=False)
        updated = registry_snapshot(self.db).parts["First"]
        self.assertTrue(updated["footprint"].endswith(":Pkg"))
        self.assertEqual(updated["model_3d"], saved["model_3d"])

    def test_full_transfer_requires_approval_then_replaces_all_three_assets(self):
        model = self.row.sheet.parent / "new.step"
        model.write_bytes(b"ISO-10303-21;\nHEADER;")
        self.row.values["footprint"] = "JLC:Pkg"
        self.row.local_fp.write_text(f'(footprint "Pkg" (layer "F.Cu") (model "{model.as_posix()}"))', "utf8")
        options = dict(symbol=True, footprint=True, models=self.db.parent / "models",
                       catalog=self.db, category="Other")
        with self.assertRaises(ReplacementRequired) as prompt:
            transfer_selected(self.row, **options)
        self.assertEqual(registry_snapshot(self.db).parts["First"]["symbol"], "Old:IC")
        transfer_selected(self.row, approved=prompt.exception.targets, **options)
        parts = registry_snapshot(self.db).parts
        self.assertEqual(list(parts), ["First"])
        self.assertTrue(parts["First"]["symbol"].endswith(":IC"))
        self.assertTrue(parts["First"]["footprint"].endswith(":Pkg"))
        self.assertEqual((self.db.parent / parts["First"]["model_3d"]).read_bytes(), model.read_bytes())

    def test_mpn_match_is_allowed_only_without_a_conflicting_lcsc_code(self):
        self.row.values["lcsc"] = "C444"
        with self.assertRaisesRegex(ValueError, "farklı"):
            find_existing(self.db, self.row)
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("UPDATE resistors SET lcsc=''")
        replace_existing(self.db, self.row, find_existing(self.db, self.row), "Genel", include_model=False)
        self.assertEqual(registry_snapshot(self.db).parts["First"]["lcsc"], "C444")

    def test_changed_or_ambiguous_matches_cannot_be_overwritten(self):
        existing = find_existing(self.db, self.row)
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("UPDATE resistors SET mpn='Different' WHERE id='First'")
        with self.assertRaisesRegex(ValueError, "değişti"):
            replace_existing(self.db, self.row, existing, "Genel", include_model=False)
        self.add_record("Other", "C222", "IC")
        with self.assertRaisesRegex(ValueError, "birden fazla"):
            find_existing(self.db, self.row)
        self.assertEqual(registry_snapshot(self.db).parts["First"]["symbol"], "Old:IC")
        self.assertFalse(list(asset_root(self.db.parent).rglob("*.kicad_sym")))
