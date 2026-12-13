"""Snapshots and validation for GitHub catalog synchronization."""

from contextlib import closing
from pathlib import Path
import hashlib
import json
import shutil
import sqlite3

from .catalog_paths import catalog_key, portable_env, rootvar, varref
from .catalog_store import snapshot_db
from .common import HOME, apply_files, content_hash, kid, local, need, stamp
from .geometry import symbol_ranges
from .kicad_assets import find_asset_library
from .library_tables import expand, global_tables
from .portable import normalize_catalog
from .sexpr import ch, one, parse, v
from .storage_layout import LAYOUT_MARKER, asset_files, asset_root


BUNDLE = "kicad_catalog"
MANIFEST = "catalog-manifest.json"
GIT_ATTRIBUTES = ".gitattributes"


def managed_files(root):
    types = {
        "symbols": {".kicad_sym"},
        "footprints": {".kicad_mod"},
        "models": {".step", ".stp", ".stpz", ".wrl", ".iges", ".igs", ".stl", ".glb",
                   ".obj", ".brep", ".vrml", ".xao", ".ply"},
    }
    for path in asset_files(root):
        if path.suffix.lower() in types[path.relative_to(root).parts[0]]:
            yield path


def copy_managed(source, target):
    for path in managed_files(source):
        dest = target / path.relative_to(source)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)


def catalog_digest(database):
    digest = hashlib.sha256()
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        connection.execute("BEGIN")
        for statement in connection.iterdump():
            digest.update(statement.encode("utf-8") + b"\n")
    return digest.hexdigest()


def asset_hashes(root):
    return {path.relative_to(root).as_posix(): content_hash(path) for path in managed_files(root)}


def fingerprint(database):
    digest = catalog_digest(database)
    hashes = asset_hashes(asset_root(database.parent))
    return hashlib.sha256(json.dumps([digest, hashes], sort_keys=True).encode("utf-8")).hexdigest()


def validate_catalog(database):
    root = asset_root(database.parent)
    env, _ = portable_env(database)
    standard = kid().parent / "share" / "kicad"
    global_libs = {kind: global_tables(database.parent, kid(), kind, []) for kind in ("sym", "fp")}
    symbol_cache, checked_models = {}, set()
    prefix = varref(rootvar(catalog_key(database))) + "/"

    embedded_by_footprint = {}

    def check_model(uri, footprint):
        if uri and uri.startswith("kicad-embed://"):
            name = uri.removeprefix("kicad-embed://")
            need(name and name in embedded_by_footprint.get(footprint, ()),
                 f"Footprint içinde gömülü model bulunamadı • {footprint} • {uri}")
            return
        if not uri or uri in checked_models:
            return
        path = expand(uri, env, database.parent)
        if uri.startswith(prefix):
            valid = local(path, root / "models")
        else:
            # Shared dependencies need to resolve using their KiCad variable on each computer.
            valid = uri.startswith("${") and "}" in uri and not uri.startswith(("${KIPRJMOD}", "${KPY_CFG_"))
        need(valid and path.is_file(), f"3B model taşınabilir veya erişilebilir değil • {uri}")
        checked_models.add(uri)

    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        need(connection.execute("PRAGMA quick_check").fetchone() == ("ok",), "SQLite kataloğu doğrulanamadı.")
        libraries = {}
        for alias, kind, name in connection.execute("SELECT alias, kind, filename FROM catalog_libraries"):
            path = root / kind / name
            need(kind in ("symbols", "footprints") and Path(name).name == name and local(path, root / kind),
                 f"Geçersiz katalog kütüphanesi • {alias}")
            libraries[alias] = (kind, path)
        checked = set()
        for ipn, symbol, footprint, model in connection.execute("SELECT id, symbol, footprint, model_3d FROM resistors"):
            for reference, kind, short in ((symbol, "symbols", "sym"), (footprint, "footprints", "fp")):
                if not reference or (kind, reference) in checked:
                    continue
                alias, delim, name = reference.partition(":")
                need(delim and alias and name and all(x not in alias + name for x in ("/", "\\", ":")),
                     f"{ipn} • Geçersiz çizim bağlantısı • {reference}")
                managed = libraries.get(alias)
                if managed:
                    need(managed[0] == kind, f"{ipn} • Kütüphane türü uyuşmuyor • {reference}")
                    path = managed[1]
                elif alias in global_libs[short]:
                    library_type, path = global_libs[short][alias]
                    need(library_type == "KiCad", f"{ipn} • KiCad kütüphanesi etkin değil • {reference}")
                else:
                    path = find_asset_library(alias, kind, None, standard)
                if kind == "symbols":
                    need(path and path.is_file(), f"{ipn} • Sembol kütüphanesi eksik • {reference}")
                    if path not in symbol_cache:
                        symbol_cache[path] = symbol_ranges(path)
                    need(name in symbol_cache[path], f"{ipn} • Sembol eksik • {reference}")
                else:
                    file = path / (name + ".kicad_mod") if path else None
                    need(file and file.is_file() and local(file, path), f"{ipn} • Footprint eksik • {reference}")
                    node = parse(file.read_text(encoding="utf-8-sig"))
                    embedded_by_footprint[reference] = {
                        v(entry, "name") for entry in ch(one(node, "embedded_files"), "file")
                        if v(entry, "data")
                    }
                    for entry in ch(node, "model"):
                        check_model(entry[1], reference)
                checked.add((kind, reference))
            check_model(model, footprint)


