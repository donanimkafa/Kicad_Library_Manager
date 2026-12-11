"""KiCad Manager — catalog store."""

from contextlib import closing
from pathlib import Path
import json
import re
import shutil
import sqlite3
import tempfile

from .storage_layout import ASSET_FOLDERS, CENTRAL_DIR, LAYOUT_MARKER, asset_root, copy_assets
from .catalog_assets import (
    collect_category_symbol,
    collect_catalog_assets,
    flatten_catalog_assets,
    populate_category_footprints,
    populate_category_symbols,
    category_asset_stem,
    store_catalog_asset,
)
from .catalog_data import (
    catalog_asset_reference,
    catalog_id,
    ensure_manufacturer_table,
    ipn_token,
    remember_part_sources,
)
from .common import HOME, apply_files, file_atomic, kid, need, put, stamp
from .kicad_assets import find_asset_library
from .library_tables import project_library_table


def prepare_catalog(root, seed=None, connection_folder=None):
    root.mkdir(parents=True, exist_ok=True)
    database = root / "parts.sqlite"
    if not database.exists() and seed and seed.is_file():
        shutil.copy2(seed, database)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS resistors "
            "(id TEXT PRIMARY KEY, symbol TEXT NOT NULL, footprint TEXT NOT NULL, "
            "resistance TEXT NOT NULL, part_code TEXT NOT NULL)"
        )
        columns = {row[1] for row in connection.execute("PRAGMA table_info(resistors)")}
        for column, default in (
            ("category", "Resistors"), ("mpn", ""), ("lcsc", ""), ("datasheet", ""),
            ("mouser", ""), ("digikey", ""), ("description", ""), ("technical_data", "{}"),
            ("model_3d", ""),
        ):
            if column not in columns:
                connection.execute(
                    f"ALTER TABLE resistors ADD COLUMN {column} TEXT NOT NULL DEFAULT '{default}'"
                )
        connection.execute("CREATE TABLE IF NOT EXISTS categories (name TEXT PRIMARY KEY COLLATE NOCASE NOT NULL)")
        connection.execute("CREATE TABLE IF NOT EXISTS catalog_identity (singleton INTEGER PRIMARY KEY CHECK(singleton = 1), id TEXT NOT NULL)")
        catalog_id(connection)
        connection.execute("CREATE TABLE IF NOT EXISTS catalog_libraries (alias TEXT PRIMARY KEY, kind TEXT NOT NULL, filename TEXT NOT NULL)")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS catalog_part_sources "
            "(id TEXT PRIMARY KEY REFERENCES resistors(id) ON DELETE CASCADE, symbol TEXT NOT NULL, footprint TEXT NOT NULL)"
        )
        connection.execute("INSERT OR IGNORE INTO categories (name) SELECT DISTINCT category FROM resistors")
        category_columns = {row[1] for row in connection.execute("PRAGMA table_info(categories)")}
        if "template" not in category_columns:
            connection.execute("ALTER TABLE categories ADD COLUMN template TEXT NOT NULL DEFAULT 'Boş kategori'")
            aliases = {
                "Direnç": {"RESISTOR", "RESISTORS", "DIRENC", "DIRENCLER"},
                "Kondansatör": {"CAPACITOR", "CAPACITORS", "KONDANSATOR", "KONDANSATORLER"},
                "Konnektör": {"CONNECTOR", "CONNECTORS", "KONNEKTOR", "KONNEKTORLER"},
            }
            for (name,) in connection.execute("SELECT name FROM categories").fetchall():
                for template, names in aliases.items():
                    if ipn_token(name) in names:
                        connection.execute("UPDATE categories SET template = ? WHERE name = ?", (template, name))
                        break
        connection.execute(
            "CREATE TABLE IF NOT EXISTS part_alternatives ("
            "first_id TEXT NOT NULL REFERENCES resistors(id) ON DELETE CASCADE, "
            "second_id TEXT NOT NULL REFERENCES resistors(id) ON DELETE CASCADE, "
            "PRIMARY KEY(first_id, second_id), CHECK(first_id < second_id))"
        )
        connection.execute("CREATE INDEX IF NOT EXISTS alternative_second ON part_alternatives(second_id)")
        ensure_manufacturer_table(connection)
    config = {
        "meta": {"version": 0},
        "name": "ParcaKatalogu",
        "source": {
            "type": "odbc",
            "connection_string": f"Driver={{SQLite3 ODBC Driver}};Database={database};",
        },
        "libraries": [{
            "name": "Parts", "table": "resistors", "key": "id",
            "symbols": "symbol", "footprints": "footprint",
            "fields": [
                {"column": column, "name": label, "visible_on_add": column == "resistance",
                 "visible_in_chooser": True}
                for column, label in (
                    ("resistance", "Value"), ("category", "Category"), ("part_code", "Part Code"),
                    ("mpn", "MPN"), ("lcsc", "LCSC"), ("mouser", "Mouser"),
                    ("digikey", "DigiKey"), ("datasheet", "Datasheet"), ("model_3d", "3D Model"),
                )
            ],
            "properties": {"keywords": "mpn", "description": "description"},
        }],
    }
    connection_folder = connection_folder or root
    connection_folder.mkdir(parents=True, exist_ok=True)
    dbl = connection_folder / "ParcaKatalogu.kicad_dbl"
    content = json.dumps(config, indent=2)
    if not dbl.exists() or dbl.read_text(encoding="utf-8") != content:
        temporary = dbl.with_suffix(".tmp")
        temporary.write_text(content, encoding="utf-8")
        temporary.replace(dbl)
    flatten_catalog_assets(root)
    populate_category_symbols(database)
    populate_category_footprints(database)
    return database, dbl


