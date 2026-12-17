"""Offline coverage of JLC conversion, metadata, permanent storage and supplier selection."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase, mock
import gc
import sqlite3
import time
import tkinter as tk

from kicad_manager import jlc_import as jlc
from kicad_manager.catalog_browser import combined_snapshot
from kicad_manager.catalog_data import registry_snapshot
from kicad_manager.catalog_store import LibraryRegistry, prepare_catalog
from kicad_manager.main_window import CategoryWindow
from kicad_manager.model_pose import read_pose
from kicad_manager.native_parts import NativeParts
from kicad_manager.project_import import transfer
from kicad_manager.sexpr import field, one, parse
from kicad_manager.storage_layout import create_workspace
from kicad_manager.supplier_ui import FIELD_SUPPLIERS
from kicad_manager.suppliers import Product
from kicad_manager.symbol_library import SymbolLibrary


class JlcImportTests(TestCase):
    def setUp(self):
        self.addCleanup(gc.collect)
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = create_workspace(Path(tmp.name))
        self.product = Product("C123", "IC-1/A", "Sensor", 5, {"Üretici": "Maker"})
        self.sym = self.root / "symbols" / "IC.kicad_sym"
        SymbolLibrary.create(self.sym)
        self.fp = self.root / "footprints" / "Pads.pretty"
        self.fp.mkdir()
        for module in ("jlc_import", "catalog_assets", "native_parts", "symbol_library"):
            patch = mock.patch("kicad_manager." + module + ".HOME", self.root / "backup")
            patch.start()
            self.addCleanup(patch.stop)

    def fixture(self, folder, model=True):
        sym = folder / "Converted.kicad_sym"
        sym.write_text('(kicad_symbol_lib (version 20251024) (symbol "IC-1/A" '
                       '(property "Value" "IC-1{slash}A") (property "LCSC" "C123") '
                       '(property "Footprint" "JLC:Pkg") (symbol "IC-1/A_0_1")))', "utf8")
        fp = folder / "Converted.pretty" / "Pkg.kicad_mod"
        fp.parent.mkdir()
        fp.write_text('(footprint "Pkg" (layer "F.Cu") (tags "Pkg C123") '
                      '(model "packages3d/Pkg.step" (offset (xyz 1 2 3))))', "utf8")
        if model:
            path = folder / "JLC.pretty" / "packages3d" / "Pkg.step"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"ISO-10303-21;\nHEADER;")
        return sym, fp

    def test_code_and_product_url(self):
        self.assertEqual(jlc.code_from(" c25804 "), "C25804")
        self.assertEqual(jlc.code_from("https://www.lcsc.com/product-detail/C0603_Name_C123.html?q=9"), "C123")
        for text in ("", "C133 -dir d", "R123", "C1 C2", "C00000.bat"):
            with self.assertRaises(ValueError):
                jlc.code_from(text)

    def test_conversion_and_both_destinations_survive_cleanup(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with mock.patch.object(jlc, "upgrade", side_effect=lambda path, _: self.fixture(path)):
                rows, _, checks = jlc.prepare(folder, "C123", self.product)
            self.assertEqual(checks, [("Var", "JLC", "Var")])
            row, = rows
            self.assertEqual(row.values["resistance"], "IC-1/A")
            self.assertEqual(transfer(rows, row.sheet, self.sym, "", self.fp)[0][0], True)
            self.assertFalse(transfer(rows, row.sheet, self.sym, "", self.fp)[0][0])
            db, _ = prepare_catalog(self.root / "TestDB")
            self.assertTrue(transfer(rows, row.sheet, db, "Sensors")[0][0])
            self.assertFalse(transfer(rows, row.sheet, db, "Sensors")[0][0])
        node = SymbolLibrary(self.sym).symbols["IC-1_A"]
        self.assertEqual(one(node, "symbol")[1], "IC-1_A_0_1")
        self.assertEqual(field(node, "Footprint"), "Pads:Pkg")
        self.assertEqual(field(node, "MPN"), "IC-1/A")
        model = one(parse((self.fp / "Pkg.kicad_mod").read_text("utf8")), "model")
        self.assertTrue(Path(model[1]).is_file())
        self.assertEqual(one(model, "offset")[1][1:], ["1", "2", "3"])
        combined = combined_snapshot([(self.sym, "IC", False), (self.fp, "Pads", False)])
        self.assertEqual(list(combined.parts), [(self.sym, "IC-1_A")])
        component = combined.parts[self.sym, "IC-1_A"]
        self.assertEqual(component["footprint"], "Pads:Pkg")
        self.assertEqual(component["model_3d"], model[1])
        part, = registry_snapshot(db).parts.values()
        self.assertEqual((part["lcsc"], part["mpn"], part["maker"]), ("C123", "IC-1/A", "Maker"))
        self.assertTrue((db.parent / part["model_3d"]).is_file())

    def test_model_missing_and_existing_package(self):
        existing = self.fp / "Pkg.kicad_mod"
        existing.write_text('(footprint "Pkg" (tags "C76"))')
        with mock.patch.object(jlc, "upgrade", return_value=self.fixture(self.root, False)):
            rows, _, checks = jlc.prepare(self.root, "C123")
        self.assertEqual(checks[0][2], "Eksik")
        self.assertTrue(transfer(rows, rows[0].sheet, self.sym, "", self.fp)[0][0])
        self.assertEqual(field(SymbolLibrary(self.sym).symbols["IC-1_A"], "Footprint"), "Pads:Pkg_C123")
        self.assertFalse(one(parse((self.fp / "Pkg_C123.kicad_mod").read_text("utf8")), "model"))
        self.assertEqual(existing.read_text(), '(footprint "Pkg" (tags "C76"))')

    def test_no_files_and_wrong_component_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "C123"):
            jlc.upgrade(self.root, "C123")
        with mock.patch.object(jlc, "upgrade", return_value=self.fixture(self.root)):
            with self.assertRaisesRegex(ValueError, "eşleşmedi"):
                jlc.prepare(self.root, "C777")

    def test_install_only_after_confirmation_and_retry_if_model_server_fails(self):
        with mock.patch.object(jlc, "command", return_value=[]), mock.patch.object(jlc, "install") as install:
            with self.assertRaisesRegex(ValueError, "kurulu"):
                jlc.download("C123")
            install.assert_not_called()
        with mock.patch.object(jlc, "command", side_effect=[[], ["jlc"]]), \
                mock.patch.object(jlc, "install") as install, \
                mock.patch.object(jlc, "run", side_effect=[ValueError("modules.easyeda.com"), None]) as run, \
                mock.patch.object(jlc, "upgrade", side_effect=lambda p, _: self.fixture(p, False)):
            temp, (_, _, checks) = jlc.download("C123", install_missing=True)
            self.addCleanup(temp.cleanup)
            install.assert_called_once()
            self.assertEqual(run.call_args_list[0].args[0][-1], "STEP")
            self.assertEqual(run.call_args_list[1].args[0][-1], "-models")
            self.assertEqual(checks[0][2], "Eksik")

    def app(self, db=None, dbl=None, *, model=True):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        img = tk.PhotoImage(master=root, width=30, height=16)
        png = root.tk.call(str(img), "data", "-format", "png")
        for patch in (mock.patch.object(jlc, "command", return_value=["jlc"]), mock.patch.object(jlc, "run"),
                      mock.patch.object(jlc, "upgrade", side_effect=lambda path, _: self.fixture(path, model)),
                      mock.patch("kicad_manager.jlc_previews.render", return_value=png),
                      mock.patch("kicad_manager.jlc_previews.render_pose", return_value=png)):
            patch.start()
            self.addCleanup(patch.stop)
        return CategoryWindow(root, db, dbl, LibraryRegistry(self.root))

    def wait(self, page):
        limit = time.monotonic() + 5
        while page.timer is not None and time.monotonic() < limit:
            page.update()
            time.sleep(.01)
        self.assertIsNone(page.timer)
        self.assertFalse(page.jobs)

    def test_supplier_shortcut_and_failed_download_have_a_separate_page(self):
        app = self.app()
        tab = app.suppliers
        tab.load_photo = lambda *_: None
        app.navigate("Tedarikçi Arama")
        project = app.pages["Projeden Aktar"]
        self.assertFalse(hasattr(project, "fetch_button"))
        for source in ("mouser", "lcsc"):
            key = tab.table.insert("", "end", values=(FIELD_SUPPLIERS[source], *self.product.summary()))
            tab.products[key] = self.product
            tab.table.selection_set(key)
            tab.update()
            self.assertEqual(tab.jlc_button.instate(["disabled"]), source != "lcsc")
        tab.jlc_button.invoke()
        page = app.jlc_page
        self.wait(page)
        self.assertEqual(app.current_page, "Tedarikçi Arama")
        self.assertEqual(page.row.values["maker"], "Maker")
        self.assertFalse(project.rows)
        page.back_button.invoke()
        self.assertEqual(tab.winfo_manager(), "pack")
        with mock.patch.object(jlc, "run", side_effect=ValueError("Test hatası")):
            tab.jlc_button.invoke()
            page = app.jlc_page
            self.wait(page)
        self.assertIsNone(page.row)
        self.assertTrue(page.submit.instate(["disabled"]))
        self.assertIn("Test hatası", page.status.get())
        page.retry.invoke()
        self.wait(page)
        self.assertTrue(page.row)
        app.navigate("Projeden Aktar")
        self.assertIsNone(app.jlc_page)
        self.assertFalse(project.rows)

    def test_catalog_add_uses_current_code_and_preserves_draft_after_transfer(self):
        app = self.app(self.sym, self.sym)
        app.add_part(None)
        panel = app.editor
        form = panel.view
        form.jlc_button.invoke()
        self.assertIsNone(app.jlc_page)
        self.assertIn("LCSC", form.status.get())
        form.lcsc_entry.insert(0, "c123")
        form.fields["mpn"].set("IC-1/A")
        form.fields["maker"].set("Maker")
        form.fields["mouser"].set("USER-123")
        draft = {name: form.fields[name].get() for name in ("lcsc", "mpn", "maker", "mouser")}
        form.jlc_button.invoke()
        page = app.jlc_page
        self.assertFalse(panel.winfo_manager())
        self.assertEqual(page.winfo_manager(), "pack")
        self.wait(page)
        self.assertEqual(page.row.reference, "C123")
        self.assertEqual(page.row.values["maker"], "Maker")
        self.assertTrue(all(hasattr(tile, "image") for tile in page.tiles.values()))
        self.assertTrue(all(var.get() for var in page.selected.values()))
        self.assertEqual(page.selected_path("symbols"), self.sym)
        self.assertFalse(list(self.fp.iterdir()))
        self.assertFalse(SymbolLibrary(self.sym).symbols)
        page.checks["model_3d"].invoke()
        page.submit.invoke()
        self.wait(page)
        self.assertIn("Aktarıldı", page.status.get())
        self.assertEqual(field(SymbolLibrary(self.sym).symbols["IC-1_A"], "Footprint"), "Pads:Pkg")
        self.assertFalse(one(parse((self.fp / "Pkg.kicad_mod").read_text("utf8")), "model"))
        self.assertFalse(list((self.root / "models").rglob("*.step")))
        page.back_button.invoke()
        self.assertIsNone(app.jlc_page)
        self.assertEqual(panel.winfo_manager(), "pack")
        self.assertEqual({name: form.fields[name].get() for name in draft}, draft)
        self.assertEqual(form.selected, "IC-1_A")
        self.assertEqual(form.fields["symbol"].get(), "IC:IC-1_A")
        self.assertEqual(form.fields["footprint"].get(), "Pads:Pkg")
        self.assertEqual(form.fields["model_3d"].get(), "")
        self.assertIn("IC-1_A", form.store.records)
        with mock.patch("kicad_manager.native_part_ui.messagebox.showerror") as error:
            form.save()
            error.assert_not_called()
        part, = NativeParts(self.sym).records.values()
        self.assertEqual((part["mouser"], part["footprint"], part["resistance"]), ("USER-123", "Pads:Pkg", "IC-1/A"))

    def test_rename_imported_symbol_and_keep_custom_attributes_when_updating(self):
        app = self.app(self.sym, self.sym)
        app.add_part(None)
        form = app.editor.view
        form.fields["lcsc"].set("C123")
        form.fields["mpn"].set("IC-1/A")
        form.jlc_button.invoke()
        page = app.jlc_page
        self.wait(page)
        page.submit.invoke()
        self.wait(page)
        page.back()
        self.assertFalse(form.id_entry.instate(["readonly"]))
        form.id_entry.delete(0, "end")
        form.id_entry.insert(0, "100K %1 0805")
        form.property_editor.add_row("Tolerans", "%1")
        form.property_editor.add_row("Paket", "0805")
        with mock.patch("kicad_manager.native_part_ui.messagebox.showerror") as error:
            form.save()
            error.assert_not_called()
        name = "100K %1 0805"
        self.assertEqual(form.selected, name)
        self.assertEqual(form.fields["symbol"].get(), "IC:" + name)
        self.assertEqual(form.fields["footprint"].get(), "Pads:Pkg")
        self.assertEqual(form.fields["mpn"].get(), "IC-1/A")
        self.assertEqual(form.fields["resistance"].get(), "IC-1/A")
        self.assertIn(("Tolerans", "%1"), form.property_editor.rows())
        self.assertEqual(form.form_state(), form.clean_state)
        form.property_editor.add_row("Güç", "125 mW")
        form.jlc_button.invoke()
        page = app.jlc_page
        self.wait(page)
        with mock.patch("kicad_manager.jlc_ui.messagebox.askyesno", return_value=True):
            page.submit.invoke()
            self.wait(page)
        page.back()
        self.assertEqual(form.selected, name)
        self.assertIn(("Güç", "125 mW"), form.property_editor.rows())
        row, = registry_snapshot(self.sym).parts.values()
        self.assertEqual(row["display_name"], name)
        self.assertEqual(row["custom_properties"]["Paket"], "0805")
        self.assertEqual(row["custom_properties"]["Tolerans"], "%1")
        self.assertEqual(row["lcsc"], "C123")

    def test_name_entered_before_download_renames_the_same_part_when_saved(self):
        app = self.app(self.sym, self.sym)
        app.add_part(None)
        form = app.editor.view
        form.ipn.set("100K %1 0805")
        form.fields["lcsc"].set("C123")
        form.property_editor.add_row("Paket", "0805")
        form.jlc_button.invoke()
        page = app.jlc_page
        self.wait(page)
        page.submit.invoke()
        self.wait(page)
        page.back()
        self.assertEqual(form.selected, "IC-1_A")
        self.assertEqual(form.ipn.get(), "100K %1 0805")
        with mock.patch("kicad_manager.native_part_ui.messagebox.showerror") as error:
            form.save()
            error.assert_not_called()
        row, = registry_snapshot(self.sym).parts.values()
        self.assertEqual(row["symbol"], "IC:100K %1 0805")
        self.assertEqual(row["custom_properties"]["Paket"], "0805")

    def test_missing_step_and_database_destination(self):
        registry = LibraryRegistry(self.root)
        _, db, dbl = registry.create("Örnek")
        app = self.app(db, dbl, model=False)
        app.add_part("Genel")
        form = app.editor.view
        form.fields["lcsc"].set("https://www.lcsc.com/product-detail/Test_C123.html")
        form.jlc_button.invoke()
        page = app.jlc_page
        self.wait(page)
        self.assertTrue(page.use_catalog.get())
        self.assertEqual(page.selected_path("catalog"), db)
        self.assertFalse(page.selected["model_3d"].get())
        self.assertTrue(page.checks["model_3d"].instate(["disabled"]))
        self.assertTrue(page.align_button.instate(["disabled"]))
        page.select_button.invoke()
        self.assertFalse(page.selected["model_3d"].get())
        page.category.set("Sensör")
        page.submit.invoke()
        self.wait(page)
        self.assertIn("Aktarıldı", page.status.get())
        part, = registry_snapshot(db).parts.values()
        self.assertEqual(part["category"], "Sensör")
        self.assertTrue(part["footprint"])
        self.assertFalse(part["model_3d"])
        self.assertFalse(list(self.fp.iterdir()))
        page.back()
        self.assertEqual(form.selected, part["id"])
        self.assertEqual(form.category, "Sensör")
        self.assertEqual(form.fields["lcsc"].get(), "C123")
        self.assertEqual(form.fields["category"].get(), "Sensör")
        for key in ("symbol", "footprint", "model_3d"):
            self.assertEqual(form.fields[key].get(), part[key])

    def test_model_alignment_uses_a_draft_until_footprint_and_model_transfer(self):
        app = self.app(self.sym, self.sym)
        app.add_part(None)
        form = app.editor.view
        form.fields["lcsc"].set("C123")
        form.jlc_button.invoke()
        page = app.jlc_page
        self.wait(page)
        original = page.row.local_fp.read_bytes()
        page.align_button.invoke()
        edit = page.alignment
        self.assertIsNotNone(edit)
        self.assertFalse(page.content.winfo_manager())
        self.assertEqual(edit.pose(), (1, 2, 3, 0, 0, 0))
        edit.zero_xy()
        edit.values[2].set("0,15")
        edit.nudge(5, 90, unit=1)
        edit.apply_button.invoke()
        self.wait(page)
        pose = (0, 0, .15, 0, 0, 90)
        self.assertEqual(page.pose, pose)
        self.assertEqual(page.row.local_fp.read_bytes(), original)
        self.assertFalse(list(self.fp.iterdir()))
        page.align_button.invoke()
        page.alignment.reset()
        page.alignment.cancel()
        self.assertEqual(page.pose, pose)
        page.submit.invoke()
        self.wait(page)
        self.assertIn("Aktarıldı", page.status.get())
        self.assertEqual(page.row.local_fp.read_bytes(), original)
        page.back()
        saved = (self.fp / "Pkg.kicad_mod").read_text("utf8")
        self.assertEqual(read_pose(saved), pose)
        self.assertEqual(one(parse(saved), "model")[1], form.fields["model_3d"].get())

    def test_only_step_without_library_and_empty_selection(self):
        app = self.app()
        app.fetch_jlc(self.product)
        page = app.jlc_page
        self.wait(page)
        for check in page.checks.values():
            check.invoke()
        self.assertTrue(page.submit.instate(["disabled"]))
        page.checks["model_3d"].invoke()
        self.assertEqual(page.kinds, ())
        page.submit.invoke()
        self.wait(page)
        self.assertIn("Aktarıldı", page.status.get())
        self.assertEqual(len(list((self.root / "models").rglob("*.step"))), 1)
        self.assertFalse(list(self.fp.iterdir()))
        self.assertFalse(SymbolLibrary(self.sym).symbols)

    def test_blank_draft_gets_permanent_model_path_on_return(self):
        app = self.app(self.sym, self.sym)
        app.add_part(None)
        form = app.editor.view
        form.fields["lcsc"].set("C123")
        form.jlc_button.invoke()
        page = app.jlc_page
        self.wait(page)
        page.submit.invoke()
        self.wait(page)
        page.back()
        model = Path(form.fields["model_3d"].get())
        self.assertTrue(model.is_file())
        self.assertTrue(model.is_relative_to(self.root / "models"))
        self.assertEqual(form.fields["lcsc"].get(), "C123")
        self.assertEqual(form.fields["symbol"].get(), "IC:IC-1_A")
        self.assertEqual(form.fields["footprint"].get(), "Pads:Pkg")
        self.assertEqual(form.form_state(), form.clean_state)

    def test_database_draft_uses_the_catalog_model_path(self):
        _, db, dbl = LibraryRegistry(self.root).create("Company")
        app = self.app(db, dbl)
        app.add_part(None)
        form = app.editor.view
        form.fields["lcsc"].set("C123")
        form.fields["digikey"].set("DIGI-123")
        form.fields["display_name"].set("100K %1 0805")
        form.property_editor.add_row("Tolerans", "%1")
        form.jlc_button.invoke()
        page = app.jlc_page
        self.wait(page)
        page.submit.invoke()
        self.wait(page)
        page.back()
        saved, = registry_snapshot(db).parts.values()
        self.assertEqual(form.selected, saved["id"])
        for key in ("symbol", "footprint", "model_3d"):
            self.assertEqual(form.fields[key].get(), saved[key])
        self.assertTrue((db.parent / saved["model_3d"]).is_file())
        with mock.patch("kicad_manager.catalog_ui.messagebox.showerror") as error, \
                mock.patch("kicad_manager.catalog_ui.refresh_portable", return_value=""):
            form.save()
            error.assert_not_called()
        updated, = registry_snapshot(db).parts.values()
        self.assertEqual((updated["id"], updated["digikey"]), (saved["id"], "DIGI-123"))
        self.assertEqual(updated["display_name"], "100K %1 0805")
        self.assertEqual(updated["custom_properties"], {"Tolerans": "%1"})
        form.clear()
        form.table.selection_set(updated["id"])
        form.load_selection(None)
        self.assertEqual(form.fields["display_name"].get(), "100K %1 0805")
        self.assertEqual(form.property_editor.rows(), (("Tolerans", "%1"),))

    def test_existing_database_part_reloads_links_and_keeps_unsaved_metadata(self):
        _, db, dbl = LibraryRegistry(self.root).create("Company")
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("INSERT OR IGNORE INTO categories(name) VALUES ('Genel')")
            conn.execute("INSERT INTO resistors(id,category,lcsc,resistance,part_code,symbol,footprint,model_3d) "
                         "VALUES ('Buzzer','Genel','C123','Buzzer','','Old:Symbol','Old:Package','old.step')")
        app = self.app(db, dbl)
        app.edit_part("Genel", "Buzzer")
        form = app.editor.view
        form.fields["mouser"].set("USER-456")
        form.fields["footprint"].set("Draft:Stale")
        form.jlc_button.invoke()
        page = app.jlc_page
        self.wait(page)
        with mock.patch("kicad_manager.jlc_ui.messagebox.askyesno", return_value=True) as confirm:
            page.submit.invoke()
            self.wait(page)
            confirm.assert_called_once()
        page.back()
        stored, = registry_snapshot(db).parts.values()
        self.assertEqual(form.selected, "Buzzer")
        self.assertTrue(stored["symbol"].endswith(":IC-1_A"))
        self.assertTrue(stored["footprint"].endswith(":Pkg"))
        for key in ("symbol", "footprint", "model_3d"):
            self.assertEqual(form.fields[key].get(), stored[key])
        self.assertEqual(form.fields["mouser"].get(), "USER-456")
        with mock.patch("kicad_manager.catalog_ui.messagebox.showerror") as error, \
                mock.patch("kicad_manager.catalog_ui.refresh_portable", return_value=""):
            form.save()
            error.assert_not_called()
        saved, = registry_snapshot(db).parts.values()
        self.assertEqual((saved["id"], saved["mouser"]), ("Buzzer", "USER-456"))

    def test_jlc_replacement_requires_one_confirmation_for_both_targets(self):
        NativeParts(self.sym).save(None, "Buzzer", {"resistance": "Buzzer", "lcsc": "C391032",
                                                   "footprint": "Old:Package", "mouser": "LOCAL"})
        target = self.fp / "Pkg.kicad_mod"
        target.write_text('(footprint "Pkg" (layer "F.Cu") (tags "Buzzer C391032") (descr "old"))')
        original = self.sym.read_bytes(), target.read_bytes()
        app = self.app(self.sym, self.sym)
        app.edit_part(None, "Buzzer")
        form = app.editor.view
        form.fields["digikey"].set("LOCAL-DRAFT")
        form.fields["symbol"].set("Stale:Symbol")
        form.fields["model_3d"].set("wrong.step")
        def converted(folder, code):
            sym, fp = self.fixture(folder)
            for path in (sym, fp):
                path.write_text(path.read_text("utf8").replace("C123", code), "utf8")
            return sym, fp
        with mock.patch.object(jlc, "upgrade", side_effect=converted):
            form.jlc_button.invoke()
            page = app.jlc_page
            self.wait(page)
        with mock.patch("kicad_manager.jlc_ui.messagebox.askyesno", return_value=False) as confirm:
            page.submit.invoke()
            self.wait(page)
            confirm.assert_called_once()
            prompt = confirm.call_args.args[1]
            for text in ("C391032", "Buzzer", "Pads.pretty", "Pkg.kicad_mod"):
                self.assertIn(text, prompt)
            self.assertIn("iptal", page.status.get())
            self.assertEqual((self.sym.read_bytes(), target.read_bytes()), original)
            self.assertFalse(list((self.root / "models").rglob("*.step")))
            confirm.return_value = True
            page.submit.invoke()
            self.wait(page)
            self.assertEqual(confirm.call_count, 2)
        self.assertIn("Aktarıldı", page.status.get())
        page.back()
        self.assertEqual(form.selected, "Buzzer")
        self.assertEqual(form.fields["symbol"].get(), "IC:Buzzer")
        self.assertEqual(form.fields["digikey"].get(), "LOCAL-DRAFT")
        self.assertEqual(form.fields["footprint"].get(), "Pads:Pkg")
        self.assertEqual(form.fields["model_3d"].get(), one(parse(target.read_text("utf8")), "model")[1])
        self.assertEqual(form.fields["mouser"].get(), "LOCAL")
        self.assertEqual(list(SymbolLibrary(self.sym).symbols), ["Buzzer"])
        self.assertEqual(one(SymbolLibrary(self.sym).symbols["Buzzer"], "symbol")[1], "Buzzer_0_1")
        self.assertTrue(Path(one(parse(target.read_text("utf8")), "model")[1]).is_file())
        self.assertNotIn("old", target.read_text("utf8"))
        with mock.patch("kicad_manager.native_part_ui.messagebox.showerror") as error:
            form.save()
            error.assert_not_called()
        saved = NativeParts(self.sym).records["Buzzer"]
        self.assertEqual((saved["digikey"], saved["footprint"]), ("LOCAL-DRAFT", "Pads:Pkg"))

    def test_existing_lcsc_opens_preview_and_new_target_without_overwriting_source(self):
        NativeParts(self.sym).save(None, "Original", {"resistance": "IC", "lcsc": "C123"})
        before = self.sym.read_bytes()
        app = self.app(self.sym, self.sym)
        app.edit_part(None, "Original")
        form = app.editor.view
        self.assertEqual(form.lcsc_entry.get(), "C123")
        form.jlc_button.invoke()
        page = app.jlc_page
        self.wait(page)
        page.checks["footprint"].invoke()
        page.checks["model_3d"].invoke()
        with mock.patch("kicad_manager.libraries_ui.simpledialog.askstring", return_value="Target"):
            page.buttons["symbols"].invoke()
        target = self.sym.with_name("Target.kicad_sym")
        self.assertEqual(page.selected_path("symbols"), target)
        page.submit.invoke()
        self.wait(page)
        self.assertIn("IC-1_A", SymbolLibrary(target).symbols)
        self.assertFalse(list(self.fp.iterdir()))
        self.assertEqual(self.sym.read_bytes(), before)
        page.back()
        self.assertEqual(form.selected, "Original")
        self.assertEqual(form.fields["symbol"].get(), "Target:IC-1_A")
        self.assertEqual(form.picked_libraries["symbol"].library, target)
        self.assertEqual(self.sym.read_bytes(), before)

    def test_only_footprint_uses_final_collision_name_and_preserves_other_fields(self):
        NativeParts(self.sym).save(None, "Buzzer", {"lcsc": "C123", "footprint": "Pads:Old",
                                                   "model_3d": "custom.step"})
        (self.fp / "Pkg.kicad_mod").write_text('(footprint "Pkg" (tags "C999"))', "utf8")
        app = self.app(self.sym, self.sym)
        app.edit_part(None, "Buzzer")
        form = app.editor.view
        form.jlc_button.invoke()
        page = app.jlc_page
        self.wait(page)
        page.checks["symbol"].invoke()
        page.checks["model_3d"].invoke()
        page.submit.invoke()
        self.wait(page)
        page.back()
        self.assertEqual(form.selected, "Buzzer")
        self.assertEqual(form.fields["symbol"].get(), "IC:Buzzer")
        self.assertEqual(form.fields["footprint"].get(), "Pads:Pkg_C123")
        self.assertEqual(form.fields["model_3d"].get(), "custom.step")
        self.assertTrue((self.fp / "Pkg_C123.kicad_mod").is_file())
        self.assertEqual(NativeParts(self.sym).records["Buzzer"]["footprint"], "Pads:Old")
        with mock.patch("kicad_manager.native_part_ui.messagebox.showerror") as error:
            form.save()
            error.assert_not_called()
        self.assertEqual(NativeParts(self.sym).records["Buzzer"]["footprint"], "Pads:Pkg_C123")

    def test_same_library_different_drawing_requires_confirmation_on_save(self):
        original = self.fp / "Original.kicad_mod"
        original.write_text('(footprint "Original" (layer "F.Cu") (property "LCSC" "C123"))', "utf8")
        before = original.read_bytes()
        app = self.app(self.fp, self.fp)
        app.edit_part(None, original.name)
        form = app.editor.view
        form.jlc_button.invoke()
        page = app.jlc_page
        self.wait(page)
        page.checks["symbol"].invoke()
        page.checks["model_3d"].invoke()
        page.submit.invoke()
        self.wait(page)
        page.back()
        self.assertEqual(form.selected, original.name)
        self.assertEqual(form.fields["footprint"].get(), "Pads:Pkg")
        with mock.patch("kicad_manager.native_part_ui.messagebox.askyesno", return_value=False) as confirm, \
                mock.patch("kicad_manager.native_part_ui.messagebox.showerror") as error:
            form.save()
            confirm.assert_called_once()
            self.assertEqual(original.read_bytes(), before)
            confirm.return_value = True
            form.save()
            error.assert_not_called()
        self.assertEqual(form.selected, original.name)
        self.assertIn("Pkg C123", original.read_text("utf8"))

    def test_cancelled_overwrite_leaves_draft_and_selection_unchanged(self):
        NativeParts(self.sym).save(None, "Buzzer", {"lcsc": "C123", "footprint": "Pads:Old"})
        app = self.app(self.sym, self.sym)
        app.edit_part(None, "Buzzer")
        form = app.editor.view
        form.fields["mouser"].set("UNSAVED")
        original = form.form_state()
        form.jlc_button.invoke()
        page = app.jlc_page
        self.wait(page)
        with mock.patch("kicad_manager.jlc_ui.messagebox.askyesno", return_value=False):
            page.submit.invoke()
            self.wait(page)
        self.assertFalse(page.saved_assets)
        page.back()
        self.assertEqual(form.form_state(), original)
        self.assertEqual(form.selected, "Buzzer")

    def test_successive_transfers_to_footprint_editor_keep_both_links(self):
        app = self.app(self.fp, self.fp)
        app.add_part(None)
        form = app.editor.view
        form.fields["lcsc"].set("C123")
        form.jlc_button.invoke()
        page = app.jlc_page
        self.wait(page)
        page.checks["footprint"].invoke()
        page.checks["model_3d"].invoke()
        page.submit.invoke()
        self.wait(page)
        page.checks["symbol"].invoke()
        page.checks["footprint"].invoke()
        page.submit.invoke()
        self.wait(page)
        page.back()
        self.assertEqual(form.selected, "Pkg.kicad_mod")
        self.assertEqual(form.fields["symbol"].get(), "IC:IC-1_A")
        self.assertEqual(form.fields["footprint"].get(), "Pads:Pkg")
        with mock.patch("kicad_manager.native_part_ui.messagebox.showerror") as error:
            form.save()
            error.assert_not_called()
        saved, = NativeParts(self.fp).records.values()
        self.assertEqual((saved["symbol"], saved["lcsc"]), ("IC:IC-1_A", "C123"))

    def test_back_during_preview_releases_files_after_readers_finish(self):
        app = self.app(self.sym, self.sym)
        app.add_part(None)
        form = app.editor.view
        form.fields["lcsc"].set("C123")
        reading, resume, cleaned = Event(), Event(), Event()
        def render(row, field):
            reading.set()
            resume.wait(5)
        from kicad_manager.jlc_ui import release_download
        def release(download, jobs):
            release_download(download, jobs)
            cleaned.set()
        with mock.patch("kicad_manager.jlc_previews.render", side_effect=render), \
                mock.patch("kicad_manager.jlc_ui.release_download", side_effect=release):
            form.jlc_button.invoke()
            page = app.jlc_page
            end = time.monotonic() + 5
            while not reading.is_set() and time.monotonic() < end:
                page.update()
                time.sleep(.01)
            try:
                self.assertTrue(reading.is_set())
                source = page.row.local_fp
                page.back()
                self.assertTrue(source.is_file())
                self.assertIsNone(app.jlc_page)
                self.assertEqual(form.lcsc_entry.get(), "C123")
            finally:
                resume.set()
            self.assertTrue(cleaned.wait(5))
            self.assertFalse(source.exists())
