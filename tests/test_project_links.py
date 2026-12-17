from pathlib import Path
import os
import shutil
import tempfile
import tkinter as tk
from unittest import TestCase, mock

from kicad_manager.catalog_store import LibraryRegistry
from kicad_manager.libraries_ui import LibrariesTab
from kicad_manager.library_tables import expand, global_paths
from kicad_manager.project_links import clipboard_tables, connect_project, global_editor_rows
from kicad_manager.sexpr import ch, one, parse, v
from kicad_manager.storage_layout import create_workspace


class ProjectLinks(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.cfg = self.root / "config"
        for patch in (mock.patch.dict(os.environ, KICAD_CONFIG_HOME=str(self.cfg)),
                      mock.patch("kicad_manager.project_links.HOME", self.root / "backup")):
            patch.start()
            self.addCleanup(patch.stop)
        self.workspace = create_workspace(self.root / "Library")
        self.sym = self.workspace / "symbols" / "Chip.kicad_sym"
        self.sym.write_text('(kicad_symbol_lib (symbol "S" (property "Footprint" "Pkg:F")))', "utf8")
        self.model = self.workspace / "models" / "Test.step"
        self.model.write_bytes(b"step")
        self.fp = self.workspace / "footprints" / "Pkg.pretty" / "F.kicad_mod"
        self.fp.parent.mkdir()
        self.fp.write_text(f'(footprint "F" (model "{self.model.as_posix()}"))', "utf8")
        self.folder = self.root / "Proje İlk"
        self.folder.mkdir()
        self.project = self.folder / "Demo.kicad_pro"
        self.project.write_text("{}")
        self.table = self.folder / "sym-lib-table"

    def test_moved_project_and_no_global_change(self):
        self.table.write_text('(sym_lib_table\n; kept\n(lib (name "Other") (uri "other")))', "utf8")
        before = self.fp.read_bytes()
        rows, external = connect_project(self.project, self.sym, self.workspace)
        self.assertEqual(external, [])
        self.assertEqual(len(rows), 2)
        self.assertIn("; kept", self.table.read_text("utf8"))
        self.assertEqual(self.fp.read_bytes(), before)
        self.assertEqual(connect_project(self.project, self.sym, self.workspace), ([], []))
        moved = self.root / "Taşındı"
        shutil.copytree(self.folder, moved)
        env = {"KIPRJMOD": str(moved)}
        for kind in ("sym", "fp"):
            doc = parse((moved / (kind + "-lib-table")).read_text("utf8"))
            row, = [r for r in ch(doc, "lib") if v(r, "name") != "Other"]
            uri = v(row, "uri")
            self.assertTrue(uri.startswith("${KIPRJMOD}/KiCad_Libs/"))
            lib = expand(uri, env, moved)
            self.assertTrue(lib.exists())
            if kind == "fp":
                model = v(parse((lib / self.fp.name).read_text("utf8")), "model")
                self.assertTrue(model.startswith("${KIPRJMOD}/"))
                self.assertEqual(expand(model, env, moved).read_bytes(), b"step")
        self.assertFalse(self.cfg.exists())

    def test_conflicts_preserve_existing_files(self):
        existing = '(fp_lib_table (lib (name "Pkg") (type "KiCad") (uri "elsewhere.pretty")))'
        path = self.folder / "fp-lib-table"
        path.write_text(existing)
        with self.assertRaisesRegex(ValueError, "başka"):
            connect_project(self.project, self.sym, self.workspace)
        self.assertFalse(self.table.exists())
        self.assertFalse((self.folder / "KiCad_Libs").exists())
        self.assertEqual(path.read_text(), existing)
        path.unlink()
        connect_project(self.project, self.sym, self.workspace)
        local = self.folder / "KiCad_Libs" / "symbols" / self.sym.name
        local.write_bytes(b"local change")
        with self.assertRaisesRegex(ValueError, "farklı"):
            connect_project(self.project, self.sym, self.workspace)
        self.assertEqual(local.read_bytes(), b"local change")

    def test_existing_absolute_uri_and_disabled(self):
        local = self.folder / "KiCad_Libs" / "symbols" / self.sym.name
        self.table.write_text(f'(sym_lib_table (lib (name "Chip") (type "KiCad") '
                              f'(uri "{local.as_posix()}") (disabled) (descr "test")))', "utf8")
        connect_project(self.project, self.sym, self.workspace)
        row, = ch(parse(self.table.read_text("utf8")), "lib")
        self.assertFalse(one(row, "disabled"))
        self.assertEqual(v(row, "descr"), "test")
        self.assertEqual(v(row, "uri"), "${KIPRJMOD}/KiCad_Libs/symbols/Chip.kicad_sym")

    def test_clipboard_has_only_new_rows_and_leaves_tables_alone(self):
        rows, _ = connect_project(self.project, self.sym, self.workspace, write_tables=False)
        self.assertFalse(self.table.exists())
        tables = clipboard_tables(rows)
        for kind in ("sym", "fp"):
            doc = parse(tables[kind])
            self.assertEqual(doc[0], kind + "_lib_table")
            self.assertEqual(len(ch(doc, "lib")), 1)
            self.assertIn("${KIPRJMOD}", tables[kind])
        self.table.write_text(tables["sym"], "utf8")
        rows, _ = connect_project(self.project, self.sym, self.workspace, write_tables=False)
        self.assertEqual(set(clipboard_tables(rows)), {"fp"})
        self.assertFalse((self.folder / "fp-lib-table").exists())

    def test_missing_config_and_native_recopy(self):
        directory = self.cfg / "10.0"
        directory.mkdir(parents=True)
        table = directory / "sym-lib-table"
        original = ('(sym_lib_table (lib (name "DB") (type "Table") (uri "${KPY_CFG_MISSING}/sym-lib-table"))'
                    f' (lib (name "Existing") (type "KiCad") (uri "{self.sym.as_posix()}")))')
        table.write_text(original, "utf8")
        paths, notes = global_paths()
        self.assertIn(self.sym, paths)
        self.assertIn("KiCad yol değişkeni eksik", notes[0])
        rows = global_editor_rows(self.sym, repeat_native=True)
        self.assertEqual(rows, [("sym", "Existing", "KiCad", self.sym.as_posix())])
        self.assertEqual(table.read_text("utf8"), original)

    def test_open_editor_global_and_project_controls(self):
        window = tk.Tk()
        window.withdraw()
        self.addCleanup(window.destroy)
        registry = LibraryRegistry(self.workspace)
        key, db, dbl = registry.create("Base")
        tab = LibrariesTab(window, registry, mock.Mock())
        tab.editor_mode.set(True)
        native = "symbols/Chip.kicad_sym"
        tab.table.selection_set(native)
        self.assertFalse(tab.project_button.instate(["disabled"]))
        with mock.patch.object(tab, "clipboard_clear"), mock.patch.object(tab, "clipboard_append") as copy, \
                mock.patch("kicad_manager.libraries_ui.filedialog.askopenfilename", return_value=str(self.project)), \
                mock.patch("kicad_manager.libraries_ui.messagebox.showerror", side_effect=AssertionError):
            tab.add_to_project()
            self.assertIn("${KIPRJMOD}", copy.call_args.args[0])
            tab.link_global(native)
            self.assertIn(self.sym.as_posix(), copy.call_args.args[0])
            tab.table.selection_set(key)
            self.assertTrue(tab.project_button.instate(["disabled"]))
            tab.setup_portable()
            db_table = copy.call_args.args[0]
            self.assertIn(dbl.as_posix(), db_table)
        self.assertFalse(self.table.exists())
        self.assertFalse(self.cfg.exists())
        cfg = self.cfg / "10.0"
        cfg.mkdir(parents=True)
        (cfg / "sym-lib-table").write_text(db_table, "utf8")
        self.assertIn(db, global_paths()[0])
        self.assertEqual(global_editor_rows(dbl, db), [])