class LibraryRegistry:
    def __init__(self, base):
        self.base = base if base.name.casefold() == CENTRAL_DIR.casefold() or (base / LAYOUT_MARKER).is_file() else base / CENTRAL_DIR
        self.path = self.base / "kataloglar.local.json"
        if self.path.exists():
            self.state = json.loads(self.path.read_text(encoding="utf-8"))
        else:
            self.state = {"active": "default", "libraries": {
                "default": {"name": "Mevcut katalog", "archived": False},
            }}

    def folder(self, key):
        if key == "default":
            return self.base
        if not re.fullmatch(r"[a-f0-9]{32}", key):
            raise ValueError("Katalog kimliği geçersiz.")
        return self.base / "catalogs" / key

    def connection_folder(self, key):
        return self.folder(key)

    def open(self, key, creating=False):
        folder = self.folder(key)
        if not creating and not (folder / "parts.sqlite").is_file():
            raise FileNotFoundError(f"SQLite kataloğu bulunamadı • {folder / 'parts.sqlite'}")
        create_layout(folder)
        return prepare_catalog(folder)

    def save(self):
        file_atomic(self.path, json.dumps(self.state, ensure_ascii=False, indent=2).encode("utf8"))


def create_layout(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for kind in ASSET_FOLDERS:
        path = folder / kind
        need(not path.is_symlink() and path.resolve() == folder.resolve() / kind,
             f"Kütüphane klasörü başka bir konuma bağlı • {path}")
        path.mkdir(exist_ok=True)
    (folder / LAYOUT_MARKER).touch()


def snapshot_db(source, target):
    with closing(sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True)) as src:
        with closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
            need(dst.execute('PRAGMA quick_check').fetchone() == ('ok',), f'Katalog doğrulanamadı • {source}')


