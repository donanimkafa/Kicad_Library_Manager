"""KiCad Manager — catalog store."""

from contextlib import closing
from copy import deepcopy
from pathlib import Path
import json
import re
import shutil
import sqlite3
from uuid import uuid4
import tempfile

from .storage_layout import ASSET_FOLDERS, CENTRAL_DIR, LAYOUT_MARKER, WORKSPACE_MARKER, asset_root, copy_assets
from .catalog_assets import (
    collect_category_symbol,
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
from .common import HOME, file_atomic, kid, need, put
from .kicad_assets import find_asset_library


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
        self.workspace = (base / WORKSPACE_MARKER).is_file()
        self.base = base if self.workspace or base.name.casefold() == CENTRAL_DIR.casefold() or (base / LAYOUT_MARKER).is_file() else base / CENTRAL_DIR
        self.path = self.base / "kataloglar.local.json"
        self.backup = self.base / ".kpm-registry-backup.json"
        self.recovered = False
        if self.path.exists():
            self.state = json.loads(self.path.read_text(encoding="utf-8"))
        else:
            entries = {}
            saved = json.loads(self.backup.read_text("utf8")) if self.backup.is_file() else {}
            shelf = self.base / "catalogs"
            candidates = ["default"]
            if shelf.is_dir() and shelf.resolve() == self.base.resolve() / "catalogs":
                candidates.extend(sorted(d.name for d in shelf.iterdir() if re.fullmatch("[a-f0-9]{32}", d.name)))
            for key in candidates:
                db = self.folder(key) / "parts.sqlite"
                if not db.is_file() or db.resolve() != self.base.resolve() / db.relative_to(self.base):
                    continue
                with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
                    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='resistors'").fetchone():
                        continue
                label = "Mevcut katalog" if key == "default" else f"Katalog {key}"
                entries[key] = saved.get("libraries", {}).get(key, {"name": label, "archived": False})
            self.recovered = bool(entries)
            if not entries:
                entries["default"] = {"name": "Mevcut katalog", "archived": False}
            active = saved.get("active")
            if active not in entries or entries[active]["archived"]:
                active = next((k for k, item in entries.items() if not item["archived"]), None)
            self.state = {"active": active, "libraries": entries}
        self._loaded = deepcopy(self.state)

    def folder(self, key):
        if key == "default":
            return self.base / "catalogs" / key if self.workspace else self.base
        if not re.fullmatch(r"[a-f0-9]{32}", key):
            raise ValueError("Katalog kimliği geçersiz.")
        return self.base / "catalogs" / key

    @property
    def native_root(self):
        return self.base if self.workspace else self.base / "libraries"

    def remembered_native(self):
        preference = self.base / ".kpm-active-library"
        if not preference.is_file():
            return None
        parts = preference.read_text(encoding="utf8").split("/")
        if len(parts) != 2 or Path(parts[1]).name != parts[1]:
            return None
        folder, name = parts
        path = self.native_root / folder / name
        if folder == "symbols" and path.suffix.lower() == ".kicad_sym" and path.is_file():
            return path
        if folder == "footprints" and path.suffix.lower() == ".pretty" and path.is_dir():
            return path
        return None

    def connection_folder(self, key):
        return self.folder(key)

    def open(self, key, creating=False):
        folder = self.folder(key)
        if not creating and not (folder / "parts.sqlite").is_file():
            raise FileNotFoundError(f"SQLite kataloğu bulunamadı • {folder / 'parts.sqlite'}")
        create_layout(folder)
        return prepare_catalog(folder)

    def create(self, name):
        name = name.strip()
        entries = self.state["libraries"]
        need(name and all(item["name"].casefold() != name.casefold() for item in entries.values()),
             "Geçerli ve benzersiz bir katalog adı girin.")
        first = not entries
        key = "default" if first else uuid4().hex
        folder = self.folder(key)
        folder.mkdir(parents=True, exist_ok=False)
        previous_active = self.state["active"]
        try:
            db, dbl = self.open(key, creating=True)
            entries[key] = {"name": name, "archived": False}
            if first:
                self.state["active"] = key
            self.save()
        except Exception:
            self.state["active"] = previous_active
            entries.pop(key, None)
            shutil.rmtree(folder)
            raise
        return key, db, dbl

    def save(self):
        self.base.mkdir(parents=True, exist_ok=True)
        # SQLite supplies a cross-process lock that is released even if a writer exits.
        with closing(sqlite3.connect(self.base / ".kpm-registry.lock")) as lock, lock:
            lock.execute("BEGIN IMMEDIATE")
            current = json.loads(self.path.read_text("utf8")) if self.path.exists() else deepcopy(self._loaded)
            entries = current["libraries"]
            before, after = self._loaded["libraries"], self.state["libraries"]
            for key in before.keys() | after.keys():
                if before.get(key) == after.get(key):
                    continue
                need(entries.get(key) in (before.get(key), after.get(key)),
                     "Katalog başka bir oturumda değişti. Çalışma alanını yeniden açın.")
                if key in after:
                    entries[key] = after[key]
                else:
                    entries.pop(key, None)
            active = self.state["active"]
            if active != self._loaded["active"]:
                need(current["active"] in (self._loaded["active"], active),
                     "Aktif katalog başka bir oturumda değişti. Çalışma alanını yeniden açın.")
                current["active"] = active
            names = {entry["name"].casefold() for entry in entries.values()}
            need(len(names) == len(entries), "Bu adla bir katalog zaten var.")
            active = current["active"]
            need(active is None or (active in entries and not entries[active]["archived"]),
                 "Aktif katalog arşivlenemez. Çalışma alanını yeniden açın.")
            content = json.dumps(current, ensure_ascii=False, indent=2).encode("utf8")
            file_atomic(self.path, content)
            try:
                file_atomic(self.backup, content)
            except OSError:
                # The primary registry has already committed.
                pass
            self.state, self._loaded = current, deepcopy(current)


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
                    stored = collect_category_symbol(root / kind, category, original[field], library)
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
    if registry.workspace and direct is not None:
        import_workspace_catalog(registry, direct)
        return registry
    if registry.recovered:
        registry.save()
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




def import_workspace_catalog(registry, source):
    entries = registry.state["libraries"]
    if not registry.path.exists() and not registry.recovered:
        entries.clear()
        registry.state["active"] = None
    for key in entries:
        marker = registry.folder(key) / ".migrated_from"
        if marker.is_file() and Path(marker.read_text("utf8")) == source / "parts.sqlite":
            need(not entries[key].get("archived"), "Önce kütüphaneyi arşivden çıkar.")
            if registry.state["active"] != key or registry.recovered:
                registry.state["active"] = key
                registry.save()
            return
    key = "default" if not entries else uuid4().hex
    destination = registry.folder(key)
    need(destination.resolve() == destination, "Geçersiz katalog yolu.")
    name = source.name
    names = {item["name"].casefold() for item in entries.values()}
    number = 1
    while name.casefold() in names:
        number += 1
        name = f"{source.name} ({number})"
    sync_catalog_copy(source, destination)
    entries[key] = {"name": name, "archived": False}
    registry.state["active"] = key
    registry.save()


def openbase(path):
    path = Path(path).resolve()
    direct = path if (path/'parts.sqlite').is_file() and not (path/LAYOUT_MARKER).exists() and path.name.casefold() != CENTRAL_DIR.casefold() else None
    central_parent = path.parent if direct else path
    selected_catalog = path.parent.name.casefold() == 'catalogs' and any(
        (path.parent.parent / marker).is_file() for marker in (LAYOUT_MARKER, WORKSPACE_MARKER))
    if selected_catalog:
        registry = LibraryRegistry(path.parent.parent)
        key = path.name.lower()
    else:
        registry = initialize_registry(central_parent, direct)
        key = "default" if direct and not registry.workspace else registry.state["active"]
    if selected_catalog or direct:
        entry = registry.state['libraries'].get(key)
        need(entry is not None and (not selected_catalog or registry.folder(key) == path), 'Seçilen katalog kayıtlı değil.')
        need(not entry.get('archived'), 'Önce kütüphaneyi arşivden çıkar.')
    native = None if selected_catalog or direct else registry.remembered_native()
    if native:
        database = dbl = native
    else:
        database, dbl = registry.open(key) if key else (None, None)
    if key != registry.state['active'] or not registry.path.exists():
        registry.state['active'] = key
        registry.save()
    if selected_catalog or direct:
        (registry.base / ".kpm-active-library").unlink(missing_ok=True)
    file_atomic(HOME/'last.json', json.dumps({'base':str(registry.base)}).encode('utf8'))
    return database, dbl, registry
