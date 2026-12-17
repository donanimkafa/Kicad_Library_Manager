"""Tests covering centralized KiCad paths, maker editor, unified schematic import, and robustness fixes."""

import os
import sqlite3
import tempfile
import tkinter as tk
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from kicad_manager import (
    catalog_assets,
    catalog_data,
    catalog_paths,
    catalog_store,
    catalog_ui,
    common,
    geometry,
    libraries_ui,
)


SAMPLE_FP_MOD = """(footprint "R_0603"
  (layer "F.Cu")
  (attr smd)
  (property "Reference" "REF**" (at 0 -1.43 0))
  (property "Value" "R_0603" (at 0 1.43 0))
  (fp_line (start -0.23 -0.51) (end 0.23 -0.51) (layer "F.SilkS"))
  (pad "1" smd roundrect (at -0.825 0) (size 0.8 0.95) (layers "F.Cu" "F.Paste" "F.Mask"))
  (pad "2" smd roundrect (at 0.825 0) (size 0.8 0.95) (layers "F.Cu" "F.Paste" "F.Mask"))
)
"""


class TestKiCadPaths(unittest.TestCase):
    def test_kid_prefers_env_bin_dir_and_config_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            custom_bin = Path(tmp) / "KiCadCustom" / "bin"
            custom_bin.mkdir(parents=True)
            (custom_bin / "kicad-cli.exe").write_bytes(b"")
            with mock.patch.dict(
                os.environ,
                {"KICAD10_BIN_DIR": str(custom_bin), "KICAD_CONFIG_HOME": str(Path(tmp) / "cfg")},
                clear=False,
            ):
                self.assertEqual(common.kid(), custom_bin)
                self.assertEqual(common.kicad_share(), custom_bin.parent / "share" / "kicad")
                self.assertEqual(common.kicad_cli(), custom_bin / "kicad-cli.exe")
                self.assertEqual(common.kicad_config_dir(), Path(tmp) / "cfg" / "10.0")

    def test_kid_falls_back_to_localappdata_programs(self):
        with tempfile.TemporaryDirectory() as tmp:
            local_bin = Path(tmp) / "Programs" / "KiCad" / "10.0" / "bin"
            local_bin.mkdir(parents=True)
            missing_pf = Path(tmp) / "NoProgramFiles"
            env = {
                "ProgramFiles": str(missing_pf),
                "LOCALAPPDATA": str(tmp),
                "KICAD10_BIN_DIR": "",
                "KICAD_BIN_DIR": "",
            }
            with mock.patch.dict(os.environ, env, clear=False), mock.patch("shutil.which", return_value=None):
                self.assertEqual(common.kid(), local_bin)


