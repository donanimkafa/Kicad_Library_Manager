"""KiCad Manager — catalog data."""

from contextlib import closing
from types import SimpleNamespace as NS
from uuid import uuid4
import hashlib
import json
import re
import sqlite3
import unicodedata

from .common import norm


def duplicate_code(connection, part, exclude_ipn=None):
    columns = ("mpn", "lcsc", "mouser", "digikey")
    targets = [
        (index, label, value)
        for index, label in enumerate(columns, 1)
        if (value := norm(part.get(label)))
    ]
    if not targets:
        return ""
    rows = connection.execute(
        "SELECT id, mpn, lcsc, mouser, digikey FROM resistors "
        "WHERE mpn <> '' OR lcsc <> '' OR mouser <> '' OR digikey <> ''"
    ).fetchall()
    for index, label, value in targets:
        for row in rows:
            if row[0] != exclude_ipn and norm(row[index]) == value:
                return f"{label.upper()} zaten {row[0]} kaydında var."
    return ""


FIELDS = (
    ("category", "Kategori"),
    ("resistance", "Değer"),
    ("symbol", "KiCad sembolü"),
    ("footprint", "KiCad footprint"),
    ("model_3d", "3B model"),
    ("part_code", "Parça kodu"),
    ("mpn", "Üretici parça no (MPN)"),
    ("lcsc", "LCSC kodu"),
    ("mouser", "Mouser kodu"),
    ("digikey", "DigiKey kodu"),
    ("description", "Açıklama"),
    ("datasheet", "Datasheet URL"),
)


TECHNICAL_TEMPLATES = {
    "Boş kategori": (),
    "Direnç": (("tolerance", "Tolerans (%)", float), ("power", "Anma gücü (W)", float),
               ("tcr", "TCR (ppm/°C)", float)),
    "Kondansatör": (("voltage", "Anma gerilimi (V)", float), ("tolerance", "Tolerans (%)", float),
                    ("dielectric", "Dielektrik", str)),
    "Konnektör": (("pins", "Pin sayısı", int), ("pitch", "Pin aralığı (mm)", float),
                  ("locking", "Kilit tipi", str)),
}


def ipn_token(value):
    normalized = unicodedata.normalize("NFKD", value.upper().replace("Ω", "").replace("Μ", "U"))
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Z0-9]+", "-", ascii_text).strip("-")


def next_ipn(connection, category, value, footprint, symbol, *, mpn=""):
    category_code = ipn_token(category)
    prefix = {
        "RESISTOR": "RES", "RESISTORS": "RES", "DIRENC": "RES", "DIRENCLER": "RES",
        "CAPACITOR": "CAP", "CAPACITORS": "CAP", "KONDANSATOR": "CAP", "KONDANSATORLER": "CAP",
    }.get(category_code, category_code or "PART")
    package = footprint.partition(":")[2]
    chip_size = re.search(r"(?:^|[_-])(\d{4})_\d{4}Metric(?:$|[_-])", package, re.IGNORECASE)
    package_code = chip_size[1] if chip_size else ipn_token(package)
    value_code = ipn_token(value) or ipn_token(symbol.partition(":")[2]) or "ITEM"
    base = "-".join(filter(None, (prefix, value_code, package_code)))
    if mpn:
        base = mpn if re.fullmatch(r"[a-zA-Z0-9_.+-]+", mpn) else ipn_token(mpn) or base
    ipn = base
    suffix = 2
    while connection.execute("SELECT 1 FROM resistors WHERE id = ? COLLATE NOCASE", (ipn,)).fetchone():
        ipn = f"{base}-{suffix:02d}"
        suffix += 1
    return ipn


def catalog_id(connection):
    row = connection.execute("SELECT id FROM catalog_identity").fetchone()
    if row:
        return row[0]
    identifier = uuid4().hex[:16]
    connection.execute("INSERT INTO catalog_identity VALUES (1, ?)", (identifier,))
    return identifier


def catalog_asset_reference(connection, kind, path, item):
    identifier = catalog_id(connection)
    label = ipn_token(path.stem).replace("-", "_")[:32] or "LIB"
    fingerprint = hashlib.sha256(path.name.encode("utf-8")).hexdigest()[:10]
    alias = f"KPY_{identifier}_{kind}_{label}_{fingerprint}"
    connection.execute(
        "INSERT OR IGNORE INTO catalog_libraries (alias, kind, filename) VALUES (?, ?, ?)",
        (alias, kind, path.name),
    )
    return f"{alias}:{item}"