def write_bundle(database, target, backup):
    target.mkdir()
    staged = target / "parts.sqlite"
    (target / LAYOUT_MARKER).touch()
    before = fingerprint(database)
    snapshot_db(database, staged)
    copy_managed(asset_root(database.parent), target)
    need(fingerprint(database) == before, "Katalog kopyalama sırasında değişti. Yeniden dene.")
    normalize_catalog(staged, backup)
    validate_catalog(staged)
    (target / GIT_ATTRIBUTES).write_bytes(b"* -text -filter\n")
    files = bundle_hashes(target)
    (target / MANIFEST).write_text(json.dumps({"version": 1, "files": files}, sort_keys=True, indent=2), encoding="utf-8")
    return before


def bundle_hashes(folder):
    return {**{name: content_hash(folder / name) for name in ("parts.sqlite", LAYOUT_MARKER, GIT_ATTRIBUTES)},
            **asset_hashes(folder)}


def read_bundle(folder):
    database = folder / "parts.sqlite"
    marker = folder / LAYOUT_MARKER
    manifest = folder / MANIFEST
    for path in (folder, database, marker, manifest, folder / GIT_ATTRIBUTES):
        need(not path.is_symlink() and local(path, folder.parent), f"Geçersiz katalog yolu • {path.name}")
    need(database.is_file() and marker.is_file() and manifest.is_file() and (folder / GIT_ATTRIBUTES).is_file(), "GitHub katalog paketi eksik.")
    value = json.loads(manifest.read_text(encoding="utf-8"))
    files = bundle_hashes(folder)
    need(isinstance(value, dict) and value.get("version") == 1 and value.get("files") == files,
         "GitHub katalog dosyaları sağlama toplamıyla uyuşmuyor.")
    need(all(path.relative_to(folder).as_posix() in files or path == manifest for path in folder.rglob("*")
             if path.is_file() or path.is_symlink()), "GitHub katalog klasöründe tanımsız dosyalar var.")
    validate_catalog(database)
    return database


def apply_bundle(incoming, database, baseline, work):
    if any(Path(str(database) + suffix).exists() for suffix in ("-wal", "-journal", "-shm")):
        raise ValueError("Katalog kullanımda. KiCad'i ve diğer katalog pencerelerini kapatıp tekrar dene.")
    root = asset_root(database.parent)
    if root != database.parent:
        staging = work / "legacy"
        staging.mkdir()
        copy_managed(incoming.parent, staging / "assets")
        snapshot_db(incoming, staging / "parts.sqlite")
        incoming = staging / "parts.sqlite"
        normalize_catalog(incoming, work / "legacy-backup")
        validate_catalog(incoming)
    source = asset_root(incoming.parent)
    changes = {path: None for path in managed_files(root)}
    changes.update({root / path.relative_to(source): path for path in managed_files(source)})
    changes[database] = incoming
    need(not database.is_symlink() and fingerprint(database) == baseline,
         "Yerel katalog indirme sırasında değişti. Yeniden dene.")
    backup = HOME / "backups" / ("github_" + stamp())
    apply_files(changes, backup)
    return fingerprint(database)