def copy_linked_drawings(database):
    """Copy resolvable links in the staged catalog and keep unresolvable references."""
    root = database.parent
    standard = kid().parent / "share/kicad"
    with closing(sqlite3.connect(database)) as connection, connection:
        owned = {row[0] for row in connection.execute("SELECT alias FROM catalog_libraries")}
        links = {}
        if connection.execute("SELECT 1 FROM sqlite_master WHERE name='kpm_global_links'").fetchone():
            links = {ipn: {"symbol": sym, "footprint": fp} for ipn, sym, fp in
                     connection.execute("SELECT id,symbol,footprint FROM kpm_global_links")}
        rows = connection.execute("SELECT id, category, symbol, footprint FROM resistors").fetchall()
        for ipn, category, symbol, footprint in rows:
            original = {"symbol": symbol, "footprint": footprint}
            updated = original.copy()
            for field, kind in (("symbol", "symbols"), ("footprint", "footprints")):
                if links.get(ipn, {}).get(field) == original[field]:
                    continue
                alias, _, name = original[field].partition(":")
                if not alias or not name or alias in owned or not re.fullmatch(r"[^:/\\]+", name):
                    continue
                library = find_asset_library(alias, kind, None, standard)
                if not library:
                    continue
                if kind == "symbols":
                    stored = collect_category_symbol(root / kind, category, original[field], None, library)
                else:
                    path = library / (name + ".kicad_mod")
                    if not path.is_file():
                        continue
                    folder = root / kind / (category_asset_stem(category) + ".pretty")
                    asset = store_catalog_asset(folder, path.name, path.read_bytes())
                    stored = asset.parent, asset.stem
                if stored:
                    updated[field] = catalog_asset_reference(connection, kind, *stored)
            if updated != original:
                connection.execute("UPDATE resistors SET symbol=?,footprint=? WHERE id=?",
                                   (updated["symbol"], updated["footprint"], ipn))
                remember_part_sources(connection, ipn, original, updated)


def sync_catalog_copy(source, destination):
    """Publish a new central copy, leaving the legacy files and database in place."""
    from .portable import normalize_catalog, previous_names, same_catalog

    database = source / "parts.sqlite"
    target = destination / "parts.sqlite"
    if target.is_file():
        with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as old:
            try:
                old_id = old.execute('SELECT id FROM catalog_identity WHERE singleton=1').fetchone()
            except sqlite3.OperationalError:
                old_id = None
        connection = destination / 'ParcaKatalogu.kicad_dbl'
        need((old_id and same_catalog(connection, old_id[0])) or
             (destination / '.migrated_from').is_file() and (destination / '.migrated_from').read_text('utf8') == str(database),
             f'Merkezde başka bir katalog var • {destination}')
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="KPY_storage_", dir=destination.parent) as workspace:
        stage = Path(workspace) / "catalog"
        create_layout(stage)
        snapshot_db(database, stage / "parts.sqlite")
        copy_assets(asset_root(source), stage)
        for marker in (".category-symbols-v1", ".category-footprints-v1"):
            if (source / marker).exists():
                (stage / marker).touch()
        new_db, _ = prepare_catalog(stage)
        with closing(sqlite3.connect(new_db)) as connection, connection:
            catalog_id(connection)
        old_names = previous_names(database) if old_catalog_has_identity(database) else []
        if old_names:
            with closing(sqlite3.connect(new_db)) as connection, connection:
                connection.execute('CREATE TABLE IF NOT EXISTS kpm_previous_names(name TEXT PRIMARY KEY)')
                connection.executemany('INSERT OR IGNORE INTO kpm_previous_names VALUES(?)', [(n,) for n in old_names])
        copy_linked_drawings(new_db)
        normalize_catalog(new_db, Path(workspace) / "backup", copy_models=True)
        put(stage / ".migrated_from", str(database))
        (stage / "ParcaKatalogu.kicad_dbl").unlink()
        if not destination.exists():
            stage.rename(destination)
        else:
            need(destination.is_dir() and not destination.is_symlink(), f'Geçersiz merkez klasörü • {destination}')
            children = sorted(stage.iterdir(), key=lambda path: path == new_db)
            for path in children:
                existing = destination / path.name
                need(not existing.exists() and not existing.is_symlink(), f'Merkezde mevcut dosya korunuyor • {existing}')
            published = []
            try:
                for path in children:
                    path.rename(destination / path.name)
                    published.append(path)
            except OSError:
                for path in reversed(published):
                    (destination / path.name).rename(path)
                raise


def old_catalog_has_identity(database):
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as connection:
        exists = connection.execute("SELECT 1 FROM sqlite_master WHERE name='catalog_identity'").fetchone()
        return bool(exists and connection.execute("SELECT id FROM catalog_identity WHERE singleton=1").fetchone())


