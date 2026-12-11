import unittest

from kicad_manager.package_matching import package_candidates
from kicad_manager.suppliers import Product


class PackageMatchingTests(unittest.TestCase):
    def candidates(self, package, entries, description=""):
        product = Product("C1", "", description, 0, {"Package / Case": package})
        return package_candidates(product, entries)[1]

    def test_metric_passive_uses_component_type(self):
        entries = ["C:C_0603_1608Metric", "Resistor_SMD:R_0603_1608Metric",
                   "Resistor_SMD:R_0201_0603Metric"]
        self.assertEqual(self.candidates("0603 Metric", entries, "Chip Resistor"), entries[2:])

    def test_pin_count_body_and_exposed_pad(self):
        entries = ["SO:SOIC-8_3.9x4.9mm", "SO:SOIC-8-1EP_3.9x4.9mm",
                   "SO:SOIC-8_5x6mm", "SO:SOIC-80_3.9x4.9mm"]
        self.assertEqual(self.candidates("8-SOIC (3.9x4.9)", entries), entries[:2])

    def test_sot_variant_in_description(self):
        entries = ["TO:SOT-23", "TO:SOT-23-5", "TO:SOT-23-6", "TO:SOT-223"]
        self.assertEqual(self.candidates("", entries, "Regulator SOT-23-5"), entries[1:2])

    def test_packaging_is_not_a_package(self):
        self.assertEqual(self.candidates("Tape & Reel", ["TO:SOT-23"]), [])