def register_global_sources(connection, ipn, symbol, footprint, model):
    connection.execute("CREATE TABLE IF NOT EXISTS kpm_global_links(id TEXT PRIMARY KEY,symbol TEXT,footprint TEXT,model TEXT)")
    connection.execute("CREATE TRIGGER IF NOT EXISTS kpm_remove_links AFTER DELETE ON resistors BEGIN DELETE FROM kpm_global_links WHERE id=OLD.id; END")
    connection.execute("INSERT OR REPLACE INTO kpm_global_links VALUES (?,?,?,?)", (ipn, symbol, footprint, model))


def remember_part_sources(connection, ipn, original, mapped):
    if (original["symbol"], original["footprint"]) != (mapped["symbol"], mapped["footprint"]):
        previous = connection.execute(
            "SELECT symbol, footprint FROM catalog_part_sources WHERE id = ?", (ipn,)
        ).fetchone()
        refs = tuple(
            previous[index] if previous and original[field].startswith("KPY_") else original[field]
            for index, field in enumerate(("symbol", "footprint"))
        )
        connection.execute("INSERT OR REPLACE INTO catalog_part_sources VALUES (?, ?, ?)", (ipn, *refs))


TECH = ("voltage", "tolerance", "power", "dielectric", "tcr", "pins", "pitch", "locking")


def ensure_manufacturer_table(connection):
    """Create the auxiliary manufacturer table and cleanup trigger if missing."""
    connection.execute("CREATE TABLE IF NOT EXISTS kpm_manufacturers(id TEXT PRIMARY KEY, manufacturer TEXT NOT NULL)")
    connection.execute(
        "CREATE TRIGGER IF NOT EXISTS kpm_remove_maker AFTER DELETE ON resistors "
        "BEGIN DELETE FROM kpm_manufacturers WHERE id=OLD.id; END"
    )


def set_manufacturer(connection, ipn, maker):
    """Store or delete the manufacturer entry for the given part IPN."""
    ensure_manufacturer_table(connection)
    value = str(maker or "").strip()
    if value:
        connection.execute("INSERT OR REPLACE INTO kpm_manufacturers VALUES (?, ?)", (ipn, value))
    else:
        connection.execute("DELETE FROM kpm_manufacturers WHERE id = ?", (ipn,))


def registry_snapshot(database):
    from .native_parts import is_native, native_snapshot
    if is_native(database):
        return native_snapshot(database)
    with closing(sqlite3.connect(database)) as c:
        c.row_factory=sqlite3.Row
        ident=c.execute('SELECT id FROM catalog_identity').fetchone()
        cat=ident[0] if ident else 'local:'+str(database.resolve())
        parts={a['id']:dict(a) for a in c.execute('SELECT * FROM resistors')}
        libs={a['alias']:(a['kind'],a['filename']) for a in c.execute('SELECT * FROM catalog_libraries')}
        cats=[a[0] for a in c.execute('SELECT name FROM categories ORDER BY name COLLATE NOCASE')]
        templates = {}
        if any(row[1] == "template" for row in c.execute("PRAGMA table_info(categories)")):
            templates = {name.casefold(): template for name, template in c.execute("SELECT name,template FROM categories")}
        src={a[0]:(a[1],a[2]) for a in c.execute('SELECT * FROM catalog_part_sources')}
        names={a[0]:a[1] for a in c.execute("SELECT id,manufacturer FROM kpm_manufacturers")} if c.execute("SELECT 1 FROM sqlite_master WHERE name='kpm_manufacturers'").fetchone() else {}
    for k,p in parts.items():
        p['maker']=names.get(k,'')
        p['template'] = templates.get((p['category'] or '').casefold())
        if (p.get('footprint') or '').startswith('KPY_') and k in src:
            p['original_footprint'] = src[k][1]
        try:
            details = json.loads(p.get("technical_data") or "{}")
        except (ValueError, TypeError):
            continue
        if isinstance(details, dict):
            p.update({a: b for a, b in details.items() if a in TECH})
            if isinstance(details.get("kpm_part_name"), str):
                p["display_name"] = details["kpm_part_name"]
            if isinstance(details.get("kpm_properties"), dict):
                p["custom_properties"] = details["kpm_properties"]
    return NS(cat=cat,parts=parts,libs=libs,cats=cats,src=src)
