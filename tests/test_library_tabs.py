"""Library tab filtering and target selection on a temporary workspace."""
import gc
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from unittest import TestCase, mock

from kicad_manager.catalog_store import LibraryRegistry
from kicad_manager.libraries_ui import LibrariesTab
from kicad_manager.storage_layout import create_workspace
from kicad_manager.symbol_library import SymbolLibrary


class LibraryTabsTests(TestCase):
    def setUp(self):
        self.addCleanup(gc.collect)
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        workspace = create_workspace(Path(tmp.name))
        self.symbol = workspace / "symbols" / "Ortak.kicad_sym"
        SymbolLibrary.create(self.symbol)
        self.fp = workspace / "footprints" / "Ortak.pretty"
        self.fp.mkdir()
        self.registry = LibraryRegistry(workspace)
        self.registry.open("default", creating=True)
        self.archived, _, _ = self.registry.create("Arşiv")
        self.registry.state["libraries"][self.archived]["archived"] = True
        window = tk.Tk()
        window.withdraw()
        self.addCleanup(window.destroy)
        paths = mock.patch("kicad_manager.libraries_ui.global_paths", return_value=({self.fp}, []))
        paths.start()
        self.addCleanup(paths.stop)
        self.activate = mock.Mock()
        self.tab = LibrariesTab(window, self.registry, self.activate, native_target=self.symbol)

    def test_tabs_keep_distinct_libraries_with_the_same_name(self):
        tab = self.tab
        self.assertEqual(len(tab.table.rows), 4)
        self.assertEqual([b.cget("text").split()[-1] for b in tab.kind_tabs.values()], ["4", "1", "1", "2"])
        tab.kind_tabs["Şematik"].invoke()
        self.assertEqual(list(tab.table.rows), ["symbols/Ortak.kicad_sym"])
        self.assertEqual(tab.selected_native(), self.symbol)
        tab.kind_tabs["Footprint"].invoke()
        self.assertEqual(list(tab.table.rows), ["footprints/Ortak.pretty"])
        self.assertEqual(tab.table.linked, {"footprints/Ortak.pretty"})
        tab.use(open_catalog=True)
        self.activate.assert_called_once_with(self.fp, self.fp)
        tab.kind_tabs["Katalog"].invoke()
        self.assertIn("Database Lib", tab.kind_tabs["Katalog"].cget("text"))
        self.assertEqual(set(tab.table.rows), {"default", self.archived})
        self.assertTrue(tab.project_button.instate(["disabled"]))
        tab.kind_tabs[""].invoke()
        self.assertEqual(len(tab.table.rows), 4)

    def test_filters_and_empty_selection_follow_tab(self):
        tab = self.tab
        tab.query.set("Ortak")
        tab.kind_tabs["Katalog"].invoke()
        self.assertFalse(tab.table.selection())
        self.assertTrue(tab.activate_button.instate(["disabled"]))
        self.assertTrue(tab.kind_tabs["Katalog"].cget("text").endswith("0"))
        self.assertTrue(tab.kind_tabs["Footprint"].cget("text").endswith("1"))
        tab.reset_button.invoke()
        self.assertEqual(tab.kind.get(), "Katalog")
        self.assertEqual(len(tab.table.rows), 2)
        tab.state_filter.set("Arşivde")
        tab.filter_rows()
        self.assertEqual(tab.table.selection(), (self.archived,))
        self.assertTrue(tab.activate_button.instate(["disabled"]))
        tab.move_tab(-1)
        self.assertEqual(tab.kind.get(), "Footprint")
        self.assertFalse(tab.table.selection())
        tab.clear_search()
        self.assertEqual(tab.selected_native(), self.fp)

    def test_create_selects_matching_tab_and_refreshes_counts(self):
        tab = self.tab
        tab.kind_tabs["Katalog"].invoke()
        tab.query.set("Arşiv")
        with mock.patch("kicad_manager.libraries_ui.simpledialog.askstring", return_value="Yeni"):
            for kind, label in (("symbols", "Şematik"), ("footprints", "Footprint")):
                path = tab.create_native(kind, activate=False)
                self.assertEqual(tab.kind.get(), label)
                self.assertEqual(tab.selected_native(), path)
                self.assertEqual(len(tab.table.rows), 2)
        with mock.patch("kicad_manager.libraries_ui.NewLibraryDialog") as dialog:
            dialog.return_value.result = "Yeni katalog"
            db = tab.create(activate=False)
        self.assertEqual(tab.kind.get(), "Katalog")
        self.assertEqual(self.registry.folder(tab.selected()), db.parent)
        self.assertEqual(len(tab.table.rows), 3)
        self.assertTrue(tab.kind_tabs[""].cget("text").endswith("7"))
        self.activate.assert_not_called()
