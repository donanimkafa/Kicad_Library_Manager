"""Persist the exact physical library chosen in the embedded part picker."""

from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from kicad_manager.catalog_data import FIELDS
from kicad_manager.catalog_paths import catalog_key, liburi
from kicad_manager.catalog_records import save_record
from kicad_manager.catalog_store import prepare_catalog
from kicad_manager.library_index import LibraryEntry
from kicad_manager.storage_layout import asset_root


class PickedCatalogTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.stock = self.root / "stock"
        self.tables = {"sym": {}, "fp": {}}
        for patch in (mock.patch("kicad_manager.catalog_assets.HOME", self.root / "backup"),
                      mock.patch("kicad_manager.catalog_assets.kicad_share", return_value=self.stock),
                      mock.patch("kicad_manager.catalog_assets.global_tables",
                                 side_effect=lambda _, __, kind, ___: self.tables[kind]),
                      mock.patch.dict("os.environ", KICAD10_SYMBOL_DIR=str(self.stock / "symbols"),
                                      KICAD10_FOOTPRINT_DIR=str(self.stock / "footprints"))):
            patch.start()
            self.addCleanup(patch.stop)
        self.db, _ = prepare_catalog(self.root / "Target")
        self.assets = asset_root(self.db.parent)

    def save(self, symbol, footprint="", *, picked, model="", previous=None):
        fields = dict(category="Sensors", resistance="Test", symbol=symbol, footprint=footprint, model_3d=model)
        ipn, expected = previous or (None, None)
        ipn, saved, missing = save_record(self.db, None, ipn, expected, [fields.get(k, "") for k, _ in FIELDS],
                                          "", "{}", None, picked_libraries=picked)
        self.assertFalse(missing)
        return ipn, saved

    def symbol(self, root, marker):
        path = root / "symbols" / "Device.kicad_sym"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'(kicad_symbol_lib (symbol "R" (property "Value" "{marker}")))')
        return LibraryEntry("Device", "R", path, root, "Device")

    def test_same_reference_can_switch_from_global_to_local_without_changing_text(self):
        stock = self.symbol(self.stock, "Stock")
        local = self.symbol(self.root, "Local")
        self.tables["sym"]["Device"] = ("KiCad", stock.library)
        original = self.save(stock.ref, picked={"symbol": stock})
        self.assertEqual(original[1][2], "Device:R")
        legacy = self.symbol(self.assets, "Other")
        _, saved = self.save(local.ref, picked={"symbol": local}, previous=original)
        self.assertTrue(saved[2].startswith("KPY_"))
        self.assertIn("Local", (self.assets / "symbols" / "Sensors.kicad_sym").read_text())
        self.assertIn("Other", legacy.library.read_text())
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM kpm_global_links").fetchone()[0], 0)

    def test_global_symbol_can_be_combined_with_aliased_local_footprint_and_relative_models(self):
        stock = self.symbol(self.stock, "Stock")
        self.tables["sym"]["Device"] = ("KiCad", stock.library)
        library = self.root / "footprints" / "Physical.pretty"
        library.mkdir(parents=True)
        local = LibraryEntry("Company", "A", library, self.root, "Company")
        (library / "Case.step").write_bytes(b"local model")
        (self.root / "models").mkdir()
        (self.root / "models" / "Cap.step").write_bytes(b"second model")
        (library / "A.kicad_mod").write_text('(footprint "A" (model "Case.step" (offset (xyz 1 2 3))) '
                                             '(model "${KIPRJMOD}/models/Cap.step"))')
        with mock.patch("kicad_manager.catalog_assets.find_asset_library", return_value=stock.library) as lookup:
            _, saved = self.save(stock.ref, local.ref, picked={"footprint": local}, model="Case.step")
        lookup.assert_called_once()
        self.assertEqual(saved[2], stock.ref)
        self.assertTrue(saved[3].startswith("KPY_"))
        self.assertEqual((self.db.parent / saved[4]).read_bytes(), b"local model")
        self.assertEqual((self.assets / "models" / "Cap.step").read_bytes(), b"second model")
        copied, = self.assets.rglob("*.kicad_mod")
        self.assertIn("(offset (xyz 1 2 3))", copied.read_text())
        self.assertNotIn("${KIPRJMOD}", copied.read_text())

    def test_another_catalog_can_supply_portable_model_references(self):
        source, _ = prepare_catalog(self.root / "Source")
        base = asset_root(source.parent)
        library = base / "footprints" / "Company.pretty"
        library.mkdir(parents=True, exist_ok=True)
        model = base / "models" / "A.step"
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_bytes(b"managed model")
        uri = liburi(catalog_key(source), model.relative_to(source.parent))
        (library / "Item.kicad_mod").write_text(f'(footprint "Item" (model "{uri}"))')
        fp = LibraryEntry("KPY_Source", "Item", library, source.parent, "Company")
        sym = self.symbol(self.root, "Local")
        _, saved = self.save(sym.ref, fp.ref, picked={"symbol": sym, "footprint": fp}, model=uri)
        self.assertEqual((self.db.parent / saved[4]).read_bytes(), b"managed model")
