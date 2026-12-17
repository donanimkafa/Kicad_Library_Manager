"""KiCad Manager — catalog assets."""

from contextlib import closing, contextmanager
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import threading

from .storage_layout import asset_files, asset_prefix, asset_root, copy_assets, workspace_model
from .common import HOME, apply_files, digest, kid, kicad_share, need, stamp
from .catalog_data import catalog_asset_reference, ipn_token, register_global_sources
from .library_tables import expand, global_tables
from .catalog_paths import portable_env, catalog_key, installed, liburi
from .kicad_assets import asset_source_path, find_asset_library, footprint_model
from .sexpr import sexpr_children


ASSET_STORAGE_LOCK = threading.Lock()


ASSET_EXTENSIONS = {
    "symbols": {".kicad_sym"},
    "footprints": {".kicad_mod"},
    "models": {".step", ".stp", ".wrl", ".glb", ".iges", ".igs", ".stpz", ".stl"},
}


def store_catalog_asset(folder, filename, content):
    extensions = ASSET_EXTENSIONS["footprints" if folder.suffix == ".pretty" else folder.name]
    with ASSET_STORAGE_LOCK:
        folder.mkdir(parents=True, exist_ok=True)
        for candidate in folder.iterdir():
            if (candidate.suffix.lower() in extensions
                    and not candidate.is_symlink() and candidate.is_file()
                    and candidate.stat().st_size == len(content) and candidate.read_bytes() == content):
                return candidate
        target = folder / filename
        stem, suffix = target.stem, target.suffix
        with tempfile.NamedTemporaryFile(dir=folder, suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        try:
            index = 2
            while True:
                if not target.exists() and not target.is_symlink():
                    try:
                        temporary.rename(target)
                        return target
                    except FileExistsError:
                        pass
                target = folder / f"{stem}-{index:02d}{suffix}"
                index += 1
        finally:
            temporary.unlink(missing_ok=True)


def flatten_catalog_assets(root):
    assets = asset_root(root)
    if not assets.is_dir() or assets.is_symlink():
        return
    for kind, extensions in ASSET_EXTENSIONS.items():
        folder = assets / kind
        if not folder.is_dir() or folder.is_symlink() or folder.resolve() != assets.resolve() / kind:
            continue
        for previous in sorted(folder.iterdir()):
            if (not re.fullmatch(r"[0-9a-f]{64}", previous.name) or previous.is_symlink()
                    or not previous.is_dir() or previous.resolve() != folder.resolve() / previous.name):
                continue
            for file in sorted(previous.iterdir()):
                if file.suffix.lower() not in extensions or file.is_symlink() or not file.is_file():
                    continue
                content = file.read_bytes()
                if hashlib.sha256(content).hexdigest() != previous.name:
                    continue
                target = store_catalog_asset(folder, file.name, content)
                if target.read_bytes() == content and file.read_bytes() == content:
                    file.unlink()
            if not any(previous.iterdir()):
                previous.rmdir()


CATEGORY_SYMBOL_HEADER = '(kicad_symbol_lib (version 20251024) (generator "kicad_category_catalog")'


SYMBOL_NODE = re.compile(r'\(symbol\s+"((?:[^"\\]|\\.)*)"')


SYMBOL_PARENT = re.compile(r'\(extends\s+"((?:[^"\\]|\\.)*)"\)')


def symbol_nodes(source):
    return {match[1]: node for node in sexpr_children(source) if (match := SYMBOL_NODE.match(node))}


@lru_cache(maxsize=16)
def read_symbol_nodes(path, modified):
    return symbol_nodes(path.read_text(encoding="utf-8-sig"))


def category_asset_stem(category):
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", category).strip(" .")[:90]
    if not stem or re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", stem, re.I):
        stem = "Kategori-" + stem
    if stem != category:
        stem += "-" + hashlib.sha256(category.encode("utf-8")).hexdigest()[:8]
    return stem


def add_category_symbol(folder, category, name, source):
    stem = category_asset_stem(category)
    with ASSET_STORAGE_LOCK:
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{stem}.kicad_sym"
        index = 1
        while target.exists() and not target.read_text(encoding="utf-8-sig").startswith(CATEGORY_SYMBOL_HEADER):
            suffix = "-kategori" if index == 1 else f"-kategori-{index:02d}"
            target = folder / f"{stem}{suffix}.kicad_sym"
            index += 1
        original = target.read_text(encoding="utf-8-sig") if target.exists() else ""
        symbols = symbol_nodes(original)
        resolved = {}

        def include(symbol_name, ancestors=()):
            if symbol_name in resolved:
                return resolved[symbol_name]
            node = source.get(symbol_name)
            if not node or symbol_name in ancestors:
                raise ValueError("Sembol veya üst sembol bulunamadı.")
            parent = next((m for child in sexpr_children(node) if (m := SYMBOL_PARENT.fullmatch(child))), None)
            if parent:
                parent_name = include(parent[1], (*ancestors, symbol_name))
                node = node.replace(parent[0], f'(extends "{parent_name}")', 1)
            candidate = symbol_name
            index = 2
            unit = re.compile(r'(\(symbol\s+")' + re.escape(symbol_name) + r'(_\d+_\d+")')
            while True:
                renamed = SYMBOL_NODE.sub(lambda m: '(symbol "' + candidate + '"', node, count=1)
                renamed = unit.sub(lambda m: m[1] + candidate + m[2], renamed)
                if candidate not in symbols or symbols[candidate] == renamed:
                    symbols[candidate] = renamed
                    resolved[symbol_name] = candidate
                    return candidate
                candidate = f"{symbol_name}-{index:02d}"
                index += 1

        try:
            stored_name = include(name)
        except ValueError:
            return False
        content = CATEGORY_SYMBOL_HEADER + "\n" + "\n".join(symbols.values()) + "\n)\n"
        if content != original:
            with tempfile.NamedTemporaryFile(dir=folder, suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(content.encode("utf-8"))
            try:
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
        return target, stored_name


def collect_category_symbol(destination, category, reference, library):
    alias, _, name = reference.partition(":")
    legacy_name = ipn_token(alias + "-" + name)[:100]
    for path in (destination / f"{legacy_name}.kicad_sym", destination / f"{alias}.kicad_sym", library):
        if path is not None and path.is_file() and path.suffix.lower() == ".kicad_sym":
            stored = add_category_symbol(destination, category, name, read_symbol_nodes(path, path.stat().st_mtime_ns))
            if stored:
                return stored
    return False


def populate_category_symbols(database):
    folder = asset_root(database.parent) / "symbols"
    marker = database.parent / ".category-symbols-v1"
    if marker.exists() or not folder.is_dir():
        return
    standard = kicad_share()
    with closing(sqlite3.connect(database)) as connection:
        rows = connection.execute("SELECT DISTINCT category, symbol FROM resistors").fetchall()
    for category, reference in rows:
        if re.fullmatch(r"[^:/\\]+:[^:/\\]+", reference):
            library = find_asset_library(reference.partition(":")[0], "symbols", None, standard)
            collect_category_symbol(folder, category, reference, library)
    marker.touch()


def populate_category_footprints(database):
    folder = asset_root(database.parent) / "footprints"
    marker = database.parent / ".category-footprints-v1"
    if marker.exists() or not folder.is_dir():
        return
    standard = kicad_share()
    with closing(sqlite3.connect(database)) as connection:
        rows = connection.execute("SELECT DISTINCT category, footprint FROM resistors WHERE footprint <> ''").fetchall()
    for category, reference in rows:
        if not re.fullmatch(r"[^:/\\]+:[^:/\\]+", reference):
            continue
        alias, name = reference.split(":", 1)
        filename = f"{name}.kicad_mod"
        library = find_asset_library(alias, "footprints", None, standard)
        source = library / filename if library is not None else None
        if source is None or not source.is_file():
            # A flat copy has no library alias. Skip ambiguous legacy names.
            if any(re.fullmatch(re.escape(name) + r"-\d+\.kicad_mod", file.name, re.I)
                   for file in folder.iterdir()):
                continue
            source = folder / filename
        if source.is_file():
            store_catalog_asset(folder / f"{category_asset_stem(category)}.pretty", filename, source.read_bytes())
    marker.touch()


def existing_catalog_model_links(content, database, model, sources, destination=None):
    catalog = database.parent
    models = (destination or asset_root(catalog)) / "models"
    if not model.startswith(asset_prefix(catalog, "models")+"/") or not (models / Path(model).name).is_file():
        return content
    def model_uri(rel):
        return liburi(catalog_key(database),rel) if database.exists() and installed(database) else (catalog/rel).as_posix()
    model_file = model_uri(model)
    source = content.decode("utf-8-sig")
    nodes = {
        match[1]: node for node in sexpr_children(source)
        if (match := re.match(r'\(model\s+"([^"]+)"', node))
    }
    if nodes and model not in {sources.get(name) for name in nodes}:
        sources = {**sources, next(iter(nodes)): model}
    linked = set()
    for name, relative in sources.items():
        if name in nodes:
            node = nodes.pop(name)
            uri = json.dumps(model_uri(relative), ensure_ascii=False)
            replacement = re.sub(r'^\(model\s+"[^"]+"', lambda _: "(model " + uri, node, count=1)
            source = source.replace(node, replacement, 1)
            linked.add(relative)
    if model not in linked:
        clause = f'(model {json.dumps(model_file, ensure_ascii=False)} (offset (xyz 0 0 0)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 0)))'
        if nodes:
            source = source.replace(next(iter(nodes.values())), clause, 1)
        else:
            last = source.rfind(")")
            source = source[:last] + "\n" + clause + "\n" + source[last:]
    return source.encode("utf-8")


def collect_catalog_assets(database, part, connection=None, *, destination=None, project_assets=None, preserve=(),
                           picked_libraries=None):
    standard = kicad_share()
    picked_libraries = picked_libraries or {}
    destination = destination or asset_root(database.parent)
    missing = set()
    model_paths = []
    footprint_content = None
    footprint_name = None
    footprint_folder = None
    linked=()
    if connection is not None and connection.execute("SELECT 1 FROM sqlite_master WHERE name='kpm_global_links'").fetchone():
        linked=connection.execute('SELECT symbol,footprint,model FROM kpm_global_links WHERE id=?',(part.get('id',''),)).fetchone() or ()
    direct = ["", ""]
    direct_model = ""
    for key, kind in (("symbol", "symbols"), ("footprint", "footprints")):
        reference = part[key]
        if not reference:
            continue
        index = 0 if key == "symbol" else 1
        if key in preserve:
            if linked and reference == linked[index]:
                direct[index] = reference
                direct_model = linked[2]
            continue
        alias, separator, name = reference.partition(":")
        if not separator or not alias or not name or any(mark in alias + name for mark in "/\\"):
            missing.add(key)
            continue
        picked = picked_libraries.get(key)
        if (not picked and project_assets is None and linked and reference == linked[index]
                and (key == "symbol" or part["model_3d"] == linked[2])):
            direct[index] = reference
            if key == "footprint":
                direct_model = linked[2]
            continue
        managed = connection.execute(
            "SELECT filename FROM catalog_libraries WHERE alias = ? AND kind = ?", (alias, kind)
        ).fetchone() if connection is not None else None
        if project_assets is not None:
            library = project_assets.get(key)
            managed = None
        elif picked:
            # A local library can have exactly the same nickname as a global one.
            library = picked.library
            managed = None
        else:
            library = destination / kind / managed[0] if managed else find_asset_library(alias, kind, None, standard)
        if project_assets is None and connection is not None and not managed and library and library.exists():
            table, suffix, variable = (("sym", ".kicad_sym", "KICAD10_SYMBOL_DIR") if key == "symbol"
                                       else ("fp", ".pretty", "KICAD10_FOOTPRINT_DIR"))
            stock = Path(os.environ.get(variable) or standard / kind)
            registered = global_tables(database.parent, kid(), table, []).get(alias)
            if (registered and registered[0] == "KiCad"
                    and registered[1].resolve() == library.resolve() == (stock / (alias + suffix)).resolve()):
                if key == "symbol" and library.is_file() and name in read_symbol_nodes(library, library.stat().st_mtime_ns):
                    direct[index] = reference
                    continue
                if key == "footprint" and (library / (name + ".kicad_mod")).is_file():
                    default_model = footprint_model(stock, reference)
                    if (not part["model_3d"] or part["model_3d"] == default_model) and (
                            not default_model or (model_file := asset_source_path(default_model, database.parent, standard))
                            and model_file.is_file()):
                        direct[index] = reference
                        direct_model = part["model_3d"] = default_model
                        continue
        if kind == "symbols":
            if managed and library.is_file():
                if name not in read_symbol_nodes(library, library.stat().st_mtime_ns):
                    missing.add(key)
                continue
            if (picked or project_assets is not None) and library:
                stored = add_category_symbol(destination / kind, part["category"], name,
                                             symbol_nodes(library.read_text("utf-8-sig")))
            else:
                stored = collect_category_symbol(destination / kind, part["category"], reference, library)
            if not stored:
                missing.add(key)
            elif connection is not None:
                part[key] = catalog_asset_reference(connection, kind, *stored)
        else:
            footprint = library / f"{name}.kicad_mod" if library is not None else None
            if footprint is not None and footprint.is_file():
                content = footprint.read_bytes()
            else:
                missing.add(key)
                continue
            footprint_folder = library if managed else destination / kind / f"{category_asset_stem(part['category'])}.pretty"
            footprint_content, footprint_name = content, name
            model_paths = footprint_model_references(content)
    resolved = {}
    picked_fp = picked_libraries.get("footprint")
    global_model = linked and part["model_3d"] == linked[2] and str(linked[2]).startswith("$")
    if ("model_3d" not in preserve and (not direct[1] or "footprint" in preserve)
            and (picked_fp or not global_model)):
        part["model_3d"] = resolve_catalog_model(
            database, None, standard, part["model_3d"], model_paths, missing, resolved,
            destination=destination, picked=picked_fp
        )
    if footprint_content is not None:
        if connection is not None:
            footprint_content = existing_catalog_model_links(footprint_content, database, part["model_3d"], resolved, destination)
        stored = store_catalog_asset(footprint_folder, f"{footprint_name}.kicad_mod", footprint_content)
        if connection is not None:
            part["footprint"] = catalog_asset_reference(connection, "footprints", stored.parent, stored.stem)
    if part.get("id") and connection is not None:
        if any(direct):
            register_global_sources(connection, part["id"], *direct, direct_model)
        elif linked:
            connection.execute("DELETE FROM kpm_global_links WHERE id=?", (part["id"],))
    return missing


def footprint_model_references(content):
    return [
        model[1] for node in sexpr_children(content.decode("utf-8-sig"))
        if (model := re.match(r'\(model\s+"([^"]+)"', node))
    ]


def picked_model_path(entry, reference, standard):
    """Resolve model references in the source library before moving them into a catalog."""
    owner = entry.library / (entry.name + ".kicad_mod")
    if reference.startswith("${KPY_") and (entry.root / "parts.sqlite").is_file():
        env, _ = portable_env(entry.root / "parts.sqlite")
        return expand(reference, env, entry.root)
    if reference.startswith("${") and not reference.startswith(("${KIPRJMOD}", "${KPM_LIBRARY_ROOT}")):
        return asset_source_path(reference, entry.root, standard)
    return workspace_model(reference, owner, entry.root)


def resolve_catalog_model(database, project, standard, explicit, model_paths, missing, resolved=None, *,
                          destination=None, picked=None):
    destination = destination or asset_root(database.parent)
    prefix = asset_prefix(database.parent, "models")
    env, _ = portable_env(database)
    selected = ""
    for name in dict.fromkeys(filter(None, (explicit, *model_paths))):
        local = destination / "models" / Path(name).name
        portable = f"{prefix}/{local.name}"
        uri = name.replace("\\", "/")
        if picked and name in model_paths:
            model = picked_model_path(picked, name, standard)
        elif uri in (portable, f"assets/models/{local.name}") and local.is_file():
            model = local
        else:
            path = expand(uri, env, database.parent)
            managed = asset_root(database.parent) / "models"
            if path.resolve().is_relative_to(managed.resolve()):
                model = destination / "models" / path.resolve().relative_to(managed.resolve())
            else:
                model = asset_source_path(name, project, standard)
        if model is not None and model.suffix.lower() in ASSET_EXTENSIONS["models"] and model.is_file():
            stored = store_catalog_asset(destination / "models", model.name, model.read_bytes())
        else:
            missing.add("model_3d")
            if name == explicit:
                missing.add("explicit_model")
            continue
        if not selected:
            selected = f"{prefix}/{stored.name}"
        if resolved is not None:
            resolved[name] = f"{prefix}/{stored.name}"
    return selected or explicit


def require_catalog_assets(missing, *, explicit_model):
    labels = {"symbol": "sembol", "footprint": "footprint", "explicit_model": "seçilen 3B model"}
    required = [label for key, label in labels.items()
                if key in missing and (key != "explicit_model" or explicit_model)]
    if required:
        raise ValueError("Kütüphanede bulunamadı: " + ", ".join(required))


@contextmanager
def staged_catalog_assets(database, connection):
    """Publish library changes only after validation, with rollback on SQLite failure."""
    root = asset_root(database.parent)
    with tempfile.TemporaryDirectory(prefix="kpm-assets-") as work:
        stage = Path(work) / "assets"
        copy_assets(root, stage)
        original = {path.relative_to(stage): digest(path.read_bytes()) for path in asset_files(stage)}
        yield stage
        changes = {}
        for path in asset_files(stage):
            relative = path.relative_to(stage)
            data = path.read_bytes()
            if original.get(relative) == digest(data):
                continue
            dest = root / relative
            before = digest(dest.read_bytes()) if dest.is_file() else None
            need(before == original.get(relative), f"Kaynak eşzamanlı değişti • {relative}")
            changes[dest] = data
        apply_files(changes, HOME / "backups" / f"assets_{stamp()}", commit=connection.commit)


def populate_missing_models(database, category):
    destination = asset_root(database.parent)
    standard = kicad_share()
    with closing(sqlite3.connect(database)) as connection, connection:
        rows = connection.execute(
            "SELECT id, footprint FROM resistors WHERE category = ? AND model_3d = '' AND footprint <> ''",
            (category,),
        ).fetchall()
        for ipn, reference in rows:
            if not re.fullmatch(r"[^:/\\]+:[^:/\\]+", reference):
                continue
            alias, name = reference.split(":", 1)
            filename = f"{name}.kicad_mod"
            library = find_asset_library(alias, "footprints", None, standard)
            candidates = [
                destination / "footprints" / f"{category_asset_stem(category)}.pretty" / filename,
                library / filename if library else None,
                destination / "footprints" / filename,
            ]
            footprint = next((candidate for candidate in candidates if candidate and candidate.is_file()), None)
            if footprint is None:
                continue
            model = resolve_catalog_model(
                database, None, standard, "", footprint_model_references(footprint.read_bytes()), set()
            )
            if model:
                connection.execute("UPDATE resistors SET model_3d = ? WHERE id = ? AND model_3d = ''", (model, ipn))
