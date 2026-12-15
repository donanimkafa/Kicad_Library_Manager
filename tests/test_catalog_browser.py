import gc
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import tkinter as tk
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from tkinter import ttk

from kicad_manager.catalog_store import LibraryRegistry
from kicad_manager.main_window import CategoryWindow
from kicad_manager.symbol_library import SymbolLibrary


class CatalogBrowserTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(gc.collect)

    def test_open_registered_libraries_without_switching_catalog(self):
        with TemporaryDirectory() as folder:
            registry = LibraryRegistry(Path(folder))
            db, dbl = registry.open("default", creating=True)
            key = "a" * 32
            registry.state["libraries"][key] = {"name": "İkinci", "archived": False}
            other, _ = registry.open(key, creating=True)
            with closing(sqlite3.connect(other)) as conn, conn:
                for name in ("A", "B"):
                    conn.execute("INSERT INTO resistors(id,category,symbol,footprint,resistance,part_code) "
                                 "VALUES (?,?,'Device:R','','10','')", (name, name))
            root = tk.Tk()
            root.withdraw()
            try:
                main = CategoryWindow(root, db, dbl, registry)
                self.assertNotIn("Kategoriler", main.pages)
                tab = main.pages["Kütüphaneler"]
                main.navigate("Kütüphaneler")
                symbols = tab.native_root / "symbols"
                symbols.mkdir(parents=True)
                SymbolLibrary.create(symbols / "Test.kicad_sym")
                pretty = tab.native_root / "footprints" / "Test.pretty"
                pretty.mkdir(parents=True)
                (pretty / "Demo.kicad_mod").write_text('(footprint "Demo")')
                tab.refresh()
                def tables(widget):
                    for child in widget.winfo_children():
                        if isinstance(child, ttk.Treeview):
                            yield child
                        yield from tables(child)
                for iid, expected in ((key, ("A", "B")), ("symbols/Test.kicad_sym", ()),
                                      ("footprints/Test.pretty", ("Demo.kicad_mod",))):
                    tab.table.selection_set(iid)
                    tab.open_part_editor(iid)
                    self.assertFalse(any(isinstance(w, tk.Toplevel) for w in tab.winfo_children()))
                    editor = main.editor
                    self.assertIs(editor.winfo_toplevel(), root)
                    self.assertEqual(next(tables(editor)).get_children(), expected)
                    editor.close()
                self.assertEqual(registry.state["active"], "default")
            finally:
                root.update_idletasks()
                root.destroy()

    def test_double_click_activates_catalog_without_editor(self):
        with TemporaryDirectory() as folder:
            registry = LibraryRegistry(Path(folder))
            db, dbl = registry.open("default", creating=True)
            key, other, _ = registry.create("Second")
            symbols = registry.native_root / "symbols" / "Test.kicad_sym"
            symbols.parent.mkdir(parents=True)
            SymbolLibrary.create(symbols)
            pretty = registry.native_root / "footprints" / "Test.pretty"
            pretty.mkdir(parents=True)
            root = tk.Tk()
            root.withdraw()
            try:
                app = CategoryWindow(root, db, dbl, registry, show_libraries=True)
                for iid, target in (("default", db), (key, other), ("symbols/Test.kicad_sym", symbols),
                                    ("footprints/Test.pretty", pretty), ("default", db)):
                    app.navigate("Kütüphaneler")
                    tab = app.pages["Kütüphaneler"]
                    created = []
                    def build(*args, **kwargs):
                        created.append(CategoryWindow(*args, **kwargs))
                        return created[-1]
                    table = tab.table
                    index = next(i for i, row in enumerate(table.items) if row[0] == iid)
                    y = index * table.height + table.height // 2 - table.canvas.canvasy(0)
                    with patch("kicad_manager.main_window.CategoryWindow", side_effect=build):
                        table.double_click(SimpleNamespace(y=y))
                    if created:
                        app = created[0]
                    self.assertEqual(app.current_page, "Katalog")
                    self.assertEqual(app.catalog.database, target)
                    self.assertIsNone(app.editor)
                    if target in (symbols, pretty):
                        self.assertEqual(registry.remembered_native(), target)
                    else:
                        self.assertEqual(registry.state["active"], iid)
                        self.assertIsNone(registry.remembered_native())
            finally:
                root.update_idletasks()
                root.destroy()

    def test_library_rows_sort_scroll_and_activate_by_key(self):
        from kicad_manager.part_list import LibraryList
        root = tk.Tk()
        try:
            root.attributes("-alpha", 0)
            root.geometry("700x320")
            opened = []
            table = LibraryList(root, lambda key: None, lambda: opened.extend(table.selection()))
            table.pack(fill="both", expand=True)
            rows = {str(i): (f"Library {i:02}", "Katalog", "Hazır", "parts.sqlite") for i in range(60)}
            table.populate(rows, "3")
            root.update()
            table.sort_rows("name")
            table.sort_rows("name")
            root.update()
            self.assertEqual(table.selection(), ("3",))
            self.assertEqual(table.items[0][0], "59")
            self.assertGreater(table.canvas.canvasy(0), 0)
            y = table.index * table.height + table.height // 2 - table.canvas.canvasy(0)
            self.assertTrue(0 <= y < table.canvas.winfo_height())
            table.double_click(SimpleNamespace(y=y))
            self.assertEqual(opened, ["3"])
            table.move(1)
            self.assertEqual(table.selection(), ("2",))
        finally:
            root.destroy()

    def test_navigation_filters_and_edit_target(self):
        with TemporaryDirectory() as folder:
            registry = LibraryRegistry(Path(folder))
            db, dbl = registry.open("default", creating=True)
            root = tk.Tk()
            root.withdraw()
            try:
                window = CategoryWindow(root, db, dbl, registry)
                catalog = window.catalog
                self.assertIsNone(catalog.current)
                with closing(sqlite3.connect(db)) as connection, connection:
                    for ipn, category in (("IPN1", "Logic"), ("IPN2", "Passive")):
                        connection.execute("INSERT OR IGNORE INTO categories(name) VALUES (?)", (category,))
                        connection.execute(
                            "INSERT INTO resistors(id,category,symbol,footprint,resistance,part_code,mpn) "
                            "VALUES (?,?,'','','10','',?)", (ipn, category, "TEST-" + category))
                window.refresh()
                root.update()
                catalog.table.move(1)
                self.assertEqual(catalog.current, "IPN2")
                catalog.table.move(-1)
                self.assertEqual(catalog.current, "IPN1")
                catalog.query.set("test-passive")
                self.assertEqual(catalog.current, "IPN2")
                self.assertEqual(catalog.title.cget("text"), "TEST-Passive")
                catalog.open_part()
                root.update()
                self.assertFalse(any(isinstance(w, tk.Toplevel) for w in root.winfo_children()))
                self.assertIn("Passive", window.crumb.cget("text"))
                self.assertEqual(window.editor.view.selected, "IPN2")
                self.assertTrue(window.editor.close())
                self.assertEqual(catalog.query.get(), "test-passive")
                self.assertEqual(catalog.current, "IPN2")
                catalog.query.set("")
                catalog.category.set("Logic")
                catalog.filter()
                self.assertEqual(catalog.current, "IPN1")
                catalog.set_scope("Tanımlı")
                self.assertIsNone(catalog.current)
                catalog.set_scope("Kaynak eksik")
                self.assertEqual(catalog.current, "IPN1")
                for name, page in window.pages.items():
                    window.navigate(name)
                    self.assertEqual(page.winfo_manager(), "pack")
                window.navigate("Katalog")
                catalog.query.set("missing")
                self.assertIsNone(catalog.current)
                self.assertTrue(catalog.edit_button.instate(["disabled"]))
            finally:
                root.update_idletasks()
                root.destroy()
