"""Conservative, directional screening of replacement candidates. No persistence."""
from dataclasses import dataclass
from decimal import Decimal
import re

from .catalog_data import ipn_token

FAMILIES = {
    "Direnç": ("DIRENC", "DIRENCLER", "RESISTOR", "RESISTORS"),
    "Kondansatör": ("KONDANSATOR", "KONDANSATORLER", "CAPACITOR", "CAPACITORS"),
}
RULES = {
    "Direnç": (("tolerance", "Tolerans", "%", -1), ("power", "Güç", "W", 1),
               ("tcr", "TCR", "ppm/°C", -1), ("voltage", "Gerilim", "V", 1)),
    "Kondansatör": (("tolerance", "Tolerans", "%", -1), ("voltage", "Gerilim", "V", 1),
                     ("dielectric", "Dielektrik", "", 0)),
}
SCALES = {"": 0, "R": 0, "p": -12, "n": -9, "u": -6, "m": -3, "k": 3, "K": 3, "M": 6, "G": 9}


def family(part):
    template = part.get("template")
    if template in RULES:
        return template
    if template and template != "Boş kategori":
        return None
    token = ipn_token(part.get("category") or "")
    return next((name for name, aliases in FAMILIES.items() if token in aliases), None)


def nominal(value, kind):
    text = str(value).strip().replace(",", ".").replace("µ", "u").replace("μ", "u")
    if kind == "Direnç":
        text = re.sub(r"(?i)(?:ohms?|Ω)$", "", text).strip()
        prefixes = "mRkKMG"
    else:
        prefixes = "pnum"
        if not text.endswith("F") and not any(c in text for c in prefixes):
            return None
        text = text.removesuffix("F").strip()
    match = re.fullmatch(r"(\d+(?:\.\d+)?|\.\d+)\s*([" + prefixes + r"]?)", text)
    if match:
        number, prefix = match.groups()
    else:
        match = re.fullmatch(r"(\d+)([" + prefixes + r"])(\d+)", text)
        if not match:
            return None
        whole, prefix, fraction = match.groups()
        number = whole + "." + fraction
    result = Decimal(number).scaleb(SCALES[prefix])
    return result if result or kind == "Direnç" else None


def rating(value, unit):
    text = str(value or "").strip()
    if not unit:
        return text.upper() if text and text.upper() not in ("-", "N/A", "UNKNOWN", "?") else None
    text = text.removesuffix(unit).strip().removeprefix("±").replace(",", ".")
    if not re.fullmatch(r"\d+(?:\.\d+)?|\.\d+", text):
        return None
    number = Decimal(text)
    return number if number > 0 else None


@dataclass(frozen=True)
class Candidate:
    key: object
    comparisons: tuple
    missing: tuple
    exact: int


def suggest(parts, key):
    base = parts[key]
    kind = family(base)
    if not kind:
        return [], "Otomatik tarama direnç ve kondansatör kategorilerini destekliyor."
    value = nominal(base.get("resistance"), kind)
    footprint = base.get("original_footprint") or base.get("footprint")
    if value is None or not footprint or not all(footprint.partition(":")[::2]):
        return [], "Değeri ve Kütüphane:Footprint bilgisini kontrol edin."
    matches = []
    for other, part in parts.items():
        if other == key or part.get("archived") or family(part) != kind:
            continue
        if (part.get("original_footprint") or part.get("footprint")) != footprint:
            continue
        if nominal(part.get("resistance"), kind) != value:
            continue
        a, b = (str(p.get("mpn") or "").strip().casefold() for p in (base, part))
        if a and a == b:
            continue
        missing, compared, exact = [], [], 0
        for field, label, unit, direction in RULES[kind]:
            left, right = (rating(p.get(field), unit) for p in (base, part))
            if left is None or right is None:
                missing.append(label)
                continue
            if left != right and (not direction or (right - left) * direction < 0):
                break
            exact += int(left == right)
            compared.append(f"{label}  {left} → {right} {unit}".strip())
        else:
            matches.append(Candidate(other, tuple(compared), tuple(missing), exact))
    matches.sort(key=lambda m: (len(m.missing), -m.exact, str(parts[m.key].get("mpn") or "")))
    return matches, "" if matches else "Aynı değer ve footprint ile bilinen teknik koşulları karşılayan aday bulunamadı."


def demo_parts():
    base = dict(category="Direnç", resistance="10 kΩ", footprint="R:R_0603", power=0.1,
                tolerance=1, tcr=100, voltage=50, library="Örnek veriler")
    return {key: dict(base, id=key, mpn=key, **changes) for key, changes in (
        ("R-REF", {}), ("R-A", {"resistance": "10000 Ω", "power": 0.125}),
        ("R-B", {"tcr": None}), ("R-C", {"tolerance": 5}), ("R-D", {"footprint": "R:R_0805"}))}
