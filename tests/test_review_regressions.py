import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from kicad_manager import catalog_store
from kicad_manager.catalog_sync import validate_catalog
from kicad_manager.common import apply_files
from kicad_manager.library_tables import project_library_table
from kicad_manager.schematic_parts import catalog_part_keys, import_status


class ReviewRegressions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def catalog(self):
        folder = self.root / "catalog"
        catalog_store.create_layout(folder)
        return catalog_store.prepare_catalog(folder)[0]

    def test_import_distinguishes_tolerance(self):
        with closing(sqlite3.connect(self.catalog())) as db:
            db.execute("""INSERT INTO resistors(id,symbol,footprint,resistance,part_code,technical_data)
                          VALUES ('A','Device:R','R:0603','10k','','{"tolerance":"1%"}')""")
            keys = catalog_part_keys(db)
        part = dict(symbol="Device:R", footprint="R:0603", resistance="10k", tolerance="1%",
                    mpn="", lcsc="", mouser="", digikey="")
        self.assertEqual(import_status(part, keys), "Zaten kayıtlı")
        self.assertEqual(import_status(dict(part, tolerance="5%"), keys), "")

    def test_table_comment_does_not_hide_existing_entry(self):
        path = self.root / "sym-lib-table"
        asset = self.root / "test.kicad_sym"
        source = f'(sym_lib_table\n; old )\n(lib (name "Test") (uri "{asset.as_posix()}")))'
        path.write_text(source)
        self.assertEqual(project_library_table(path, "sym_lib_table", [("Test", "KiCad", asset)]), source)

    def test_embedded_model_must_exist_in_referenced_footprint(self):
        database = self.catalog()
        folder = database.parent / "footprints" / "P.pretty"
        folder.mkdir()
        uri = "kicad-embed://case.step"
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("INSERT INTO catalog_libraries VALUES ('P','footprints','P.pretty')")
            db.execute("""INSERT INTO resistors(id,symbol,footprint,resistance,part_code,model_3d)
                          VALUES ('A','','P:F','A','',?)""", (uri,))
        file = folder / "F.kicad_mod"
        file.write_text(f'(footprint "F" (model "{uri}") (embedded_files (file (name "case.step") (data |abc|))))')
        validate_catalog(database)
        file.write_text(f'(footprint "F" (model "{uri}"))')
        with self.assertRaisesRegex(ValueError, "gömülü model"):
            validate_catalog(database)

    def test_rollback_preserves_external_edit_and_restores_other_files(self):
        first, second = self.root / "first", self.root / "second"
        first.write_bytes(b"old")

        def failing_commit():
            second.write_bytes(b"external edit")
            raise ValueError("commit failed")

        with self.assertRaisesRegex(ValueError, "second"):
            apply_files({first: b"updated", second: b"new"}, self.root / "backup", commit=failing_commit)
        self.assertEqual(first.read_bytes(), b"old")
        self.assertEqual(second.read_bytes(), b"external edit")
