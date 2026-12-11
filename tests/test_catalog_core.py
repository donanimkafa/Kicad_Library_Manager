"""Tests for catalog database creation, IPN generation, duplicate checks, and asset storage."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from kicad_manager import catalog_assets, catalog_data, catalog_store, portable


class TestCatalogCore(unittest.TestCase):
    def test_manual_standard_references_survive_save_and_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "Catalog"
            catalog_store.create_layout(folder)
            db, _ = catalog_store.prepare_catalog(folder)
            symbol = root / "stock/symbols/MCU.kicad_sym"
            footprint = root / "stock/footprints/Package.pretty"
            symbol.parent.mkdir(parents=True)
            footprint.mkdir(parents=True)
            symbol.write_text('(kicad_symbol_lib (symbol "Chip"))')
            (footprint / "QFP.kicad_mod").write_text('(footprint "QFP")')
            tables = {"sym": {"MCU": ("KiCad", symbol)}, "fp": {"Package": ("KiCad", footprint)}}
            part = dict(id="A", category="Test", symbol="MCU:Chip", footprint="Package:QFP", model_3d="")
            with mock.patch.object(catalog_assets, "kicad_share", return_value=root / "stock"), \
                    mock.patch.object(catalog_assets, "global_tables", side_effect=lambda _, __, k, ___: tables[k]), \
                    mock.patch.object(catalog_assets, "find_asset_library", side_effect=[symbol, footprint]), \
                    closing(sqlite3.connect(db)) as c, c:
                c.execute("INSERT INTO resistors(id,category,symbol,footprint,resistance,part_code) VALUES ('A','Test','MCU:Chip','Package:QFP','A','')")
                self.assertFalse(catalog_assets.collect_catalog_assets(db, part, connection=c))
                self.assertEqual((part["symbol"], part["footprint"]), ("MCU:Chip", "Package:QFP"))
                self.assertEqual(c.execute("SELECT symbol,footprint FROM kpm_global_links WHERE id='A'").fetchone(),
                                 ("MCU:Chip", "Package:QFP"))
            with mock.patch.object(catalog_store, "find_asset_library", side_effect=AssertionError):
                catalog_store.copy_linked_drawings(db)
            with closing(sqlite3.connect(db)) as c:
                self.assertEqual(c.execute("SELECT symbol,footprint FROM resistors WHERE id='A'").fetchone(),
                                 ("MCU:Chip", "Package:QFP"))

    def test_direct_database_registration_publishes_missing_asset_aliases(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch(
            "kicad_manager.library_tables.kicad_config_dir", return_value=Path(tmp)
        ), mock.patch.object(portable, "HOME", Path(tmp)):
            root = Path(tmp)
            catalog = root / "Library"
            catalog_store.create_layout(catalog)
            db, dbl = catalog_store.prepare_catalog(catalog)
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.executemany("INSERT INTO catalog_libraries VALUES (?,?,?)", [
                    ("ManagedSym", "symbols", "S.kicad_sym"),
                    ("ManagedFp", "footprints", "F.pretty"),
                ])
            sym, fp = root / "sym-lib-table", root / "fp-lib-table"
            fp.write_text('(fp_lib_table (lib (name "MyLib") (type "KiCad") (uri "old.pretty")))')
            self.assertEqual(portable.direct_catalog_tables(db), {})
            sym.write_text(f'(sym_lib_table (lib (name "Company") (type "Database") (uri "{dbl.as_posix()}")))', encoding="utf8")
            self.assertIn("güncellendi", portable.refresh_portable(db))
            self.assertIn((catalog / "symbols/S.kicad_sym").as_posix(), sym.read_text(encoding="utf8"))
            self.assertIn((catalog / "footprints/F.pretty").as_posix(), fp.read_text(encoding="utf8"))
            self.assertIn("old.pretty", fp.read_text(encoding="utf8"))
            self.assertEqual(portable.direct_catalog_tables(db), {})
            fp.write_text('(fp_lib_table (lib (name "ManagedFp") (type "KiCad") (uri "other.pretty")))')
            with self.assertRaisesRegex(ValueError, "başka kaynağa"):
                portable.direct_catalog_tables(db)

    def test_open_selected_catalog_and_remember_it(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(catalog_store, "HOME", Path(tmp)):
            registry = catalog_store.initialize_registry(Path(tmp))
            key = "b" * 32
            registry.state["libraries"][key] = {"name": "B", "archived": False}
            expected, _ = registry.open(key, creating=True)
            registry.save()

            for folder in (expected.parent, registry.base):
                db, dbl, opened = catalog_store.openbase(folder)
                self.assertEqual(db, expected)
                self.assertEqual(dbl.parent, expected.parent)
                self.assertEqual(opened.state["active"], key)

    def test_bind_project_restores_tables_and_database_on_write_failure(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(catalog_store, "HOME", Path(tmp)):
            catalog = Path(tmp) / "catalog"
            catalog_store.create_layout(catalog)
            db, dbl = catalog_store.prepare_catalog(catalog)
            (catalog / "footprints" / "Example.pretty").mkdir()
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("INSERT INTO catalog_libraries VALUES ('Example', 'footprints', 'Example.pretty')")
                conn.execute("INSERT INTO resistors (id, symbol, footprint, resistance, part_code) "
                             "VALUES ('part', 'Original:R', '', '', '')")

            project = Path(tmp) / "example.kicad_pro"
            symbol_table = project.parent / "sym-lib-table"
            footprint_table = project.parent / "fp-lib-table"
            original = b"(sym_lib_table\r\n)\r\n"
            symbol_table.write_bytes(original)

            def collect(database, part, connection):
                part["symbol"] = "Updated:R"

            def write(path, data):
                if path == footprint_table:
                    raise PermissionError("locked")
                catalog_store.file_atomic(path, data)

            with mock.patch.object(catalog_store, "collect_catalog_assets", side_effect=collect), \
                    mock.patch("kicad_manager.common.file_atomic", side_effect=write):
                with self.assertRaises(PermissionError):
                    catalog_store.bind_catalog_project(db, dbl, project)
            self.assertEqual(symbol_table.read_bytes(), original)
            self.assertFalse(footprint_table.exists())
            with closing(sqlite3.connect(db)) as conn:
                self.assertEqual(conn.execute("SELECT symbol FROM resistors").fetchone(), ("Original:R",))

    def test_prepare_catalog_and_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            cat_dir = Path(tmp) / "Catalog"
            catalog_store.create_layout(cat_dir)
            db, dbl = catalog_store.prepare_catalog(cat_dir)
            self.assertTrue(db.is_file())
            self.assertTrue(dbl.is_file())
            self.assertIn("SQLite3 ODBC Driver", dbl.read_text(encoding="utf-8"))

            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute(
                    "INSERT INTO resistors (id, symbol, footprint, resistance, part_code, category, mpn, lcsc, technical_data) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    ("RES-10K-0603", "Sym:R", "Fp:R_0603", "10k", "P1", "Resistors", "RC0603FR-0710KL", "C25804", '{"power": 0.1}'),
                )
            snap = catalog_data.registry_snapshot(db)
            self.assertIn("RES-10K-0603", snap.parts)
            self.assertEqual(snap.parts["RES-10K-0603"]["power"], 0.1)

    def test_next_ipn_and_duplicate_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            cat_dir = Path(tmp) / "Catalog"
            catalog_store.create_layout(cat_dir)
            db, _ = catalog_store.prepare_catalog(cat_dir)
            with closing(sqlite3.connect(db)) as conn, conn:
                ipn1 = catalog_data.next_ipn(conn, "Dirençler", "10kΩ", "Resistor_SMD:R_0603_1608Metric", "Device:R")
                self.assertEqual(ipn1, "RES-10K-0603")
                conn.execute(
                    "INSERT INTO resistors (id, symbol, footprint, resistance, part_code, category, mpn, lcsc) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (ipn1, "Sym:R", "Fp:R_0603", "10k", "", "Dirençler", "MPN-123", "C111"),
                )
                ipn2 = catalog_data.next_ipn(conn, "Dirençler", "10kΩ", "Resistor_SMD:R_0603_1608Metric", "Device:R")
                self.assertEqual(ipn2, "RES-10K-0603-02")

                self.assertIn(ipn1, catalog_data.duplicate_code(conn, {"mpn": " mpn-123 "}))
                self.assertIn(ipn1, catalog_data.duplicate_code(conn, {"lcsc": "c111"}))
                self.assertEqual("", catalog_data.duplicate_code(conn, {"mpn": "MPN-123"}, exclude_ipn=ipn1))
                self.assertEqual("", catalog_data.duplicate_code(conn, {"mpn": "", "lcsc": ""}))

    def test_store_catalog_asset_deduplicates_and_renames(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "footprints" / "Resistors.pretty"
            first = catalog_assets.store_catalog_asset(folder, "R_0603.kicad_mod", b"(footprint A)")
            same = catalog_assets.store_catalog_asset(folder, "R_0603_other.kicad_mod", b"(footprint A)")
            different = catalog_assets.store_catalog_asset(folder, "R_0603.kicad_mod", b"(footprint B)")
            self.assertEqual(first, same)
            self.assertEqual(different.name, "R_0603-02.kicad_mod")

    def test_category_asset_stem_reserved_names(self):
        self.assertTrue(catalog_assets.category_asset_stem("CON").startswith("Kategori-"))
        self.assertIn("-", catalog_assets.category_asset_stem("A/B:C"))


if __name__ == "__main__":
    unittest.main()