class TestMakerAndCatalogUI(unittest.TestCase):
    def test_maker_persistence_and_malformed_technical_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cat_dir = root / "KiCad_Kutuphane"
            catalog_store.create_layout(cat_dir)
            db, dbl = catalog_store.prepare_catalog(cat_dir)
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("INSERT INTO categories (name, template) VALUES (?, ?)", ("Resistors", "Direnç"))

            # Create local symbol and footprint files so save() can resolve them cleanly.
            sym_dir = root / "syms"
            fp_dir = root / "fps" / "DemoFP.pretty"
            sym_dir.mkdir(parents=True)
            fp_dir.mkdir(parents=True)
            (sym_dir / "DemoSym.kicad_sym").write_text(
                '(kicad_symbol_lib (version 20241209) (generator "test")\n'
                '  (symbol "R" (pin_names (offset 0)) (in_bom yes) (on_board yes)\n'
                '    (property "Reference" "R" (at 0 0 0))\n'
                '    (property "Value" "R" (at 0 -2 0))\n'
                '    (symbol "R_1_1"\n'
                '      (pin passive line (at 0 3.81 270) (length 1.27) (name "~") (number "1"))\n'
                '      (pin passive line (at 0 -3.81 90) (length 1.27) (name "~") (number "2"))\n'
                '    )\n'
                '  )\n'
                ')\n',
                encoding="utf-8",
            )
            (fp_dir / "R_0603.kicad_mod").write_text(SAMPLE_FP_MOD, encoding="utf-8")

            cfg_dir = root / "kicad_cfg" / "10.0"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "sym-lib-table").write_text(
                f'(sym_lib_table (version 7)\n  (lib (name "DemoSym") (type "KiCad") (uri "{(sym_dir / "DemoSym.kicad_sym").as_posix()}") (options "") (descr ""))\n)\n',
                encoding="utf-8",
            )
            (cfg_dir / "fp-lib-table").write_text(
                f'(fp_lib_table (version 7)\n  (lib (name "DemoFP") (type "KiCad") (uri "{fp_dir.as_posix()}") (options "") (descr ""))\n)\n',
                encoding="utf-8",
            )

            win = tk.Tk()
            win.withdraw()
            try:
                fake_home = root / "home"
                def fail_dialog(title, message, **_kwargs):
                    self.fail(f"Unexpected dialog {title}: {message}")

                with (
                    mock.patch.dict(os.environ, {"KICAD_CONFIG_HOME": str(root / "kicad_cfg")}, clear=False),
                    mock.patch.object(common, "HOME", fake_home),
                    mock.patch.object(catalog_assets, "HOME", fake_home),
                    mock.patch.object(catalog_paths, "HOME", fake_home),
                    mock.patch.object(geometry, "HOME", fake_home),
                    mock.patch.object(catalog_ui, "refresh_portable", return_value=""),
                    mock.patch.object(catalog_ui.messagebox, "showerror", side_effect=fail_dialog),
                    mock.patch.object(catalog_ui.messagebox, "showwarning", side_effect=fail_dialog),
                ):
                    ui = catalog_ui.CatalogWindow(win, db, dbl, "Resistors")
                    ui.fields["resistance"].set("10k")
                    ui.fields["symbol"].set("DemoSym:R")
                    ui.fields["footprint"].set("DemoFP:R_0603")
                    ui.fields["maker"].set("Yageo")
                    ui.fields["mpn"].set("RC0603FR-0710KL")
                    ui.save()
                    ipn = ui.ipn.get()
                    self.assertTrue(ipn.startswith("RES-"))

                    snap = catalog_data.registry_snapshot(db)
                    self.assertEqual(snap.parts[ipn]["maker"], "Yageo")

                    # Corrupt technical_data and verify load_selection does not crash.
                    with closing(sqlite3.connect(db)) as conn, conn:
                        conn.execute("UPDATE resistors SET technical_data = ? WHERE id = ?", ("{invalid", ipn))

                    ui.clear()
                    ui.search.set("yageo")
                    self.assertEqual(ui.table.get_children(), (ipn,))
                    ui.table.selection_set(ipn)
                    ui.load_selection(None)
                    self.assertEqual(ui.fields["maker"].get(), "Yageo")

                    # Clearing maker should remove row from kpm_manufacturers.
                    ui.fields["maker"].set("")
                    ui.save()
                    with closing(sqlite3.connect(db)) as conn:
                        self.assertIsNone(
                            conn.execute("SELECT manufacturer FROM kpm_manufacturers WHERE id = ?", (ipn,)).fetchone()
                        )
            finally:
                win.update_idletasks()
                win.destroy()




class TestRobustnessAndPerformance(unittest.TestCase):
    def test_duplicate_code_queries_table_at_most_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            cat_dir = Path(tmp) / "Catalog"
            catalog_store.create_layout(cat_dir)
            db, _ = catalog_store.prepare_catalog(cat_dir)

            queries = []
            with closing(sqlite3.connect(db)) as conn:
                conn.set_trace_callback(queries.append)
                with conn:
                    conn.execute(
                        "INSERT INTO resistors (id, symbol, footprint, resistance, part_code, mpn, lcsc, mouser, digikey) "
                        "VALUES ('RES-1', 'S:R', 'F:R', '10k', '', 'MPN1', 'C1', 'M1', 'D1')"
                    )
                queries.clear()
                self.assertEqual(catalog_data.duplicate_code(conn, {"mpn": "", "lcsc": ""}), "")
                self.assertEqual(len(queries), 0)

                queries.clear()
                msg = catalog_data.duplicate_code(
                    conn, {"mpn": "OTHER", "lcsc": "OTHER", "mouser": "OTHER", "digikey": "d1"}
                )
                self.assertIn("RES-1", msg)
                self.assertEqual(len(queries), 1)

    def test_libraries_ui_safe_without_os_startfile(self):
        self.assertFalse(hasattr(libraries_ui, "startfile"))
        tab = libraries_ui.LibrariesTab.__new__(libraries_ui.LibrariesTab)
        tab.registry = type("R", (), {"base": Path("C:/nonexistent")})()
        statuses = []
        tab.status = type("S", (), {"set": lambda _, text: statuses.append(text)})()
        with mock.patch.object(os, "startfile", None, create=True), mock.patch("os.startfile", None, create=True):
            # Simulate missing startfile attribute cleanly
            with mock.patch.object(libraries_ui, "os", type("FakeOS", (), {})()):
                tab.open_storage()
        self.assertEqual(len(statuses), 1)



if __name__ == "__main__":
    unittest.main()
