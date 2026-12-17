import gc
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
from unittest import TestCase, mock
from zipfile import ZipFile
import json
import sqlite3
import tkinter as tk

from kicad_manager import catalog_ui, previews
from kicad_manager.archives import package_native
from kicad_manager.catalog_browser import combined_snapshot
from kicad_manager.catalog_data import registry_snapshot
from kicad_manager.catalog_records import merge_technical
from kicad_manager.catalog_store import LibraryRegistry, openbase, prepare_catalog
from kicad_manager.kicad_assets import footprint_model
from kicad_manager.libraries_ui import LibrariesTab
from kicad_manager.main_window import CategoryWindow
from kicad_manager.native_parts import NativeParts
from kicad_manager.native_part_ui import NativePartWindow
from kicad_manager.portable import package_catalog
from kicad_manager.sexpr import prop
from kicad_manager.storage_layout import WORKSPACE_MARKER


class LibraryWorkflows(TestCase):
    def setUp(self):
        self.addCleanup(gc.collect)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.symbol = self.root / "symbols" / "Local.kicad_sym"
        self.symbol.parent.mkdir()
        self.fp = self.root / "footprints" / "Pkg.pretty" / "F.kicad_mod"
        self.fp.parent.mkdir(parents=True)
        self.models = self.root / "models"
        self.models.mkdir()
        for module in ("symbol_library", "native_parts"):
            patcher = mock.patch(f"kicad_manager.{module}.HOME", self.root / "backups")
            patcher.start()
            self.addCleanup(patcher.stop)

    def write_symbols(self, body):
        self.symbol.write_text('(kicad_symbol_lib (version 20251024) ' + body + ')', encoding='utf8')

    def workspace(self):
        (self.root / WORKSPACE_MARKER).touch()
        registry = LibraryRegistry(self.root)
        registry.state = {"active": None, "libraries": {}}
        registry.create("Base")
        return registry

    def test_global_dot(self):
        self.write_symbols('(symbol "Example")')
        with mock.patch.dict("os.environ", KICAD_CONFIG_HOME=str(self.root)), \
                mock.patch("kicad_manager.libraries_ui.HOME", self.root), \
                mock.patch("kicad_manager.libraries_ui.messagebox.showerror", side_effect=AssertionError):
            tab = LibrariesTab(self.window(), self.workspace(), mock.Mock())
            key = "symbols/Local.kicad_sym"
            idx = next(i for i, row in enumerate(tab.table.items) if row[0] == key)
            self.assertNotIn(key, tab.table.linked)
            tab.table.click(SimpleNamespace(x=66, y=idx * tab.table.height + tab.table.height // 2))
            self.assertIn(key, tab.table.linked)
            table = self.root / "10.0" / "sym-lib-table"
            original = table.read_text("utf8")
            tab.link_global(key)
            self.assertEqual(original, table.read_text("utf8"))
            table.write_text(original.replace("(lib ", "(lib (disabled) "), "utf8")
            tab.refresh_links()
            self.assertNotIn(key, tab.table.linked)
            tab.link_global(key)
            self.assertIn(key, tab.table.linked)
            tab.link_global("footprints/Pkg.pretty")
            self.assertIn("footprints/Pkg.pretty", tab.table.linked)
            catalog = next(iter(tab.registry.state["libraries"]))
            with mock.patch("kicad_manager.portable.HOME", self.root), \
                    mock.patch("kicad_manager.catalog_paths.HOME", self.root):
                tab.link_global(catalog)
                self.assertIn(catalog, tab.table.linked)

    def test_simultaneous_catalog_creation_keeps_both_registrations(self):
        self.workspace()
        ready = Barrier(2)
        def create(name):
            session = LibraryRegistry(self.root)
            ready.wait(timeout=10)
            return session.create(name)
        with ThreadPoolExecutor(max_workers=2) as pool:
            created = list(pool.map(create, ("A", "B")))
        registry = LibraryRegistry(self.root)
        self.assertEqual({e["name"] for e in registry.state["libraries"].values()}, {"Base", "A", "B"})
        for key, db, dbl in created:
            self.assertEqual(registry.open(key), (db, dbl))

    def window(self):
        window = tk.Tk()
        window.withdraw()
        self.addCleanup(window.destroy)
        return window

    def test_failed_startup_keeps_folder_picker_for_retry(self):
        from kicad_manager import app

        window = self.window()
        (self.root / WORKSPACE_MARKER).touch()
        actions = []

        def fail(*args, **kwargs):
            tk.Frame(window).pack()
            raise ValueError("invalid catalog")

        with mock.patch.object(app, "HOME", self.root), \
             mock.patch.object(app, "DEFAULT_WORKSPACE", self.root), \
             mock.patch.object(app, "suggestions", return_value=[]), \
             mock.patch.object(app.tk, "Tk", return_value=window), \
             mock.patch.object(window, "mainloop"), \
             mock.patch.object(app, "button", side_effect=lambda parent, label, action, **kw: actions.append(action)), \
             mock.patch.object(app.mb, "showerror") as error, \
             mock.patch("kicad_manager.main_window.CategoryWindow", side_effect=fail) as view:
            app.launch()
            picker = window.winfo_children()
            actions[-1]()
            error.assert_called_once()
            self.assertEqual(window.winfo_children(), picker)
            view.side_effect = None
            actions[-1]()
            self.assertEqual(view.call_count, 2)
            self.assertFalse(any(widget.winfo_exists() for widget in picker))

    def test_invalid_native_selection_keeps_screen_and_saved_preference(self):
        registry = self.workspace()
        self.write_symbols('(symbol "Working")')
        pref = self.root / ".kpm-active-library"
        pref.write_text("symbols/Local.kicad_sym")
        bad = self.symbol.with_name("Broken.kicad_sym")
        bad.write_text("(kicad_symbol_lib (symbol")
        window = self.window()
        app = CategoryWindow(window, self.symbol, self.symbol, registry)
        tab = app.pages["Kütüphaneler"]
        tab.table.selection_set("symbols/Broken.kicad_sym")
        tab.use()
        self.assertTrue(app.body.winfo_exists())
        self.assertIn("Working", app.catalog.snap.parts)
        self.assertIn("açılamadı", tab.status.get())
        self.assertEqual(pref.read_text(), "symbols/Local.kicad_sym")
        app.body.destroy()
        pref.write_text("symbols/Broken.kicad_sym")
        with mock.patch("kicad_manager.catalog_store.HOME", self.root):
            recovery = CategoryWindow(window, *openbase(self.root))
        self.assertIsNone(recovery.database)
        tab = recovery.pages["Kütüphaneler"]
        self.assertIn("Broken.kicad_sym", tab.status.get())
        tab.table.selection_set("default")
        tab.use()
        self.assertTrue((registry.folder("default") / "parts.sqlite").exists())
        self.assertFalse(pref.exists())

    def test_workspace_reopens_native_with_moved_sqlite(self):
        registry = self.workspace()
        self.write_symbols('(symbol "Working")')
        db = registry.folder("default") / "parts.sqlite"
        db.rename(db.with_suffix(".moved"))
        (self.root / ".kpm-active-library").write_text("symbols/Local.kicad_sym")
        with mock.patch("kicad_manager.catalog_store.HOME", self.root):
            app = CategoryWindow(self.window(), *openbase(self.root))
        self.assertEqual(app.database, self.symbol)
        self.assertIn("Working", app.catalog.snap.parts)
        self.assertFalse(db.exists())

    def test_active_label_tracks_open_window_after_other_session_switches(self):
        registry = self.workspace()
        other_key, other_db, _ = registry.create("Other")
        app = CategoryWindow(self.window(), *registry.open("default"), registry)
        tab = app.pages["Kütüphaneler"]
        second = LibraryRegistry(self.root)
        second.state["active"] = other_key
        second.save()
        with mock.patch("kicad_manager.libraries_ui.NewLibraryDialog", return_value=SimpleNamespace(result="Third")):
            tab.create()
        self.assertEqual(tab.table.item("default", "values")[2], "Aktif")
        self.assertEqual(tab.table.item(other_key, "values")[2], "Hazır")
        tab.table.selection_set(other_key)
        tab.show_paths()
        self.assertFalse(tab.activate_button.instate(["disabled"]))
        with mock.patch.object(tab, "activate") as switch:
            tab.use()
            self.assertEqual(switch.call_args.args[0], other_db)

    def test_duplicate_keeps_intentionally_empty_fields(self):
        self.fp.write_text('(footprint "F" (property "MPN" "OLD") (descr "original") '
                           '(model "old.step") (pad "1" smd rect))')
        window = self.window()
        view = NativePartWindow(window, self.fp.parent, window.destroy)
        view.table.selection_set(self.fp.name)
        view.load_selection(None)
        view.duplicate()
        view.ipn.set("Copy")
        for field in ("description", "model_3d", "mpn"):
            view.fields[field].set("")
        view.save()
        records = NativeParts(self.fp.parent).records
        self.assertEqual(records[self.fp.name]["mpn"], "OLD")
        for field in ("description", "model_3d", "mpn"):
            self.assertEqual(records["Copy.kicad_mod"][field], "")
        self.assertIn('(pad "1"', self.fp.with_name("Copy.kicad_mod").read_text())

    def test_zip_uses_owner_for_relative_models_and_root_for_explicit_variables(self):
        (self.root / "body.step").write_bytes(b"root")
        (self.fp.parent / "body.step").write_bytes(b"footprint")
        self.fp.write_text('(footprint "F" (model "body.step") (model "${KPM_LIBRARY_ROOT}/body.step"))')
        output = self.root / "models.zip"
        package_native(self.fp.parent, self.root, output)
        with ZipFile(output) as archive:
            self.assertEqual(archive.read("footprints/Pkg.pretty/body.step"), b"footprint")
            self.assertEqual(archive.read("body.step"), b"root")
            self.assertIn(b'(model "${KPM_LIBRARY_ROOT}/footprints/Pkg.pretty/body.step")',
                          archive.read("footprints/Pkg.pretty/F.kicad_mod"))

    def test_source_footprint_copy_collects_relative_models_atomically(self):
        other = self.fp.parent.with_name("Other.pretty")
        other.mkdir()
        (other / "A.kicad_mod").write_text('(footprint "A" (model "a.step") (model "b.step"))')
        (other / "a.step").write_bytes(b"A")
        store = NativeParts(self.fp.parent)
        with self.assertRaisesRegex(ValueError, "b.step"):
            store.save(None, "Copy", {"footprint": "Other:A"})
        self.assertFalse((self.fp.parent / "Copy.kicad_mod").exists())
        self.assertFalse(list(self.models.iterdir()))
        (other / "b.step").write_bytes(b"B")
        store.save(None, "Copy", {"footprint": "Other:A"})
        other.rename(other.with_name("Moved.pretty"))
        self.assertEqual(store.missing_models(), [])
        self.assertEqual({p.read_bytes() for p in self.models.rglob("*.step")}, {b"A", b"B"})

    def test_native_delete_requires_visible_selection(self):
        self.fp.write_text('(footprint "F")')
        view = NativePartWindow(self.window(), self.fp.parent, lambda: None)
        view.table.selection_set(self.fp.name)
        view.load_selection(None)
        view.search.set("no match")
        with mock.patch.object(catalog_ui.messagebox, "askyesno", return_value=True) as confirm:
            view.delete_part()
            confirm.assert_not_called()
            self.assertTrue(self.fp.exists())
            view.search.set("")
            view.table.selection_set(self.fp.name)
            view.delete_part()
            self.assertFalse(self.fp.exists())

    def test_native_audit_checks_all_model_links(self):
        self.fp.write_text('(footprint "F" (model "valid.step") (model "missing.step"))')
        (self.fp.parent / "valid.step").touch()
        registry = self.workspace()
        tab = LibrariesTab(self.window(), registry, mock.Mock())
        tab.table.selection_set("footprints/Pkg.pretty")
        with mock.patch("kicad_manager.libraries_ui.noteview") as note:
            tab.audit()
        report = note.call_args.args[-1]
        self.assertIn("F.kicad_mod · 3B model bulunamadı: missing.step", report)
        self.assertNotIn("valid.step", report)

    def test_newer_symbol_rejected_when_used_as_template(self):
        self.write_symbols('(symbol "S")')
        target = self.symbol.with_name("Old.kicad_sym")
        target.write_text('(kicad_symbol_lib (version 20231120))')
        original = target.read_bytes()
        with self.assertRaisesRegex(ValueError, "daha yeni"):
            NativeParts(target).save(None, "Copy", {"symbol": "Local:S"})
        self.assertEqual(target.read_bytes(), original)

    def test_archived_audit_cannot_open_editor(self):
        from kicad_manager.catalog_dialogs import CatalogAuditDialog
        registry = self.workspace()
        key, db, dbl = registry.create("Archive")
        registry.state["libraries"][key]["archived"] = True
        tab = LibrariesTab(self.window(), registry, mock.Mock())
        tab.table.selection_set(key)
        with mock.patch("kicad_manager.libraries_ui.CatalogAuditDialog") as dialog:
            tab.audit()
        dialog.assert_called_once_with(tab, db, dbl, read_only=True)
        with mock.patch("kicad_manager.catalog_dialogs.prepare_catalog") as prepare:
            CatalogAuditDialog.edit_part(SimpleNamespace(read_only=True))
            prepare.assert_not_called()

    def test_import_relative_models_survives_source_removal_and_packaging(self):
        source = self.root / "source.pretty"
        source.mkdir()
        incoming = source / "Imported.kicad_mod"
        incoming.write_text('(footprint "Imported" (model "case.step") (model "alt/case.step") '
                            '(model "${KICAD10_3DMODEL_DIR}/standard.step"))')
        (source / "alt").mkdir()
        (source / "case.step").write_bytes(b"one")
        store = NativeParts(self.fp.parent)
        with self.assertRaisesRegex(ValueError, "case.step"):
            store.import_footprint(incoming)
        self.assertFalse((self.fp.parent / incoming.name).exists())
        self.assertEqual(list(self.models.iterdir()), [])
        (source / "alt/case.step").write_bytes(b"two")
        view = NativePartWindow(self.window(), self.fp.parent, lambda: None)
        with mock.patch("kicad_manager.native_part_ui.filedialog.askopenfilename", return_value=str(incoming)):
            view.import_native()
        source.rename(self.root / "moved")
        self.assertEqual(view.selected, incoming.name)
        self.assertEqual(Path(view.fields["model_3d"].get()).read_bytes(), b"one")
        output = self.root / "import.zip"
        package_native(self.fp.parent, self.root, output)
        with ZipFile(output) as archive:
            self.assertEqual({archive.read(n) for n in archive.namelist() if n.startswith("models/")}, {b"one", b"two"})
            self.assertIn(b"${KICAD10_3DMODEL_DIR}", archive.read("footprints/Pkg.pretty/Imported.kicad_mod"))

    def test_stale_session_rejects_duplicate_catalog_name(self):
        first = self.workspace()
        second = LibraryRegistry(self.root)
        first.create("New")
        with self.assertRaises(ValueError):
            second.create("NEW")
        self.assertEqual(len(list((self.root / "catalogs").iterdir())), 2)

    def test_delete_requires_the_current_version_even_after_confirmation(self):
        db, view = self.editor()
        view.table.selection_set("A")
        view.load_selection(None)
        def concurrent_edit(*args, **kwargs):
            with closing(sqlite3.connect(db)) as connection, connection:
                connection.execute("UPDATE resistors SET description='changed' WHERE id='A'")
            return True
        with mock.patch.object(catalog_ui.messagebox, "askyesno", side_effect=concurrent_edit), mock.patch.object(
                catalog_ui.messagebox, "showerror") as error:
            view.delete_part()
            error.assert_called_once()
        with closing(sqlite3.connect(db)) as connection:
            self.assertEqual(connection.execute("SELECT description FROM resistors WHERE id='A'").fetchone(), ("changed",))
        view.clear()
        view.table.selection_set("A")
        view.load_selection(None)
        with mock.patch.object(catalog_ui.messagebox, "askyesno", return_value=True):
            view.delete_part()
        self.assertFalse(view.table.exists("A"))

    def test_explicit_catalog_wins_over_remembered_native_library(self):
        registry = self.workspace()
        _, db, _ = registry.create("Second")
        self.write_symbols("")
        pref = self.root / ".kpm-active-library"
        pref.write_text("symbols/Local.kicad_sym")
        window = tk.Tk()
        self.addCleanup(window.destroy)
        window.withdraw()
        with mock.patch("kicad_manager.catalog_store.HOME", self.root):
            app = CategoryWindow(window, *openbase(self.root))
            self.assertEqual(app.database, self.symbol)
            app.body.destroy()
            app = CategoryWindow(window, *openbase(db.parent))
            self.assertEqual(app.database, db)
            self.assertFalse(pref.exists())
            self.assertEqual(openbase(self.root)[0], db)

    def test_archive_last_catalog_while_native_library_is_active(self):
        registry = self.workspace()
        self.write_symbols("")
        window = tk.Tk()
        self.addCleanup(window.destroy)
        window.withdraw()
        tab = LibrariesTab(window, registry, mock.Mock(), native_target=self.symbol)
        tab.table.selection_set("default")
        tab.show_paths()
        self.assertFalse(tab.archive_button.instate(["disabled"]))
        with mock.patch("kicad_manager.libraries_ui.messagebox.askyesno", return_value=True):
            tab.archive_button.invoke()
        self.assertTrue(registry.state["libraries"]["default"]["archived"])
        self.assertIsNone(registry.state["active"])
        with mock.patch("kicad_manager.catalog_store.HOME", self.root):
            self.assertIsNone(openbase(self.root)[0])
        tab.archive_button.invoke()
        tab.use()
        self.assertEqual(registry.state["active"], "default")
        self.assertFalse(registry.state["libraries"]["default"]["archived"])

    def test_footprint_archive_reopens_with_symbol_and_parent(self):
        self.write_symbols('(symbol "Base" (property "MPN" "123") (property "Footprint" "Pkg:F")) '
                           '(symbol "Child" (extends "Base")) (symbol "Unrelated")')
        self.fp.write_text('(footprint "F" (property "Symbol" "Local:Child"))')
        output = self.root / "library.zip"
        self.assertEqual(package_native(self.fp.parent, self.root, output), [])
        extracted = self.root / "relocated"
        with ZipFile(output) as archive:
            self.assertEqual(len(archive.namelist()), len(set(archive.namelist())))
            archive.extractall(extracted)
        footprint = NativeParts(extracted / "footprints/Pkg.pretty").records[self.fp.name]
        alias, name = footprint["symbol"].split(":")
        symbols = NativeParts(extracted / "symbols" / (alias + ".kicad_sym")).records
        self.assertEqual(set(symbols), {"Child", "Base"})
        self.assertEqual(symbols[name]["mpn"], "123")
        self.fp.write_text('(footprint "F" (property "Symbol" "External:S"))')
        self.assertIn("Harici bağımlılık: External:S", package_native(self.fp.parent, self.root, output))
        self.fp.write_text('(footprint "F" (property "Symbol" "Local:Missing"))')
        with self.assertRaisesRegex(ValueError, "Local:Missing"):
            package_native(self.fp.parent, self.root, output)

    def test_zip_destination_protects_both_source_formats(self):
        db, _ = prepare_catalog(self.root / "catalog")
        self.write_symbols('(symbol "S")')
        for path, export in ((db, lambda: package_catalog(db, db)),
                             (self.symbol, lambda: package_native(self.symbol, self.root, self.symbol))):
            original = path.read_bytes()
            with self.assertRaises(ValueError):
                export()
            self.assertEqual(path.read_bytes(), original)

    def test_native_archive_includes_only_dependencies_and_preserves_previous_export(self):
        self.write_symbols('(symbol "S" (property "Footprint" "Pkg:F"))')
        self.fp.write_text('(footprint "F" (model "${KIPRJMOD}/models/used.step"))')
        (self.fp.parent / "Other.kicad_mod").write_text('(footprint "Other")')
        (self.models / "used.step").write_bytes(b"used")
        (self.models / "private.step").write_bytes(b"private")
        output = self.root / "package.zip"
        package_native(self.symbol, self.root, output)
        with ZipFile(output) as archive:
            self.assertEqual(set(archive.namelist()), {"symbols/Local.kicad_sym", "footprints/Pkg.pretty/F.kicad_mod",
                             "models/used.step", "KURULUM.txt"})
            self.assertIn(b'${KPM_LIBRARY_ROOT}/models/used.step', archive.read("footprints/Pkg.pretty/F.kicad_mod"))
        self.assertIn("KIPRJMOD", self.fp.read_text())
        before = output.read_bytes()
        (self.models / "used.step").unlink()
        with self.assertRaises(ValueError):
            package_native(self.symbol, self.root, output)
        self.assertEqual(before, output.read_bytes())

    def test_catalog_export_contains_readable_database_and_application(self):
        db, _ = prepare_catalog(self.root / "catalog")
        output = self.root / "catalog.zip"
        package_catalog(db, output)
        with ZipFile(output) as archive:
            self.assertIn("KiCad_Manager.pyw", archive.namelist())
            self.assertIn("kicad_manager/catalog_records.py", archive.namelist())
            member, = [name for name in archive.namelist() if name.endswith("/parts.sqlite")]
            database = archive.extract(member, self.root / "extracted")
        with closing(sqlite3.connect(database)) as connection:
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone(), ("ok",))

    def test_footprint_reload_reads_only_changed_files(self):
        for n in range(100):
            (self.fp.parent / f"{n}.kicad_mod").write_text(f'(footprint "{n}")')
        store = NativeParts(self.fp.parent)
        changed = self.fp.parent / "50.kicad_mod"
        changed.write_text('(footprint "50" (descr "updated"))')
        with mock.patch.object(Path, "read_bytes", autospec=True, side_effect=Path.read_bytes) as read:
            store.reload()
            read.assert_called_once_with(changed)
        self.assertEqual(store.records[changed.name]["description"], "updated")

    def test_inherited_symbol_fields_remain_live_until_overridden(self):
        self.write_symbols('(symbol "Child" (extends "Base")) (symbol "Base" (property "MPN" "one"))')
        store = NativeParts(self.symbol)
        child = store.records["Child"]
        self.assertEqual(child["mpn"], "one")
        store.save("Child", "Child", dict(child, description="note"))
        self.assertFalse(prop(store.symbols.symbols["Child"], "MPN"))
        store.save("Base", "Base", dict(store.records["Base"], mpn="two"))
        self.assertEqual(store.records["Child"]["mpn"], "two")
        store.save("Child", "Child", dict(store.records["Child"], mpn=""))
        self.assertEqual(store.records["Child"]["mpn"], "")
        with self.assertRaises(ValueError):
            store.remove("Base")

    def test_removal_cleans_incoming_alternatives_in_both_libraries(self):
        self.write_symbols('(symbol "A") (symbol "B")')
        for name in ("A", "B"):
            (self.fp.parent / (name + ".kicad_mod")).write_text(f'(footprint "{name}")')
        for library, suffix in ((self.symbol, ""), (self.fp.parent, ".kicad_mod")):
            store = NativeParts(library)
            first, second = "A" + suffix, "B" + suffix
            store.save(first, "A", dict(store.records[first], alternatives=json.dumps([second])))
            store.remove(second)
            store.save(None, "B", {})
            self.assertFalse(store.alternatives(first))

    def test_first_catalog_can_be_retried_after_failed_registry_write(self):
        (self.root / WORKSPACE_MARKER).touch()
        registry = LibraryRegistry(self.root)
        registry.state = {"active": None, "libraries": {}}
        with mock.patch.object(registry, "save", side_effect=OSError), self.assertRaises(OSError):
            registry.create("A")
        self.assertFalse(registry.folder("default").exists())
        self.assertEqual(registry.state, {"active": None, "libraries": {}})
        key, db, dbl = registry.create("A")
        self.assertEqual(key, "default")
        self.assertIn(str(db), json.loads(dbl.read_text())["source"]["connection_string"])
        self.assertEqual(LibraryRegistry(self.root).state, registry.state)

    def test_registry_recovery_with_and_without_backup(self):
        registry = self.workspace()
        key, db, _ = registry.create("More")
        registry.state["active"] = key
        registry.state["libraries"]["default"]["archived"] = True
        registry.save()
        with mock.patch("kicad_manager.catalog_store.HOME", self.root):
            registry.path.unlink()
            active, _, restored = openbase(self.root)
            self.assertEqual(active, db.resolve())
            self.assertEqual(restored.state, registry.state)
            restored.path.unlink()
            restored.backup.unlink()
            self.assertEqual(openbase(db.parent)[0], db.resolve())
            self.assertEqual(set(LibraryRegistry(self.root).state["libraries"]), {"default", key})

    def test_legacy_workspace_import_is_isolated_and_repeatable(self):
        with mock.patch("kicad_manager.catalog_store.HOME", self.root):
            (self.root / WORKSPACE_MARKER).touch()
            self.fp.write_text('(footprint "Original")')
            first = self.root / "Legacy"
            source, _ = prepare_catalog(first)
            before = source.read_bytes()
            db, _, registry = openbase(first)
            self.assertEqual(db, self.root.resolve() / "catalogs/default/parts.sqlite")
            second = self.root / "Another"
            prepare_catalog(second)
            other, _, registry = openbase(second)
            self.assertNotEqual(db, other)
            self.assertEqual(openbase(first)[0], db)
            self.assertEqual(openbase(second)[0], other)
            self.assertEqual(len(LibraryRegistry(self.root).state["libraries"]), 2)
            self.assertEqual(source.read_bytes(), before)
            self.assertEqual(self.fp.read_text(), '(footprint "Original")')
            self.assertFalse((self.root / "parts.sqlite").exists())

    def test_filter_clears_hidden_parts_in_both_editors(self):
        _, catalog = self.editor()
        self.fp.write_text('(footprint "F" (property "MPN" "xyz"))')
        native = NativePartWindow(self.window(), self.fp.parent, lambda: None)
        for view, key in ((catalog, "A"), (native, self.fp.name)):
            view.table.selection_set(key)
            view.load_selection(None)
            view.search.set("xyz")
            self.assertEqual(view.selected, key)
            view.search.set("missing-search")
            self.assertIsNone(view.selected)
            self.assertIsNone(view.original_record)
            self.assertFalse(view.fields["mpn"].get())
            view.search.set("")
            self.assertFalse(view.table.selection())

    def test_edit_multiple_models_preserves_transforms_and_clears_all(self):
        self.fp.write_text('(footprint "F" (model "A.step") (model "B.step" (rotate (xyz 1 2 3))))')
        view = NativePartWindow(self.window(), self.fp.parent, lambda: None)
        view.table.selection_set(self.fp.name)
        view.load_selection(None)
        self.assertEqual(view.extra_models[0].get(), "B.step")
        view.extra_models[0].set("Changed.step")
        view.add_model("C.step")
        view.save()
        self.assertIn('(model "Changed.step" (rotate (xyz 1 2 3)))', self.fp.read_text())
        self.assertEqual(view.store.records[self.fp.name]["models"], ("A.step", "Changed.step", "C.step"))
        view.fields["model_3d"].set("")
        view.save()
        self.assertEqual(view.store.records[self.fp.name]["models"], ("Changed.step", "C.step"))
        view.clear_models()
        view.save()
        self.assertNotIn("(model ", self.fp.read_text())
        self.assertFalse(view.fields["model_3d"].get())

    def test_v29_selection_context_favorites_and_search(self):
        from kicad_manager.favorites import Favorites
        registry = self.workspace()
        db, dbl = registry.open("default")
        _, other, _ = registry.create("Second")
        for source in (db, other):
            with closing(sqlite3.connect(source)) as conn, conn:
                conn.executemany("INSERT INTO resistors(id,category,symbol,footprint,resistance,part_code) "
                                 "VALUES (?, 'Genel','Device:R','','10','')", [(f"R{i}",) for i in range(4)])
        root = self.window()
        with mock.patch("kicad_manager.favorites.HOME", self.root):
            app = CategoryWindow(root, db, dbl, registry)
            view = app.catalog
            table = view.table
            table.choose(1)
            table.choose(3, extend=True)
            self.assertEqual(table.selected, {"R1", "R2", "R3"})
            table.choose(2, toggle=True)
            self.assertEqual(table.selected, {"R1", "R3"})
            with mock.patch.object(view.popup, "tk_popup"):
                view.context_menu(SimpleNamespace(x_root=2, y_root=2))
                view.popup.invoke(0)
            self.assertEqual(len(Favorites().keys), 2)
            with mock.patch.object(view, "clipboard_clear"), mock.patch.object(view, "clipboard_append") as copy:
                view.copy_selection(("id",))
                copy.assert_called_once_with("R1\nR3")
            view.toggle_filter()
            self.assertEqual(len(table.items), 2)
            app.navigate("Kütüphaneler")
            app.global_search()
            all_parts = app.all_parts
            all_parts.scan.result(timeout=5)
            all_parts.after_cancel(all_parts.scan_timer)
            all_parts.finish_scan()
            self.assertEqual(len(all_parts.table.items), 8)
            all_parts.toggle_filter()
            self.assertEqual({r[0] for r in all_parts.table.items}, {(db,"R1"), (db,"R3")})
            all_parts.query.set("R3")
            all_parts.table.select_all()
            self.assertEqual(all_parts.table.selected, {(db,"R3")})
            all_parts.change_favorites()
            self.assertEqual(len(Favorites().keys), 1)
            app.navigate("Katalog")
            self.assertEqual([r[0] for r in table.items], ["R1"])

    def test_all_parts_across_libraries_and_duplicate_codes(self):
        registry = self.workspace()
        first, dbl = registry.open("default")
        _, second, _ = registry.create("Second")
        old, archived, _ = registry.create("Old")
        registry.state["libraries"][old]["archived"] = True
        registry.save()
        for db in (first, second, archived):
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("INSERT INTO resistors(id,category,symbol,footprint,resistance,part_code) "
                             "VALUES ('R1','Genel','Device:R','','10','')")
        self.write_symbols('(symbol "R1" (property "Footprint" "Pkg:F"))')
        self.fp.write_text('(footprint "F" (model "${KIPRJMOD}/models/F.step"))')
        self.symbol.with_name("Broken.kicad_sym").write_text("(bad")
        root = self.window()
        app = CategoryWindow(root, first, dbl, registry)
        app.navigate("Tüm Parçalar")
        view = app.all_parts
        def complete():
            view.scan.result(timeout=5)
            view.after_cancel(view.scan_timer)
            view.finish_scan()
        complete()
        self.assertEqual(len(view.table.items), 4)
        self.assertEqual(len(view.snap.errors), 1)
        self.assertEqual(len({row[0] for row in view.table.items}), 4)
        view.query.set("Second")
        self.assertEqual(view.current, (second, "R1"))
        self.assertIn("Second", view.table.items[0][4])
        view.open_part()
        self.assertEqual(app.editor.view.database, second)
        self.assertEqual(app.editor.view.selected, "R1")
        self.assertEqual(registry.state["active"], "default")
        app.editor.close()
        complete()
        self.assertEqual(view.current, (second, "R1"))
        view.query.set("")
        view.library.set("Old · Katalog · Arşivde")
        view.filter()
        self.assertEqual(view.current, (archived, "R1"))
        self.assertTrue(view.edit_button.instate(["disabled"]))
        view.open_part()
        self.assertIsNone(app.editor)
        self.assertNotIn("Pkg · Footprint", view.snap.sources)
        view.library.current(0)
        view.query.set("Pkg:F")
        self.assertEqual(len(view.table.items), 1)
        self.assertEqual(view.current, (self.symbol, "R1"))
        self.assertEqual(view.table.items[0][3], "Tanımlı")
        self.assertIn("Pkg:F", view.table.items[0][4])
        part = view.snap.parts[view.current]
        self.assertEqual(part["model_3d"], "${KIPRJMOD}/models/F.step")
        with mock.patch("kicad_manager.catalog_browser.render_footprint_3d") as render:
            view.preview("model_3d", part, part["aliases"])
            render.assert_called_once_with(self.fp.parent.parent, "Pkg:F", part["model_3d"], self.root, catalog=True)
        view.open_part()
        self.assertEqual(app.editor.view.store.path, self.symbol)
        self.assertEqual(app.database, first)

    def test_all_parts_uses_symbols_even_when_footprint_is_shared_or_missing(self):
        db, _ = self.workspace().open("default")
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("INSERT INTO resistors(id,category,symbol,footprint,resistance,part_code) "
                         "VALUES ('F','OnlyFootprints','','Pkg:F','','')")
        self.write_symbols('(symbol "R1" (property "Footprint" "Pkg:F"))'
                           '(symbol "R2" (extends "R1"))'
                           '(symbol "R3" (extends "R1") (property "3D Model" "Custom.step"))'
                           '(symbol "R4") (symbol "R5" (property "Footprint" "Pkg:Missing"))')
        self.fp.write_text('(footprint "F" (model "F.step"))')
        self.fp.with_name("Extra.kicad_mod").write_text('(footprint "Extra" (property "Symbol" "Local:R1"))')
        sources = [(db, "Base", False), (self.fp.parent, "Pkg", False), (self.symbol, "Local", False)]
        with mock.patch("kicad_manager.catalog_browser.footprint_model", wraps=footprint_model) as read_model:
            snap = combined_snapshot(sources)
        self.assertEqual(snap.errors, [])
        self.assertEqual(snap.cats, ["Local"])
        self.assertEqual(snap.sources, ["Base", "Local"])
        self.assertEqual(set(snap.parts), {(self.symbol, f"R{i}") for i in range(1, 6)})
        self.assertEqual(read_model.call_count, 2)
        self.assertEqual(snap.parts[self.symbol, "R1"]["model_3d"], "F.step")
        self.assertEqual(snap.parts[self.symbol, "R2"]["model_3d"], "F.step")
        self.assertEqual(snap.parts[self.symbol, "R3"]["model_3d"], "Custom.step")
        self.assertEqual(snap.parts[self.symbol, "R4"]["footprint"], "")
        self.assertEqual(snap.parts[self.symbol, "R5"]["model_3d"], "")
        self.assertEqual(set(registry_snapshot(self.fp.parent).parts), {"F.kicad_mod", "Extra.kicad_mod"})
        self.assertIn("F", registry_snapshot(db).parts)

    def test_library_filters_selection_and_supplier_targets(self):
        registry = self.workspace()
        key, _, _ = registry.create("İşlemciler")
        self.fp.write_text('(footprint "F")')
        root = self.window()
        tab = LibrariesTab(root, registry, mock.Mock(), catalog_key="default")
        tab.table.selection_set(key)
        tab.query.set("işlem")
        self.assertEqual(list(tab.table.rows), [key])
        tab.kind.set("Footprint")
        tab.filter_rows()
        self.assertFalse(tab.table.selection())
        self.assertTrue(tab.activate_button.instate(["disabled"]))
        self.assertTrue(tab.tools.instate(["disabled"]))
        tab.reset_filters()
        self.assertEqual(tab.table.selection(), (key,))
        tab.state_filter.set("Aktif")
        tab.filter_rows()
        self.assertEqual(tab.table.selection(), ("default",))
        tab.choose_target(tab, mock.Mock())
        choices = tab.target_bar.winfo_children()[1]
        self.assertEqual(len(choices.cget("values")), 3)
        tab.target_bar.destroy()
        tab.reset_filters()
        self.assertEqual(tab.table.selection(), (key,))

    def test_embedded_editor_navigation_and_supplier_target(self):
        registry = self.workspace()
        key, other, _ = registry.create("Other")
        root = self.window()
        app = CategoryWindow(root, *registry.open("default"), registry)
        app.navigate("Tedarikçi Arama")
        product = SimpleNamespace(code="C1", mpn="TEST")
        with mock.patch.object(catalog_ui.CatalogWindow, "apply_product") as apply:
            app.supplier_part("lcsc", product)
            bar = app.pages["Kütüphaneler"].target_bar
            _, choice, submit, _ = bar.winfo_children()
            choice.current(1)
            submit.invoke()
            apply.assert_called_once_with("lcsc", product)
        self.assertEqual(app.editor.view.database, other)
        self.assertIs(app.editor.winfo_toplevel(), root)
        self.assertIsNone(root.grab_current())
        app.editor.view.fields["mpn"].set("unsaved")
        with mock.patch.object(catalog_ui.messagebox, "askyesno", side_effect=[False, True]):
            app.navigate("Katalog")
            self.assertEqual(app.editor.view.fields["mpn"].get(), "unsaved")
            app.navigate("Katalog")
        self.assertIsNone(app.editor)
        self.assertEqual(app.catalog.winfo_manager(), "pack")

    def test_audit_edit_returns_to_embedded_audit(self):
        from kicad_manager.catalog_dialogs import CatalogAuditDialog
        registry = self.workspace()
        db, dbl = registry.open("default")
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("INSERT INTO resistors(id,category,symbol,footprint,resistance,part_code) "
                         "VALUES ('R1','Genel','Device:R','','10','')")
        root = self.window()
        app = CategoryWindow(root, db, dbl, registry, show_libraries=True)
        tab = app.pages["Kütüphaneler"]
        audit = CatalogAuditDialog(tab, db, dbl)
        row = audit.table.insert("", "end", values=("Error", "R1", "Genel", "test"))
        audit.table.selection_set(row)
        audit.edit_part()
        self.assertEqual(app.editor.view.selected, "R1")
        self.assertIs(app.editor.winfo_toplevel(), root)
        self.assertTrue(app.editor.close())
        self.assertEqual(audit.winfo_manager(), "place")
        self.assertEqual(tab.winfo_manager(), "pack")
        audit.destroy()

    def editor(self):
        db, dbl = prepare_catalog(self.root / "target")
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("INSERT OR IGNORE INTO categories(name) VALUES ('Genel')")
            conn.execute("INSERT INTO resistors(id, category, resistance, symbol, footprint, part_code, "
                         "mpn, technical_data) VALUES ('A','Genel','R','S:R','','','xyz',?)",
                         ('{"custom": [1,2]}',))
        window = tk.Tk()
        window.withdraw()
        self.addCleanup(window.destroy)
        return db, catalog_ui.CatalogWindow(window, db, dbl, "Genel")

    def test_editor_saves_preserve_unknown_technical_fields_and_reject_stale_changes(self):
        db, view = self.editor()
        view.table.selection_set("A")
        view.load_selection(None)
        with mock.patch.object(catalog_ui, "refresh_portable", return_value=""), mock.patch.object(
                catalog_ui.messagebox, "showerror") as error:
            for value in ("first", "second"):
                view.fields["description"].set(value)
                view.save()
            error.assert_not_called()
            with closing(sqlite3.connect(db)) as conn, conn:
                row = conn.execute("SELECT description, technical_data FROM resistors").fetchone()
                self.assertEqual(row, ("second", '{"custom": [1,2]}'))
                conn.execute("UPDATE resistors SET description='external'")
            view.fields["mpn"].set("updated")
            view.save()
            error.assert_called_once()
            with closing(sqlite3.connect(db)) as conn:
                self.assertEqual(conn.execute("SELECT description, mpn FROM resistors").fetchone(), ("external", "xyz"))
        self.assertEqual(json.loads(merge_technical('{"custom":1,"old":2}', ["old"], {})), {"custom": 1})

    def test_supplier_transfer_selects_existing_target_and_blocks_ambiguous_match(self):
        db, view = self.editor()
        product = SimpleNamespace(code="c1", mpn="XYZ")
        with mock.patch.object(view, "apply_product") as apply:
            view.receive_product("lcsc", product)
            self.assertEqual(view.selected, "A")
            apply.assert_called_once_with("lcsc", product)
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("INSERT INTO resistors(id,symbol,footprint,resistance,part_code,lcsc) "
                             "VALUES ('B','','','','','C1')")
            with mock.patch.object(catalog_ui.messagebox, "showwarning") as warning:
                view.receive_product("lcsc", product)
                warning.assert_called_once()
                self.assertEqual(apply.call_count, 1)

    def test_supplier_transfer_through_inactive_library_page(self):
        (self.root / WORKSPACE_MARKER).touch()
        registry = LibraryRegistry(self.root)
        registry.open("default", creating=True)
        key, db, _ = registry.create("İkinci")
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("INSERT INTO resistors(id,symbol,footprint,resistance,part_code,mpn) "
                         "VALUES ('X','Demo:R','','R','','xyz')")
        window = tk.Tk()
        window.withdraw()
        self.addCleanup(window.destroy)
        tab = LibrariesTab(window, registry, mock.Mock())
        with mock.patch.object(catalog_ui.CatalogWindow, "apply_product", autospec=True) as apply:
            tab.open_part_editor(key, ("lcsc", SimpleNamespace(code="C1", mpn="XYZ")))
            view = apply.call_args.args[0]
            self.assertEqual((view.database, view.selected), (db, "X"))
        self.assertEqual(registry.state["active"], "default")

    def test_preview_keys_follow_symbol_footprint_and_model_changes(self):
        self.write_symbols('(symbol "A")')
        directory = self.fp.parent.parent
        self.fp.write_text('(footprint "F" (model "a.step"))')
        self.assertEqual(footprint_model(directory, "Pkg:F"), "a.step")
        self.fp.write_text('(footprint "F" (model "other.step"))')
        self.assertEqual(footprint_model(directory, "Pkg:F"), "other.step")
        with mock.patch.object(previews, "_render_entry") as render:
            previews.render_library_entry(self.symbol.parent, "Local:A", "symbol")
            initial = render.call_args
            previews.render_library_entry(self.symbol.parent, "Local:A", "symbol")
            self.assertEqual(render.call_args, initial)
            self.write_symbols('(symbol "Changed")')
            previews.render_library_entry(self.symbol.parent, "Local:A", "symbol")
            self.assertNotEqual(render.call_args, initial)
        model = self.models / "other.step"
        model.write_bytes(b"1")
        with mock.patch.object(previews, "_render_3d") as render, mock.patch.object(
                previews, "asset_source_path", return_value=model):
            previews.render_footprint_3d(directory, "Pkg:F", "", self.root)
            initial = render.call_args
            model.write_bytes(b"changed")
            previews.render_footprint_3d(directory, "Pkg:F", "", self.root)
            self.assertNotEqual(render.call_args, initial)
