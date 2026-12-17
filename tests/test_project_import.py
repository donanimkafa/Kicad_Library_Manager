import gc
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import tkinter as tk
from unittest import TestCase, mock

from kicad_manager.catalog_data import registry_snapshot
from kicad_manager.catalog_store import LibraryRegistry, prepare_catalog
from kicad_manager.libraries_ui import LibrariesTab
from kicad_manager.native_parts import NativeParts
from kicad_manager.project_import import inspect_project, scan_project, transfer
from kicad_manager.sexpr import field
from kicad_manager.project_import_ui import ProjectImport
from kicad_manager.symbol_library import SymbolLibrary


class ProjectTests(TestCase):
    def setUp(self):
        self.addCleanup(gc.collect)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        for module in ("catalog_assets", "native_parts", "symbol_library"):
            patcher = mock.patch("kicad_manager." + module + ".HOME", self.base / "backup")
            patcher.start()
            self.addCleanup(patcher.stop)
        self.project = self.base / "Test.kicad_pro"
        self.project.write_text("{}")
        self.project.with_suffix(".kicad_sch").write_text(
            '(kicad_sch (sheet (property "Sheetfile" "sub.kicad_sch")))')
        self.sheet = self.base / "sub.kicad_sch"
        self.sheet.write_text('''(kicad_sch
            (lib_symbols (symbol "Local:Q" (property "Reference" "Q") (symbol "Q_1_1")))
            (symbol (lib_id "Local:Q") (property "Reference" "Q1") (property "Value" "abc")
                (property "MPN" "K123") (property "Manufacturer" "Example")
                (property "Footprint" "Local:Pkg") (property "LCSC" "C123"))
            (symbol (lib_id "Local:Q") (property "Reference" "Q2") (property "Value" "def"))
            (symbol (lib_id "power:GND") (property "Reference" "#PWR01"))
            (sheet (property "Sheetfile" "Test.kicad_sch")))''')
        self.pretty = self.base / "Local.pretty"
        self.pretty.mkdir()
        (self.pretty / "Pkg.kicad_mod").write_text(
            '(footprint "Pkg" (layer "F.Cu") (model "${KIPRJMOD}/case.step"))')
        (self.base / "case.step").write_bytes(b"model")
        self.rows, _ = scan_project(self.project)

    def test_board_respects_bom_exclusions(self):
        self.sheet.write_text('(kicad_sch (symbol (lib_id "Local:Q") (in_bom no) (property "Reference" "Q1")))')
        self.project.with_suffix(".kicad_pcb").write_text('''(kicad_pcb
            (footprint "Local:Pkg" (property "Reference" "Q1"))
            (footprint "Local:Pkg" (property "Reference" "Q2") (attr smd exclude_from_bom))
            (footprint "Local:Pkg" (property "Reference" "Q3")))''')
        rows, _ = scan_project(self.project)
        self.assertEqual([r.reference for r in rows], ["Q3"])

    def test_multiple_units_keep_unannotated_parts(self):
        self.sheet.write_text('(kicad_sch ' + ''.join(
            f'(symbol (lib_id "Local:Q") (unit {unit}) (property "Reference" "{label}"))'
            for label in ("U1", "U?") for unit in (1, 2)) + ')')
        rows, _ = scan_project(self.project)
        self.assertEqual([r.reference for r in rows], ["U1", "U?", "U?"])

    def test_selected_catalog_import(self):
        before = self.sheet.read_bytes()
        self.assertEqual([r.reference for r in self.rows], ["Q1", "Q2"])
        db, _ = prepare_catalog(self.base / "catalog")
        results = transfer(self.rows[:1], self.project, db, "Custom")
        self.assertTrue(results[0][0], results)
        part, = registry_snapshot(db).parts.values()
        self.assertEqual((part["mpn"], part["maker"], part["lcsc"]), ("K123", "Example", "C123"))
        self.assertTrue(part["symbol"].endswith(":Q"))
        self.assertTrue(part["footprint"].endswith(":Pkg"))
        self.assertEqual((db.parent / part["model_3d"]).read_bytes(), b"model")
        self.assertFalse(transfer(self.rows[:1], self.project, db, "Custom")[0][0])
        self.assertEqual(self.sheet.read_bytes(), before)

    def test_missing_asset_skips_one_and_no_code_duplicate(self):
        self.rows[0].values["footprint"] = "Local:Missing"
        db, _ = prepare_catalog(self.base / "catalog")
        report = transfer(self.rows * 2, self.project, db, "Genel")
        self.assertEqual([ok for ok, _ in report], [False, True, False, False])
        with closing(sqlite3.connect(db)) as conn:
            self.assertEqual(conn.execute("SELECT resistance FROM resistors").fetchall(), [("def",)])

    def test_native_destinations(self):
        sym = self.base / "Target.kicad_sym"
        SymbolLibrary.create(sym)
        self.assertTrue(transfer(self.rows[:1], self.project, sym, "")[0][0])
        self.assertIn("Q", SymbolLibrary(sym).symbols)
        dest = self.base / "footprints" / "Target.pretty"
        dest.mkdir(parents=True)
        report = transfer(self.rows[:1] * 2, self.project, dest, "")
        self.assertEqual([ok for ok, _ in report], [True, False], report)
        model = Path(NativeParts(dest).records["Pkg.kicad_mod"]["model_3d"])
        self.assertNotEqual(model, self.base / "case.step")
        self.assertEqual(model.read_bytes(), b"model")

    def test_pair_and_preflight(self):
        rows, _, checks = inspect_project(self.project)
        self.assertEqual(checks, [("Var", "Kütüphane", "Var"), ("Var", "Tanımsız", "—")])
        sym = self.base / "Devices.kicad_sym"
        SymbolLibrary.create(sym)
        dest = self.base / "footprints" / "Packages.pretty"
        dest.mkdir(parents=True)
        self.assertFalse(transfer(rows[1:], self.project, sym, "", dest)[0][0])
        self.assertFalse(SymbolLibrary(sym).symbols)
        result = transfer(rows[:1], self.project, sym, "", dest)
        self.assertTrue(result[0][0], result)
        self.assertEqual(field(SymbolLibrary(sym).symbols["Q"], "Footprint"), "Packages:Pkg")
        self.assertTrue((dest / "Pkg.kicad_mod").is_file())
        other = dest.with_name("Other.pretty")
        other.mkdir()
        self.assertFalse(transfer(rows[:1], self.project, sym, "", other)[0][0])
        self.assertFalse(list(other.iterdir()))
        (self.base / "case.step").unlink()
        self.assertEqual(inspect_project(self.project)[2][0][2], "Eksik")

    def test_inline_filter_and_archive(self):
        registry = LibraryRegistry(self.base)
        registry.open("default", creating=True)
        key, _, _ = registry.create("Old")
        registry.state["libraries"][key]["archived"] = True
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        tab = LibrariesTab(root, registry, mock.Mock())
        panel = ProjectImport(tab)
        self.assertNotIn(key, panel.targets)
        panel.loaded((self.rows, []))
        panel.query.set("K123")
        panel.select_visible()
        self.assertEqual(panel.table.selection(), ("0",))
        self.assertIs(panel.winfo_toplevel(), root)
        with mock.patch("kicad_manager.libraries_ui.simpledialog.askstring", side_effect=["Sch", "Pads"]):
            panel.create_library("symbols")
            panel.create_library("footprints")
        self.assertEqual(panel.table.selection(), ("0",))
        self.assertEqual(panel.selected_path("symbols").name, "Sch.kicad_sym")
        self.assertEqual(panel.selected_path("footprints").name, "Pads.pretty")
        self.assertFalse(panel.submit.instate(["disabled"]))
        panel.mode.current(3)
        panel.target_changed()
        self.assertEqual(panel.selected_path("catalog").name, "parts.sqlite")
        panel.destroy()
