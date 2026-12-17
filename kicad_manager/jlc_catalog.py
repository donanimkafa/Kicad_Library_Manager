"""Match an LCSC part and update only explicitly selected catalog assets."""

from contextlib import closing
import sqlite3

from .catalog_data import FIELDS
from .catalog_records import read_record, save_record
from .common import need, norm


def find_existing(database, row):
    code, mpn = norm(row.values["lcsc"]), norm(row.values.get("mpn"))
    need(code, "LCSC kodu gerekli.")
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        matches = [(ipn, norm(lcsc)) for ipn, lcsc, part in db.execute(
            "SELECT id, lcsc, mpn FROM resistors WHERE lcsc <> '' OR mpn <> ''")
            if norm(lcsc) == code or (mpn and norm(part) == mpn)]
        if not matches:
            return None
        need(len(matches) == 1, "LCSC kodu veya MPN birden fazla kayda karşılık geliyor. Kataloğu kontrol edin.")
        ipn, previous_code = matches[0]
        need(not previous_code or code == previous_code, f"{ipn} kaydında farklı bir LCSC kodu var.")
        return ipn, read_record(db, ipn)


def replace_existing(database, row, existing, category, *, include_model):
    """Commit a confirmed replacement against the snapshot shown to the user."""
    need(existing and existing == find_existing(database, row),
         "Katalog kaydı değişti. Hedefi yeniden kontrol edin.")
    ipn, snapshot = existing
    values = dict(zip((key for key, _ in FIELDS), snapshot))
    if not values["lcsc"].strip():
        values["lcsc"] = row.values["lcsc"]
    values["symbol"] = row.values["symbol"]
    assets = {"symbol": row.local_symbol}
    preserve = set()
    if row.values["footprint"]:
        values["footprint"] = row.values["footprint"]
        assets["footprint"] = row.local_fp.parent
    else:
        preserve.add("footprint")
    if include_model:
        values["model_3d"] = row.values.get("model_3d", "")
    else:
        preserve.add("model_3d")
    values["category"] = values["category"] or category.strip()
    return save_record(
        database, None, ipn, snapshot, [values[key] for key, _ in FIELDS],
        snapshot[-1], snapshot[-2], None, project_assets=assets, preserve_assets=preserve)
