"""KiCad Manager — schematic parts."""

from pathlib import Path
import json
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from .catalog_data import FIELDS, IMPORT_FIELDS, MAKER_ALIASES, TECH, TECH_ALIASES
from .common import kicad_cli


def read_schematic_parts(schematic, category):
    cli = kicad_cli()
    with tempfile.TemporaryDirectory(prefix="kicad-import-") as folder:
        output = Path(folder) / "parts.xml"
        subprocess.run(
            [str(cli), "sch", "export", "netlist", "--format", "kicadxml",
             "--output", str(output), str(schematic)],
            check=True, timeout=45, capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        components = ET.parse(output).findall("./components/comp")
    rows = {}
    for component in components:
        ref = component.get("ref", "")
        properties = {p.get("name", "") for p in component.findall("./property")}
        if not ref or ref.startswith("#") or "exclude_from_bom" in properties:
            continue
        fields = {
            re.sub(r"[^a-z0-9]", "", f.get("name", "").casefold()): (f.text or "").strip()
            for f in component.findall("./fields/field")
        }
        source = component.find("libsource")
        library, part = (source.get("lib", ""), source.get("part", "")) if source is not None else ("", "")
        values = {
            "category": category,
            "resistance": (component.findtext("value") or "").strip(),
            "symbol": f"{library}:{part}" if library and part else "",
            "footprint": (component.findtext("footprint") or "").strip(),
            "description": fields.get("description") or (source.get("description", "") if source is not None else ""),
            "datasheet": fields.get("datasheet") or (component.findtext("datasheet") or "").strip(),
        }
        for name, aliases in IMPORT_FIELDS.items():
            values[name] = next((fields[a] for a in aliases if fields.get(a)), "")
        values["maker"] = next((fields[a] for a in MAKER_ALIASES if fields.get(a)), "")
        for name, aliases in TECH_ALIASES.items():
            values[name] = next((fields[a] for a in aliases if fields.get(a)), "")
        key = (
            tuple(values[column] for column, _ in FIELDS),
            values["maker"],
            tuple(values[k] for k in TECH),
        )
        rows.setdefault(key, (values, []))[1].append(ref)
    return list(rows.values())


def catalog_part_keys(connection):
    keys = set()
    for row in connection.execute(
        "SELECT r.id, r.resistance, COALESCE(s.symbol, r.symbol), COALESCE(s.footprint, r.footprint), "
        "r.mpn, r.lcsc, r.mouser, r.digikey, r.technical_data FROM resistors r LEFT JOIN catalog_part_sources s ON s.id = r.id"
    ):
        keys.add(("id", row[0].casefold()))
        part = dict(zip(
            ("resistance", "symbol", "footprint", "mpn", "lcsc", "mouser", "digikey"), row[1:]
        ))
        try:
            technical = json.loads(row[-1] or "{}")
        except ValueError:
            technical = {}
        if isinstance(technical, dict):
            part.update({key: technical.get(key) for key in TECH})
        keys.update(schematic_part_keys(part))
    return keys


def schematic_part_keys(part):
    ids = {(field, part[field].strip().casefold()) for field in ("mpn", "lcsc", "mouser", "digikey") if part[field].strip()}
    fields = ("resistance", "symbol", "footprint", *TECH)
    return ids or {("geometry", *(str(part[key]).strip().casefold() if part.get(key) is not None else ""
                                 for key in fields))}


def import_status(part, keys):
    symbol = part["symbol"]
    if not symbol or not part["resistance"]:
        return "Değer veya sembol eksik"
    if ":Parts/" in symbol:
        return ("Zaten kayıtlı" if ("id", symbol.split(":Parts/", 1)[1].casefold()) in keys
                else "Veritabanı sembolü · kaynak katalog gerekli")
    if schematic_part_keys(part) & keys:
        return "Zaten kayıtlı"
    return ""
