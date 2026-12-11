from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import tkinter as tk
import unittest

from kicad_manager.catalog_store import LibraryRegistry
from kicad_manager.main_window import CategoryWindow


class CatalogBrowserTests(unittest.TestCase):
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
                editor, = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
                self.assertIn("Passive", editor.title())
                root.tk.call(editor.protocol("WM_DELETE_WINDOW"))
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
                root.destroy()
