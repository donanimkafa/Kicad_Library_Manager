import gc
import json
import sqlite3
import tkinter as tk
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from kicad_manager.catalog_browser import CatalogBrowser, combined_snapshot
from kicad_manager.catalog_store import prepare_catalog
from kicad_manager.equivalents import demo_parts, nominal, suggest


class EquivalentTests(TestCase):
    def test_normalization(self):
        for value in ("4k7", "4.7 kΩ", "4700 Ohm", "4,7K"):
            self.assertEqual(nominal(value, "Direnç"), 4700)
        self.assertNotEqual(nominal("1m", "Direnç"), nominal("1M", "Direnç"))
        for value in ("0.1 µF", "100nF", "100000pF", "0,1uF"):
            self.assertEqual(nominal(value, "Kondansatör"), nominal("100n", "Kondansatör"))
        for value in ("104", "10 V", "", "0,1", "10uF 25V"):
            self.assertIsNone(nominal(value, "Kondansatör"))

    def test_resistor_exclusion_and_order(self):
        parts = demo_parts()
        for key, change in enumerate((dict(power=0.05), dict(tcr=200), dict(archived=True),
                                      dict(resistance="1K"), dict(mpn="R-REF"), dict(voltage=25))):
            parts[key] = dict(parts["R-REF"], **change)
        matches, _ = suggest(parts, "R-REF")
        self.assertEqual([m.key for m in matches], ["R-A", "R-B"])
        self.assertEqual(matches[1].missing, ("TCR",))
        self.assertNotIn("R-REF", [m.key for m in suggest(parts, "R-A")[0]])

    def test_capacitor_matching(self):
        ref = dict(category="MLCC", template="Kondansatör", footprint="C:0603",
                   voltage=16, tolerance=10, dielectric="X7R", resistance="100nF")
        parts = {0: ref, 1: dict(ref, resistance="0.1uF", voltage=25, tolerance=5),
                 2: dict(ref, voltage=10), 3: dict(ref, dielectric="X5R"), 4: dict(ref, tolerance=20)}
        self.assertEqual([m.key for m in suggest(parts, 0)[0]], [1])
        for change in (dict(template="Konnektör"), dict(footprint=""), dict(resistance="")):
            parts[0] = dict(ref, **change)
            self.assertFalse(suggest(parts, 0)[0])

    def test_demo_and_cross_catalog_without_writes(self):
        self.addCleanup(gc.collect)
        with TemporaryDirectory() as temp:
            root = tk.Tk()
            root.withdraw()
            try:
                sources = []
                for name in ("A", "B"):
                    db, _ = prepare_catalog(Path(temp) / name)
                    sources.append((db, name, False))
                view = CatalogBrowser(root, None, None, None, None, sources=lambda: sources)
                view.reload(combined_snapshot(sources))
                view.demo_button.invoke()
                self.assertTrue(view.match_view.winfo_exists())
                view.match_view.destroy()
                for db, name, _ in sources:
                    with closing(sqlite3.connect(db)) as conn, conn:
                        self.assertEqual(conn.execute("SELECT count(*) FROM resistors").fetchone()[0], 0)
                        conn.execute("INSERT INTO categories(name,template) VALUES (?,?)", ("SMD", "Direnç"))
                        conn.execute("INSERT INTO resistors(id,category,symbol,footprint,resistance,part_code,mpn,technical_data) "
                                     "VALUES ('R1','SMD','Device:R',?,'10k','',?,?)",
                                     ("KPY_"+name+":R1", name, json.dumps(dict(power=0.1, tolerance=1))))
                        conn.execute("INSERT INTO catalog_part_sources VALUES ('R1','Device:R','R:0603')")
                before = [db.read_bytes() for db, _, _ in sources]
                view.reload(combined_snapshot(sources))
                matches, _ = suggest(view.snap.parts, view.current)
                self.assertEqual(matches[0].key, (sources[1][0], "R1"))
                view.match_button.invoke()
                self.assertTrue(view.match_view.winfo_exists())
                self.assertEqual(before, [db.read_bytes() for db, _, _ in sources])
            finally:
                root.update_idletasks()
                root.destroy()
