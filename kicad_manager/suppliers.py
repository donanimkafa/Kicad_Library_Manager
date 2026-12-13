"""Supplier keyword searches. Rows contain supplier code, MPN, description and stock."""

from dataclasses import dataclass, field
from html.parser import HTMLParser
from io import BytesIO
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class SearchError(Exception):
    pass


@dataclass
class Product:
    code: str
    mpn: str
    description: str
    stock: int | str | None
    details: dict = field(default_factory=dict)
    image_url: str = ""
    product_url: str = ""
    datasheet: str = ""

    def summary(self):
        return self.code, self.mpn, self.description, self.stock


class ProductPhotoParser(HTMLParser):
    url = ""

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "meta" and values.get("property") == "og:image" and not self.url:
            self.url = values.get("content", "")


def download(url, limit, *, accept):
    if not url.startswith("https://"):
        raise SearchError("Görsel adresi desteklenmiyor.")
    headers = {"User-Agent": "KiCadLibraryManager/2.9.0-beta.1", "Accept": accept}
    with urlopen(Request(url, headers=headers), timeout=12) as reply:
        if accept == "image/*" and reply.headers.get_content_type() == "text/html":
            raise SearchError("Tedarikçi görsel adresinde bir web sayfası döndürdü.")
        data = reply.read(limit + 1)
    if len(data) > limit:
        raise SearchError("Görsel kaynağı çok büyük.")
    return data


def product_photo(product):
    from PIL import Image

    url = product.image_url
    if not url and product.product_url.startswith("https://www.lcsc.com/product-detail/"):
        parser = ProductPhotoParser()
        parser.feed(download(product.product_url, 4_000_000, accept="text/html").decode("utf-8", errors="replace"))
        url = parser.url
    if not url:
        raise SearchError("Tedarikçi ürün görseli paylaşmamış.")
    with Image.open(BytesIO(download(url, 8_000_000, accept="image/*"))) as image:
        if image.width * image.height > 20_000_000:
            raise SearchError("Görsel boyutu çok büyük.")
        image.thumbnail((300, 200))
        return image.convert("RGBA")


def request_json(url, payload=None, *, headers=None, form=False):
    headers = {"Accept": "application/json", "User-Agent": "KiCadLibraryManager/2.9.0-beta.1", **(headers or {})}
    data = None
    if payload is not None:
        if form:
            data = urlencode(payload).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            data = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
    try:
        with urlopen(Request(url, data=data, headers=headers), timeout=15) as reply:
            return json.load(reply)
    except HTTPError as error:
        raise SearchError(f"Servis HTTP {error.code} döndürdü.") from None
    except (URLError, OSError):
        raise SearchError("Bağlantı kurulamadı veya süre doldu.") from None


def mouser(query, credentials):
    key = credentials.get("MOUSER_API_KEY")
    if not key:
        raise SearchError("Ana menüde API Ayarları’na Mouser anahtarını girin.")
    result = request_json("https://api.mouser.com/api/v1/search/keyword?" + urlencode({"apiKey": key}),
                          {"SearchByKeywordRequest": {"keyword": query, "records": 25, "startingRecord": 0}})
    if result.get("Errors"):
        raise SearchError("Mouser isteği reddetti. Search API yetkisini ve kotayı kontrol edin.")
    rows = []
    for part in result["SearchResults"]["Parts"]:
        details = {"Üretici": part.get("Manufacturer"), "Kategori": part.get("Category"),
                   "Yaşam döngüsü": part.get("LifecycleStatus"), "Minimum sipariş": part.get("Min")}
        for attr in part.get("ProductAttributes") or []:
            details[attr.get("AttributeName")] = attr.get("AttributeValue")
        rows.append(Product(part.get("MouserPartNumber"), part.get("ManufacturerPartNumber"),
                            part.get("Description"), part.get("Availability"), details,
                            part.get("ImagePath") or "", part.get("ProductDetailUrl") or "",
                            part.get("DataSheetUrl") or ""))
    return rows


def digikey(query, credentials):
    client = credentials.get("DIGIKEY_CLIENT_ID")
    secret = credentials.get("DIGIKEY_CLIENT_SECRET")
    if not client or not secret:
        raise SearchError("Ana menüde API Ayarları’na DigiKey Client ID ve Client Secret girin.")
    token = request_json("https://api.digikey.com/v1/oauth2/token",
                         {"grant_type": "client_credentials", "client_id": client, "client_secret": secret},
                         form=True)["access_token"]
    result = request_json("https://api.digikey.com/products/v4/search/keyword",
                          {"Keywords": query, "Limit": 25, "Offset": 0},
                          headers={"X-DIGIKEY-Client-Id": client, "Authorization": "Bearer " + token})
    rows = []
    for part in result["Products"]:
        variants = part.get("ProductVariations") or [{}]
        for variant in variants:
            details = {"Üretici": (part.get("Manufacturer") or {}).get("Name"),
                       "Paketleme": (variant.get("PackageType") or {}).get("Name"),
                       "Ayrıntılı açıklama": (part.get("Description") or {}).get("DetailedDescription")}
            for param in part.get("Parameters") or []:
                details[param.get("ParameterText")] = param.get("ValueText")
            rows.append(Product(variant.get("DigiKeyProductNumber"), part.get("ManufacturerProductNumber"),
                         (part.get("Description") or {}).get("ProductDescription"),
                         variant.get("QuantityAvailableforPackageType"), details,
                         part.get("PhotoUrl") or "", part.get("ProductUrl") or "", part.get("DatasheetUrl") or ""))
    return rows


def lcsc(query, credentials):
    result = request_json("https://jlcsearch.tscircuit.com/api/search?" + urlencode({"q": query, "limit": 25}))
    rows = []
    for row in result["components"]:
        code = "C" + str(row["lcsc"]).upper().removeprefix("C")
        details = {"Üretici": row.get("manufacturer"), "Kılıf": row.get("package"), "Birim fiyat (USD)": row.get("price"),
                   "Stok kontrol tarihi": row.get("stock_checked_at")}
        rows.append(Product(code, row.get("mfr"), row.get("description"), row.get("stock"), details,
                            product_url=f"https://www.lcsc.com/product-detail/{code}.html",
                            datasheet=row.get("datasheet") or ""))
    return rows


SUPPLIERS = {"Mouser": mouser, "DigiKey": digikey, "LCSC (JLCSearch)": lcsc}
