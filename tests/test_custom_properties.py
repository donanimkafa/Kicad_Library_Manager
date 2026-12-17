"""Round trips for user-entered fields in native KiCad symbols."""

from unittest import TestCase

from kicad_manager.custom_properties import read_properties, update_properties, validate_properties
from kicad_manager.sexpr import field, one, parse, prop


SYMBOL = '''(symbol "100K %1 0805"
  (property "Reference" "R")
  (property "Value" "100K")
  (property "MPN" "RS-05K104JT")
  (property "LCSC" "C118844")
  (property "3D Model" "R0805.step")
  (property "ki_fp_filters" "R_*")
  (property "KPM Alternatives" "[]")
  (property "Tolerans" "%5" (at 1 3 90) (effects (font (size 1 1))))
  (property "Güç" "125 mW")
  (symbol "100K %1 0805_1_1" (property "Unit field" "keep")))'''


class CustomPropertiesTests(TestCase):
    def test_reads_only_direct_user_fields_and_preserves_unchanged_text(self):
        values = read_properties(parse(SYMBOL))
        self.assertEqual(list(values.items()), [("Tolerans", "%5"), ("Güç", "125 mW")])
        self.assertEqual(update_properties(SYMBOL, values), SYMBOL)
        changed = update_properties(SYMBOL, {"Tolerans": "%1", "Güç": "125 mW"})
        self.assertEqual(changed, SYMBOL.replace('"%5"', '"%1"'))

    def test_add_hidden_field_and_delete_only_removed_field(self):
        original = "\ufeff" + SYMBOL.replace("\n", "\r\n")
        values = {"Tolerans": "%5", "Not": 'Ürün "özel" (a) \\b\n2. satır', "Boş": ""}
        text = update_properties(original, values)
        self.assertTrue(text.startswith("\ufeff"))
        self.assertNotIn("\n", text.replace("\r\n", ""))
        node = parse(text[1:])
        self.assertEqual(read_properties(node), values)
        self.assertFalse(prop(node, "Güç"))
        self.assertEqual(one(one(prop(node, "Not"), "effects"), "hide")[1], "yes")
        self.assertEqual(field(node, "MPN"), "RS-05K104JT")
        self.assertEqual(field(one(node, "symbol"), "Unit field"), "keep")
        self.assertIn('(property "KPM Alternatives" "[]")', text)

    def test_preserves_fields_from_a_drawing_not_shown_in_the_form(self):
        text = update_properties(SYMBOL, {"Paket": "0805"}, original={"Güç": "125 mW"})
        self.assertEqual(read_properties(parse(text)), {"Tolerans": "%5", "Paket": "0805"})
        self.assertEqual(update_properties(SYMBOL, {}, original={}), SYMBOL)
        derived = '(symbol "B" (extends "A"))'
        added = update_properties(derived, {"Güç": "0,5 W"})
        self.assertEqual(field(parse(added), "Güç"), "0,5 W")
        self.assertTrue(added.startswith(derived[:-1]))

    def test_validates_rows_before_duplicate_keys_can_be_lost(self):
        self.assertEqual(validate_properties([(" ", ""), (" Güç ", "1 W")]), {"Güç": "1 W"})
        for rows in ([("GÜÇ", "1 W"), ("güç", "2 W")], [("İsim", "1"), ("isim", "2")],
                     [("", "1 W")], [("A\nB", "2")], [("A", "\x00")], [("A",)], [("A", None)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                validate_properties(rows)
        for key in (" mPn ", "KPM Alternatives", "ki_keywords", "KPY_ID", "3D Model", "Reference",
                    "DigiKey", "Mouser", "LCSC", "Manufacturer", "Footprint", "Value",
                    "Datasheet", "Part Code", "Description"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                update_properties(SYMBOL, {key: "do not overwrite"})

    def test_reject_ambiguous_source_and_non_symbol(self):
        with self.assertRaises(ValueError):
            update_properties('(symbol "R" (property "A" "1") (property "a" "2"))', {"a": "3"})
        with self.assertRaises(ValueError):
            update_properties('(footprint "Pkg")', {"A": "1"})
