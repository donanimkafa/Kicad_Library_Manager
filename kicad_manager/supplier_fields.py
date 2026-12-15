"""Map supplier data and unambiguous installed KiCad symbols to catalog fields."""

import re
from .catalog_assets import read_symbol_nodes
from .sexpr import parse, prop


def symbol_defaults(directory, entries, mpn):
    names = [mpn.casefold()]
    # ST uses x for the temperature grade in these KiCad symbols.
    stm = re.fullmatch(r"(STM32[A-Z0-9]+[A-Z])[0-9](?:TR)?", mpn, re.I)
    if stm:
        names.append(stm[1].casefold() + "x")
    for name in names:
        matches = [ref for ref in entries if ref.partition(":")[2].casefold() == name]
        if not matches:
            continue
        if len(matches) != 1:
            break
        alias, symbol = matches[0].split(":", 1)
        path = directory / (alias + ".kicad_sym")
        nodes = read_symbol_nodes(path, path.stat().st_mtime_ns)
        result = {"symbol": matches[0]}
        seen = set()
        while symbol in nodes and symbol not in seen:
            seen.add(symbol)
            node = parse(nodes[symbol])
            for field in ("Footprint", "Datasheet", "Description"):
                item = prop(node, field)
                if item and item[2]:
                    result.setdefault(field.lower(), str(item[2]))
            symbol = next((item[1] for item in node if isinstance(item, list) and item[0] == "extends"), "")
        if alias.startswith("MCU_ST_") and result.get("description", "").startswith("STMicroelectronics "):
            result["maker"] = "STMicroelectronics"
        return result
    return {}


def product_fields(product, supplier):
    values = {supplier: product.code, "mpn": product.mpn, "resistance": product.mpn,
              "maker": product.details.get("Üretici"), "description": product.description,
              "datasheet": product.datasheet}
    return {key: value.strip() for key, value in values.items() if isinstance(value, str) and value.strip()}

def matching_parts(records, field, product):
    def normalized(value):
        return (value or "").strip().casefold()

    code, mpn = normalized(product.code), normalized(product.mpn)
    return [key for key, row in records if
            (code and normalized(row[field]) == code) or (mpn and normalized(row["mpn"]) == mpn)]