def initialize_registry(base, direct=None):
    registry = LibraryRegistry(base)
    if registry.path.exists():
        if direct is not None and direct != registry.base:
            sync_catalog_copy(direct, registry.folder('default'))
        return registry
    legacy_file = base / 'kataloglar.local.json'
    if base != registry.base and legacy_file.is_file():
        legacy = json.loads(legacy_file.read_text('utf8'))
        registry.state = {
            'active': legacy['active'],
            'libraries': {
                key: {'name': entry['name'], 'archived': entry.get('archived', False)}
                for key, entry in legacy['libraries'].items()
            },
        }
        for key, entry in legacy['libraries'].items():
            fallback = (base/'KiCad_Parca_Katalogu') if key == 'default' else base/'KiCad_Kutuphaneler'/key
            source = Path(entry.get('database_folder') or fallback).resolve()
            if (source / 'parts.sqlite').is_file():
                sync_catalog_copy(source, registry.folder(key))
        active = registry.state['active']
        need((registry.folder(active)/'parts.sqlite').is_file(), 'Aktif eski kataloğun parts.sqlite dosyası bulunamadı.')
    elif not (registry.base / 'parts.sqlite').is_file():
        source = direct or base / 'KiCad_Parca_Katalogu'
        if not (source / 'parts.sqlite').is_file():
            source = base / 'KiCad_DB_Deneme'
        if (source / 'parts.sqlite').is_file():
            sync_catalog_copy(source, registry.base)
        else:
            registry.open('default', creating=True)
    registry.save()
    return registry


def bind_catalog_project(database, dbl, project):
    destination = asset_root(database.parent)
    missing_count = 0
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        for ipn, category, symbol, footprint, model in connection.execute(
            "SELECT id, category, symbol, footprint, model_3d FROM resistors"
        ).fetchall():
            part = dict(id=ipn,category=category, symbol=symbol, footprint=footprint, model_3d=model)
            original = part.copy()
            missing_count += bool(collect_catalog_assets(database, part, connection=connection))
            if part != original:
                connection.execute("UPDATE resistors SET symbol = ?, footprint = ?, model_3d = ? WHERE id = ?",
                                   (part["symbol"], part["footprint"], part["model_3d"], ipn))
                remember_part_sources(connection, ipn, original, part)
        sym = [(f"KPY_{catalog_id(connection)}_Catalog", "Database", dbl)]
        fp = []
        for alias, kind, filename in connection.execute("SELECT alias, kind, filename FROM catalog_libraries"):
            if kind not in ("symbols", "footprints") or Path(filename).name != filename:
                raise ValueError("Katalog kütüphane yolu geçersiz.")
            asset = destination / kind / filename
            if asset.exists():
                (sym if kind == "symbols" else fp).append((alias, "KiCad", asset))
        changes = {}
        for filename, root_name, entries in (("sym-lib-table", "sym_lib_table", sym), ("fp-lib-table", "fp_lib_table", fp)):
            if entries:
                path = project.parent / filename
                updated = project_library_table(path, root_name, entries)
                if not path.exists() or path.read_text(encoding="utf-8-sig") != updated:
                    changes[path] = updated.encode("utf-8")
        apply_files(changes, HOME / "backups" / ("project_bind_" + stamp()), commit=connection.commit)
    return missing_count


def openbase(path):
    path = Path(path).resolve()
    direct = path if (path/'parts.sqlite').is_file() and not (path/LAYOUT_MARKER).exists() and path.name.casefold() != CENTRAL_DIR.casefold() else None
    central_parent = path.parent if direct else path
    if (path.parent.parent / LAYOUT_MARKER).is_file() and path.parent.name.casefold() == 'catalogs':
        registry = LibraryRegistry(path.parent.parent)
        key = path.name.lower()
        entry = registry.state['libraries'].get(key)
        need(entry is not None and registry.folder(key) == path, 'Seçilen katalog kayıtlı değil.')
        need(not entry.get('archived'), 'Önce kütüphaneyi arşivden çıkar.')
    else:
        registry = initialize_registry(central_parent, direct)
        key = registry.state['active']
    database, dbl = registry.open(key)
    if key != registry.state['active']:
        registry.state['active'] = key
        registry.save()
    file_atomic(HOME/'last.json', json.dumps({'base':str(registry.base)}).encode('utf8'))
    return database, dbl, registry
