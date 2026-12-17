"""Record snapshots and lossless edits for catalog forms."""

from contextlib import closing, nullcontext
import json
import sqlite3

from .catalog_assets import collect_catalog_assets, require_catalog_assets, staged_catalog_assets
from .catalog_data import FIELDS, duplicate_code, next_ipn, remember_part_sources, set_manufacturer


def read_record(connection, ipn):
    columns = ", ".join("r." + name for name, _ in FIELDS)
    has_makers = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'kpm_manufacturers'"
    ).fetchone()
    maker = "COALESCE(m.manufacturer, '')" if has_makers else "''"
    join = "LEFT JOIN kpm_manufacturers m ON m.id = r.id" if has_makers else ""
    return connection.execute(
        f"SELECT {columns}, r.technical_data, {maker} FROM resistors r {join} WHERE r.id = ?", (ipn,)
    ).fetchone()


def merge_technical(original, edited_keys, values):
    try:
        previous = json.loads(original or "{}")
    except (ValueError, TypeError):
        previous = None
    if not isinstance(previous, dict):
        if not values:
            return original or "{}"
        raise ValueError("Mevcut teknik veri okunamadı. Teknik alanlar değiştirilemedi.")
    merged = {key: value for key, value in previous.items() if key not in edited_keys}
    merged.update(values)
    return original if previous == merged and original else json.dumps(merged, ensure_ascii=False)


def current_record(connection, ipn, expected):
    row = read_record(connection, ipn)
    if row is None or row != expected:
        raise ValueError("Parça başka bir işlemde değişti veya silindi. Yeniden açın.")
    return row


def delete_record(database, ipn, expected):
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")
        current_record(connection, ipn, expected)
        connection.execute("DELETE FROM resistors WHERE id = ?", (ipn,))


def save_record(database, category, ipn, expected, values, maker, technical_json, supplier_mpn, *,
                project_assets=None, preserve_assets=(), picked_libraries=None):
    """Commit the record and its managed assets together, using the loaded row as the edit token."""
    columns = ", ".join(column for column, _ in FIELDS)
    missing = set()
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        if category is None:
            connection.execute("INSERT OR IGNORE INTO categories(name) VALUES (?)", (values[0],))
        elif not connection.execute("SELECT 1 FROM categories WHERE name = ?", (category,)).fetchone():
            raise sqlite3.DatabaseError("Parça grubu değişti. Kataloğu yeniden açın.")
        part = dict(zip((column for column, _ in FIELDS), values))
        original = part.copy()
        fields = ("symbol", "footprint", "model_3d")
        codes = ("mpn", "lcsc", "mouser", "digikey")
        saved = None
        if ipn:
            row = current_record(connection, ipn, expected)
            saved = dict(zip((column for column, _ in FIELDS), row))
        if project_assets is not None and not ipn and not any(part[k] for k in codes):
            match = connection.execute(
                "SELECT r.id FROM resistors r LEFT JOIN catalog_part_sources s ON r.id=s.id "
                "WHERE r.resistance=? AND COALESCE(NULLIF(s.symbol,''),r.symbol)=? "
                "AND COALESCE(NULLIF(s.footprint,''),r.footprint)=? AND r.mpn='' LIMIT 1",
                (part["resistance"], part["symbol"], part["footprint"])).fetchone()
            if match:
                raise ValueError(f"Aynı değer ve çizimler mevcut ({match[0]}).")
        changed_codes = {key: part[key] for key in codes if saved is None or part[key] != saved[key]}
        duplicate = duplicate_code(connection, changed_codes, ipn)
        if duplicate:
            raise ValueError(duplicate)
        picked = {key: entry for key, entry in (picked_libraries or {}).items()
                  if key in ("symbol", "footprint") and entry.ref == part[key]}
        change_assets = (saved is None or project_assets is not None or bool(picked)
                         or any(part[key] != saved[key] for key in fields))
        new_record = not ipn
        if new_record:
            mpn = original["mpn"] if original["mpn"] == supplier_mpn else ""
            ipn = next_ipn(connection, original["category"], original["resistance"],
                           original["footprint"], original["symbol"], mpn=mpn)
        with (staged_catalog_assets(database, connection) if change_assets else nullcontext()) as stage:
            if change_assets:
                part["id"] = ipn
                options = {"project_assets": project_assets} if project_assets is not None else {}
                if picked:
                    options["picked_libraries"] = picked
                if preserve_assets:
                    if not saved or any(k not in ("footprint", "model_3d") or saved[k] != part[k] for k in preserve_assets):
                        raise ValueError("Korunacak çizim bağlantısı değişti.")
                    options["preserve"] = preserve_assets
                missing = collect_catalog_assets(database, part, connection=connection, destination=stage, **options)
                require_catalog_assets(missing, explicit_model=bool(original["model_3d"]))
            values = [part[column] for column, _ in FIELDS]
            if not new_record:
                assignments = ", ".join(f"{column} = ?" for column, _ in FIELDS)
                connection.execute(
                    f"UPDATE resistors SET {assignments}, technical_data = ? WHERE id = ?",
                    (*values, technical_json, ipn)
                )
            else:
                placeholders = ", ".join("?" for _ in range(len(values) + 2))
                connection.execute(
                    f"INSERT INTO resistors (id, {columns}, technical_data) VALUES ({placeholders})",
                    (ipn, *values, technical_json),
                )
            set_manufacturer(connection, ipn, maker)
            remember_part_sources(connection, ipn, original, part)
            snapshot = read_record(connection, ipn)
    return ipn, snapshot, missing
