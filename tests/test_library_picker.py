"""Embedded source selection in the current workspace and form."""

import gc
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import tkinter as tk
from unittest import TestCase, mock

from kicad_manager.catalog_store import LibraryRegistry
from kicad_manager.main_window import CategoryWindow
from kicad_manager.sexpr import ch, field, one, parse
from kicad_manager.storage_layout import create_workspace
from kicad_manager.symbol_library import SymbolLibrary


class LibraryPickerTests(TestCase):
    def setUp(self):
        self.addCleanup(gc.collect)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = create_workspace(Path(temp.name))
        self.stock = self.root / "stock"
        self.stock.mkdir()
        self.registry = LibraryRegistry(self.root)
        self.target = self.root / "symbols" / "Target.kicad_sym"
        SymbolLibrary.create(self.target)
        self.window = tk.Tk()
        self.window.withdraw()
        self.addCleanup(self.window.destroy)
        for patch in (mock.patch.dict(os.environ, KICAD_CONFIG_HOME=str(self.root),
                                     KICAD10_SYMBOL_DIR=str(self.stock), KICAD10_FOOTPRINT_DIR=str(self.stock)),
                      mock.patch("kicad_manager.geometry.HOME", self.root / "cache"),
                      mock.patch("kicad_manager.symbol_library.HOME", self.root / "cache"),
                      mock.patch("kicad_manager.native_parts.HOME", self.root / "cache"),
                      mock.patch("kicad_manager.catalog_dialogs.render_library_entry", side_effect=ValueError),
                      mock.patch("tkinter.messagebox.showerror", side_effect=AssertionError)):
            patch.start()
            self.addCleanup(patch.stop)
        self.app = CategoryWindow(self.window, self.target, self.target, self.registry)
        self.app.add_part(None)
        self.view = self.app.editor.view

    def wait(self, picker):
        limit = time.monotonic() + 5
        while picker.scan_timer and time.monotonic() < limit:
            self.window.update()
            time.sleep(.01)
        self.assertIsNone(picker.scan_timer)
        self.assertFalse(picker.scans)

    def choose(self, kind, scope):
        self.view.choose_library_entry(kind)
        picker = self.view.picker
        self.assertIs(picker.winfo_toplevel(), self.window)
        self.assertFalse(self.view.body.winfo_manager())
        self.assertFalse(self.window.grab_current())
        picker.tabs[scope].invoke()
        self.wait(picker)
        return picker

    @staticmethod
    def symbols(path, body):
        path.write_text('(kicad_symbol_lib (version 20251024) ' + body + ')', "utf8")

    def test_all_results_accessible_then_filter_and_cancel(self):
        self.symbols(self.stock / "Demo.kicad_sym",
                     "".join(f'(symbol "S{i:05d}")' for i in range(22784)))
        self.view.fields["mpn"].set("unsaved")
        picker = self.choose("symbol", "Global")
        self.assertEqual(picker.listing.size(), 22784)
        self.assertEqual(picker.listing.get("end"), "Demo:S22783")
        picker.listing.selection_clear(0, "end")
        picker.listing.selection_set("end")
        picker.listing.see("end")
        picker.ok()
        self.assertEqual(self.view.fields["symbol"].get(), "Demo:S22783")
        self.assertEqual(self.view.fields["mpn"].get(), "unsaved")
        self.assertEqual(self.view.body.winfo_manager(), "pack")
        picker = self.choose("symbol", "Global")
        picker.query.set("Demo S220")
        self.assertEqual(picker.listing.size(), 100)
        picker.query.set("absent")
        self.assertTrue(picker.confirm.instate(["disabled"]))
        picker.cancel()
        self.assertEqual(self.view.fields["symbol"].get(), "Demo:S22783")

    def test_equal_aliases_use_exact_selected_source_for_copy(self):
        self.symbols(self.stock / "Shared.kicad_sym", '(symbol "IC" (property "Origin" "global"))')
        self.symbols(self.root / "symbols" / "Shared.kicad_sym", '(symbol "IC" (property "Origin" "local"))')
        for scope, expected in (("Global", "global"), ("Yerel", "local")):
            self.view.clear()
            self.view.ipn.set(expected)
            picker = self.choose("symbol", scope)
            picker.query.set("Shared:IC")
            self.assertEqual(picker.listing.size(), 1)
            picker.confirm.invoke()
            self.view.save()
            self.assertEqual(field(SymbolLibrary(self.target).symbols[expected], "Origin"), expected)

    def test_local_footprint_sets_model_and_uses_exact_physical_preview(self):
        model = self.root / "models" / "Buzzer.step"
        model.write_bytes(b"model")
        lib = self.root / "footprints" / "Buzzer.pretty"
        lib.mkdir()
        (lib / "Top.kicad_mod").write_text('(footprint "Top" (model "${KIPRJMOD}/models/Buzzer.step"))')
        (self.root / "footprints" / "Second.pretty").mkdir()
        (self.root / "footprints" / "Second.pretty" / "B.kicad_mod").write_text('(footprint "B")')
        picker = self.choose("footprint", "Yerel")
        self.assertEqual(picker.listing.size(), 2)
        picker.group.set("Buzzer")
        picker.refresh()
        self.assertEqual(picker.listing.size(), 1)
        with mock.patch("kicad_manager.catalog_dialogs.render_library_entry", side_effect=ValueError) as render:
            limit = time.monotonic() + 3
            while picker.preview_timer and time.monotonic() < limit:
                self.window.update()
                time.sleep(.02)
            render.assert_called_with(lib.parent, "Buzzer:Top", "footprint", catalog=True)
        picker.ok()
        self.assertEqual(self.view.fields["footprint"].get(), "Buzzer:Top")
        self.assertEqual(Path(self.view.fields["model_3d"].get()), model)
        self.view.fields["model_3d"].set("manual.step")
        picker = self.choose("footprint", "Yerel")
        picker.query.set("Second")
        picker.confirm.invoke()
        self.assertEqual(self.view.fields["model_3d"].get(), "manual.step")

    def test_refresh_and_confirm_existing_symbol_drawing(self):
        self.view.ipn.set("Original")
        self.view.save()
        before = self.target.read_bytes()
        picker = self.choose("symbol", "Yerel")
        self.symbols(self.root / "symbols" / "Extra.kicad_sym",
                     '(symbol "Another" (symbol "Another_1_1" (circle (center 0 0) (radius 1))))')
        picker.reload_button.invoke()
        self.wait(picker)
        picker.query.set("Extra")
        picker.confirm.invoke()
        with mock.patch("tkinter.messagebox.askyesno", side_effect=[False, True]):
            self.view.save()
            self.assertEqual(self.target.read_bytes(), before)
            self.view.save()
        original = SymbolLibrary(self.target).symbols["Original"]
        self.assertEqual(one(original, "symbol")[1], "Original_1_1")
        self.assertTrue(one(one(original, "symbol"), "circle"))
        self.assertEqual(self.view.selected, "Original")

    def test_footprint_copy_preserves_both_step_files_and_offsets(self):
        dest = self.root / "footprints" / "Target.pretty"
        dest.mkdir()
        source = self.stock / "Source.pretty"
        source.mkdir()
        for stem in ("A", "B"):
            (source / f"{stem}.step").write_bytes(stem.encode())
        (source / "Switch.kicad_mod").write_text(
            '(footprint "Switch" (layer "F.Cu") (model "A.step") (model "B.step" (offset (xyz 1 2 3))))')
        self.view = self.app.show_editor(dest, dest).view
        self.view.ipn.set("LocalSwitch")
        picker = self.choose("footprint", "Global")
        picker.confirm.invoke()
        self.assertEqual(self.view.extra_models[0].get(), "B.step")
        self.view.save()
        models = ch(parse((dest / "LocalSwitch.kicad_mod").read_text("utf8")), "model")
        self.assertEqual(len(models), 2)
        for node in models:
            self.assertTrue(Path(node[1]).is_relative_to(self.root / "models"))
            self.assertTrue(Path(node[1]).is_file())
        self.assertEqual(one(models[1], "offset")[1][1:], ["1", "2", "3"])
