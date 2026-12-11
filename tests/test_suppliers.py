import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from kicad_manager import suppliers
from kicad_manager.supplier_fields import product_fields, symbol_defaults


class SupplierTests(unittest.TestCase):
    def test_supplier_fields_and_unique_symbol(self):
        product = suppliers.Product("C123", "STM32F103C8T6TR", "MCU", 3,
                                    {"Üretici": "STMicroelectronics"}, datasheet="https://example.org/data.pdf")
        fields = product_fields(product, "lcsc")
        self.assertEqual((fields["lcsc"], fields["maker"], fields["resistance"], fields["datasheet"]),
                         ("C123", "STMicroelectronics", product.mpn, product.datasheet))
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "MCU.kicad_sym").write_text('(kicad_symbol_lib (symbol "Base" (property "Footprint" "P:Q"))'
                                                ' (symbol "STM32F103C8Tx" (extends "Base")))', encoding="utf8")
            ref = "MCU:STM32F103C8Tx"
            self.assertEqual(symbol_defaults(root, [ref], product.mpn), {"symbol": ref, "footprint": "P:Q"})
            self.assertEqual(symbol_defaults(root, [ref, "Other:STM32F103C8Tx"], product.mpn), {})
            self.assertEqual(symbol_defaults(root, [ref], "STM32F103CBT6"), {})
    @patch.object(suppliers, "request_json")
    def test_mouser(self, request):
        request.return_value = {"SearchResults": {"Parts": [{"MouserPartNumber": "A-1",
                                "ManufacturerPartNumber": "A", "Availability": "10 In Stock"}]}}
        self.assertEqual([part.summary() for part in suppliers.mouser("A", {"MOUSER_API_KEY": "test"})],
                         [("A-1", "A", None, "10 In Stock")])
        self.assertEqual(request.call_args.args[1]["SearchByKeywordRequest"]["keyword"], "A")
        request.return_value = {"Errors": [{"Message": "Invalid key"}]}
        with self.assertRaises(suppliers.SearchError):
            suppliers.mouser("A", {"MOUSER_API_KEY": "test"})

    @patch.object(suppliers, "request_json")
    def test_digikey_packaging(self, request):
        request.side_effect = [{"access_token": "test-token"}, {"Products": [{
            "ManufacturerProductNumber": "A", "ProductVariations": [
                {"DigiKeyProductNumber": "A-CT", "QuantityAvailableforPackageType": 0},
                {"DigiKeyProductNumber": "A-TR", "QuantityAvailableforPackageType": 2500}]}]}]
        rows = suppliers.digikey("A", {"DIGIKEY_CLIENT_ID": "test", "DIGIKEY_CLIENT_SECRET": "secret"})
        self.assertEqual([p.summary() for p in rows], [("A-CT", "A", None, 0), ("A-TR", "A", None, 2500)])
        self.assertEqual(request.call_args.kwargs["headers"]["Authorization"], "Bearer test-token")

    @patch.object(suppliers, "request_json")
    def test_jlcsearch(self, request):
        request.return_value = {"components": [{"lcsc": 25804, "mfr": "0603WAF1002T5E", "stock": None}]}
        product, = suppliers.lcsc("10k Ω", {})
        self.assertEqual(product.summary(), ("C25804", "0603WAF1002T5E", None, None))
        self.assertTrue(product.product_url.endswith("/C25804.html"))
        self.assertIn("q=10k+%CE%A9", request.call_args.args[0])
