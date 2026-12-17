"""Editing a model placement must leave the physical footprint untouched."""

from unittest import TestCase

from kicad_manager.model_pose import read_pose, validate_pose, with_pose


FOOTPRINT = """(footprint "R0805"
  (pad "1" smd rect (at -0.95 0 90) (size 1 1.5) (layers "F.Cu"))
  (model "${KIPRJMOD}/models/R0805.step"
    (offset (xyz -0.95  0.000 0))
    (scale (xyz 1 1.1 1))
    (rotate (xyz 0 1.5e-2 -90)) ; keep comment
  )
  (model "other.step" (offset (xyz -0.95 0 0)) (rotate (xyz 0 0 -90)))
)
"""


class ModelPoseTests(TestCase):
    def test_moves_first_model_preserving_all_other_source_text(self):
        original = "\ufeff" + FOOTPRINT.replace("\n", "\r\n")
        self.assertEqual(read_pose(original), (-.95, 0, 0, 0, .015, -90))
        changed = with_pose(original, ("0,25", "0", "0.01", "-15", ".015", "90"))
        expected = original.replace("-0.95  0.000 0", "0.25  0.000 0.01")
        expected = expected.replace("0 1.5e-2 -90", "-15 1.5e-2 90")
        self.assertEqual(changed, expected)
        self.assertEqual(read_pose(changed), (.25, 0, .01, -15, .015, 90))
        self.assertEqual(with_pose(changed, read_pose(changed)), changed)

    def test_missing_clauses_are_inserted_only_when_needed(self):
        bare = '(footprint "R" (model "R.step"))'
        self.assertEqual(read_pose(bare), (0,) * 6)
        self.assertEqual(with_pose(bare, (0,) * 6), bare)
        values = (1, 2, .0000001, -90, 20, 180)
        result = with_pose(bare, values)
        self.assertIn("(offset (xyz 1 2 0.0000001)) (rotate (xyz -90 20 180))", result)
        self.assertEqual(read_pose(result), values)
        scaled = '(footprint "R" (model "R.step" (scale (xyz 2 2 2))))'
        moved = with_pose(scaled, (0, 1, 0, 0, 0, 0))
        self.assertNotIn("(rotate", moved)
        self.assertIn("(offset (xyz 0 1 0)) (scale (xyz 2 2 2))", moved)
        rotated = with_pose(moved, (0, 1, 0, 0, 0, 90))
        self.assertIn("(scale (xyz 2 2 2)) (rotate (xyz 0 0 90))", rotated)
        self.assertEqual(read_pose(with_pose(rotated, (0,) * 6)), (0,) * 6)

    def test_invalid_or_legacy_transform_never_gets_silently_rewritten(self):
        for clause in ("(at (xyz 1 0 0))", "(offset (xyz 3 4))", "(rotate 0 0 0)",
                       "(offset (xyz 1 2 3)) (offset (xyz 4 5 6))", "(rotate (xyz NaN 0 0))",
                       '(offset (xyz 0 "1" 2))', "(rotate (xyz 3 (a) 5))"):
            text = f'(footprint "R" (model "R.step" {clause}))'
            with self.subTest(clause=clause):
                with self.assertRaises(ValueError):
                    read_pose(text)
                with self.assertRaises(ValueError):
                    with_pose(text, (1,) * 6)
        for text in ('(footprint "R")', '(footprint "R" (model ""))', '(symbol "R")', '()'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                read_pose(text)

    def test_validate_turkish_decimal_inputs_and_bounds(self):
        self.assertEqual(validate_pose((" 1,2 ", "-.25", "+0.5", "-90", "1e-2", "360")),
                         (1.2, -.25, .5, -90, .01, 360))
        for value in ("", "0,1.5", "1_000", "90°", "1 2", "1e999", 10001, float("nan"), float("inf"), None):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "Y konumu"):
                validate_pose((0, value, 0, 0, 0, 0))
        with self.assertRaisesRegex(ValueError, "Z dönüşü"):
            validate_pose((0, 0, 0, 0, 0, -3601))
        for values in (None, "123456", (), (1,) * 5, (2,) * 7):
            with self.subTest(values=values), self.assertRaises(ValueError):
                validate_pose(values)
