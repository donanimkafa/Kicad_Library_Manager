from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from tkinter import ttk
from unittest import TestCase, mock

from kicad_manager.catalog_store import LibraryRegistry
from kicad_manager.main_window import CategoryWindow
from kicad_manager.storage_layout import create_workspace
from kicad_manager.symbol_library import SymbolLibrary


class SupplierLayoutTests(TestCase):
    def test_lcsc_and_jlc_action_share_supplier_tab_in_all_editors(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = create_workspace(Path(tmp.name))
        registry = LibraryRegistry(folder)
        _, db, dbl = registry.create("Catalog")
        sym = folder / "symbols" / "Local.kicad_sym"
        SymbolLibrary.create(sym)
        fp = folder / "footprints" / "Local.pretty"
        fp.mkdir()
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.attributes("-alpha", 0)
        app = CategoryWindow(root, db, dbl, registry)
        with mock.patch.object(app, "fetch_jlc") as preview:
            for path, link in ((db, dbl), (sym, sym), (fp, fp)):
                with self.subTest(path=path):
                    editor = app.show_editor(path, link)
                    form = editor.view
                    tab = form.lcsc_entry.master
                    self.assertEqual(tab.master.tab(tab, "text"), "Tedarikçiler")
                    self.assertIs(form.jlc_button.master, tab)
                    entries = [w for w in tab.winfo_children() if isinstance(w, ttk.Entry)]
                    self.assertEqual([str(w["textvariable"]) for w in entries],
                                     [str(form.fields[k]) for k in ("lcsc", "mouser", "digikey")])
                    tab.master.select(tab)
                    for size in ("880x520", "1480x880"):
                        root.geometry(size)
                        root.update()
                        for widget in (*entries, form.jlc_button):
                            self.assertTrue(widget.winfo_ismapped())
                            self.assertLessEqual(widget.winfo_x() + widget.winfo_width(), tab.winfo_width())
                    form.lcsc_entry.insert(0, "C391032")
                    form.jlc_button.invoke()
                    self.assertEqual(preview.call_args.args[0].code, "C391032")
                    preview.reset_mock()
                    form.clear()
                    editor.close()
