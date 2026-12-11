import unittest
from unittest.mock import patch

from kicad_manager import suppliers


class SupplierTests(unittest.TestCase):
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
