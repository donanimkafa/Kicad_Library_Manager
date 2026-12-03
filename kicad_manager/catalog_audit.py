"""KiCad Manager — catalog audit."""

from contextlib import closing
from pathlib import Path
import os
import re
import sqlite3

from .storage_layout import asset_root
from .catalog_paths import portable_env
from .library_tables import expand
from .catalog_assets import footprint_model_references, read_symbol_nodes
from .kicad_assets import asset_source_path, find_asset_library


def audit_catalog(database):
    standard = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "KiCad" / "10.0" / "share" / "kicad"
    assets = asset_root(database.parent)
    catalog_env, _ = portable_env(database)
    issues = []
    aliases = {}
    codes = {}
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        if connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'catalog_libraries'").fetchone():
            aliases = {alias: (kind, filename) for alias, kind, filename in connection.execute(
                "SELECT alias, kind, filename FROM catalog_libraries"
            )}
        available = {row[1] for row in connection.execute("PRAGMA table_info(resistors)")}
        optional = ("category", "model_3d", "mpn", "lcsc", "mouser", "digikey")
        columns = ", ".join(field if field in available else "''" for field in optional)
        records = connection.execute(f"SELECT id, symbol, footprint, {columns} FROM resistors ORDER BY id").fetchall()
    for ipn, symbol, footprint, category, model, mpn, lcsc, mouser, digikey in records:
        for label, value in zip(("MPN", "LCSC", "Mouser", "DigiKey"), (mpn, lcsc, mouser, digikey)):
            if value.strip():
                codes.setdefault((label, value.strip().casefold()), []).append((ipn, category, value.strip()))
        if not any(value.strip() for value in (mpn, lcsc, mouser, digikey)):
            issues.append(("Bilgi", ipn, category, "MPN ve tedarikçi kodları boş."))
        footprint_file = None
        for ref, kind, label in ((symbol, "symbols", "Sembol"), (footprint, "footprints", "Footprint")):
            if not ref:
                issues.append(("Hata" if kind == "symbols" else "Uyarı", ipn, category, f"{label} alanı boş."))
                continue
            if not re.fullmatch(r"[^:/\\]+:[^:/\\]+", ref):
                issues.append(("Uyarı", ipn, category, f"{label} referansı yerel olarak doğrulanamadı: {ref}"))
                continue
            alias, name = ref.split(":", 1)
            bound = aliases.get(alias)
            if bound:
                stored_kind, filename = bound
                library = assets / kind / filename if stored_kind == kind and Path(filename).name == filename else None
            else:
                library = find_asset_library(alias, kind, None, standard)
            if kind == "symbols":
                if not library or not library.is_file():
                    issues.append(("Uyarı", ipn, category, f"Sembol kütüphanesi bu bilgisayarda bulunamadı: {ref}"))
                else:
                    try:
                        if name not in read_symbol_nodes(library, library.stat().st_mtime_ns):
                            issues.append(("Hata", ipn, category, f"Sembol kütüphanede bulunamadı: {ref}"))
                    except (OSError, UnicodeError):
                        issues.append(("Hata", ipn, category, f"Sembol dosyası okunamadı: {ref}"))
            else:
                candidate = library / f"{name}.kicad_mod" if library else None
                if candidate and candidate.is_file():
                    footprint_file = candidate
                else:
                    issues.append(("Uyarı", ipn, category, f"Footprint bu bilgisayarda bulunamadı: {ref}"))
        model_paths = {}
        if model:
            model_paths[model] = database.parent
        if footprint_file:
            try:
                references = footprint_model_references(footprint_file.read_bytes())
                model_paths.update((uri, None) for uri in references)
                if not references:
                    issues.append(("Bilgi", ipn, category, "Footprint içinde 3B model tanımlanmamış."))
            except (OSError, UnicodeError):
                issues.append(("Hata", ipn, category, "Footprint dosyası okunamadı."))
        for uri, base in model_paths.items():
            if "${KIPRJMOD}" in uri and base is None:
                issues.append(("Bilgi", ipn, category, f"3B model yolu projeye bağlı: {uri}"))
                continue
            managed = expand(uri, catalog_env, database.parent)
            file = managed if managed.is_file() else asset_source_path(uri, base, standard)
            if not file or not file.is_file():
                issues.append(("Uyarı", ipn, category, f"3B model dosyası bulunamadı: {uri}"))
    for (label, _), matches in codes.items():
        if len(matches) > 1:
            for ipn, category, value in matches:
                others = ", ".join(other for other, _, _ in matches if other != ipn)
                issues.append(("Uyarı", ipn, category, f"Aynı {label} ({value}) başka kayıtlarda da var: {others}"))
    return len(records), sorted(issues, key=lambda issue: (("Hata", "Uyarı", "Bilgi").index(issue[0]), issue[1], issue[3]))
