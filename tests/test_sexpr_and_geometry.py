"""Tests for S-expression parsing/editing and geometry signatures."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kicad_manager import geometry, sexpr


SAMPLE_SYMBOL_LIB = """(kicad_symbol_lib (version 20241209) (generator "test")
  (symbol "R_Base" (pin_names (offset 0)) (in_bom yes) (on_board yes)
    (property "Reference" "R" (at 0 0 0))
    (property "Value" "R_Base" (at 0 -2 0))
    (symbol "R_Base_0_1"
      (rectangle (start -1 2) (end 1 -2))
    )
    (symbol "R_Base_1_1"
      (pin passive line (at 0 3.81 270) (length 1.27) (name "~") (number "1"))
      (pin passive line (at 0 -3.81 90) (length 1.27) (name "~") (number "2"))
    )
  )
  (symbol "R_Child" (extends "R_Base")
    (property "Reference" "R" (at 0 0 0))
    (property "Value" "10k" (at 0 -2 0))
  )
)
"""

SAMPLE_FOOTPRINT = """(footprint "R_0603_1608Metric"
  (layer "F.Cu")
  (attr smd)
  (property "Reference" "REF**" (at 0 -1.43 0))
  (property "Value" "R_0603_1608Metric" (at 0 1.43 0))
  (fp_line (start -0.23 -0.51) (end 0.23 -0.51) (layer "F.SilkS"))
  (pad "1" smd roundrect (at -0.825 0) (size 0.8 0.95) (layers "F.Cu" "F.Paste" "F.Mask") (uuid "aaa-111"))
  (pad "2" smd roundrect (at 0.825 0) (size 0.8 0.95) (layers "F.Cu" "F.Paste" "F.Mask") (uuid "bbb-222"))
)
"""


class TestSexpr(unittest.TestCase):
    def test_parse_and_query(self):
        root = sexpr.parse(SAMPLE_SYMBOL_LIB)
        self.assertEqual(root[0], "kicad_symbol_lib")
        symbols = sexpr.ch(root, "symbol")
        self.assertEqual([s[1] for s in symbols], ["R_Base", "R_Child"])
        self.assertEqual(sexpr.field(symbols[1], "Value"), "10k")
        self.assertEqual(sexpr.v(symbols[1], "extends"), "R_Base")

    def test_edit_and_overlap_guard(self):
        root = sexpr.parse(SAMPLE_FOOTPRINT)
        val_prop = sexpr.prop(root, "Value")
        edited = sexpr.edit(SAMPLE_FOOTPRINT, [sexpr.sub(root[1], "NewFP"), sexpr.sub(val_prop[2], "10k")])
        reparsed = sexpr.parse(edited)
        self.assertEqual(reparsed[1], "NewFP")
        self.assertEqual(sexpr.field(reparsed, "Value"), "10k")

        with self.assertRaises(ValueError):
            sexpr.edit(SAMPLE_FOOTPRINT, [(0, 10, "a"), (5, 12, "b")])

    def test_symtext_renames_symbol_and_units(self):
        root = sexpr.parse(SAMPLE_SYMBOL_LIB)
        base = sexpr.ch(root, "symbol")[0]
        renamed = sexpr.symtext(SAMPLE_SYMBOL_LIB, base, "KPM0", "Lib:KPM0")
        node = sexpr.parse(renamed)
        self.assertEqual(node[1], "Lib:KPM0")
        units = [u[1] for u in sexpr.ch(node, "symbol")]
        self.assertEqual(units, ["KPM0_0_1", "KPM0_1_1"])


class TestGeometry(unittest.TestCase):
    def test_symbol_ranges_and_extends_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sym_file = root / "Test.kicad_sym"
            sym_file.write_text(SAMPLE_SYMBOL_LIB, encoding="utf-8")
            with mock.patch.object(geometry, "HOME", root / "home"):
                ranges = geometry.symbol_ranges(sym_file)
                self.assertEqual(set(ranges), {"R_Base", "R_Child"})
                text, node = geometry.symbol_source(sym_file, "R_Child")
                self.assertEqual(node[1], "R_Child")
                self.assertEqual(sexpr.field(node, "Value"), "10k")
                self.assertEqual(len(sexpr.ch(node, "symbol")), 2)
                self.assertIn("R_Child_1_1", text)

    def test_padshape_ignores_uuid(self):
        fp1 = sexpr.parse(SAMPLE_FOOTPRINT)
        fp2 = sexpr.parse(SAMPLE_FOOTPRINT.replace("aaa-111", "zzz-999"))
        g1 = geometry.geom(None, fp1)
        g2 = geometry.geom(None, fp2)
        self.assertEqual(g1[1], g2[1])
        self.assertEqual(g1[3], g2[3])


if __name__ == "__main__":
    unittest.main()
