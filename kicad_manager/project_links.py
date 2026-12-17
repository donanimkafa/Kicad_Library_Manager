"""Create portable project libraries without changing the shared library or global tables."""
from pathlib import Path
from uuid import uuid4

from .archives import native_files
from .common import HOME, apply_files, content_hash, kid, need, q, read
from .library_tables import env_for, expand, global_tables
from .sexpr import ch, drop, edit, one, parse, sub, v
from .storage_layout import asset_root


PROJECT_LIBS = "KiCad_Libs"
PROJECT_PREFIX = "${KIPRJMOD}/" + PROJECT_LIBS


def project_table(path, kind, entries, *, for_editor=False):
    """Merge by nickname. Preserve unrelated rows, comments, options and table version."""
    source = read(path) if path.exists() else f"({kind}_lib_table\n (version 7)\n)\n"
    root = parse(source)
    need(root and root[0] == kind + "_lib_table", f"Geçersiz proje tablosu: {path}")
    env, _ = env_for(path.parent, kid())
    patches, additions, pending = [], [], []
    for name, uri in entries:
        rows = [row for row in ch(root, "lib") if v(row, "name") == name]
        if not rows:
            pending.append((kind, name, "KiCad", uri))
            additions.append(f' (lib (name {q(name)}) (type "KiCad") (uri {q(uri)}) (options "") (descr ""))')
            continue
        row = rows[0]
        current = v(row, "uri")
        need(len(rows) == 1 and v(row, "type") == "KiCad" and current
             and expand(current, env, path.parent).resolve() == expand(uri, env, path.parent).resolve(),
             f"Projede {name} adı başka bir kaynağa bağlı. Mevcut kayıt korunuyor.")
        if for_editor:
            need(not one(row, "disabled") and current == uri,
                 f"{name} zaten kayıtlı. KiCad’de bu satırı etkinleştirip yolu {uri} olarak ayarlayın.")
        if current != uri:
            patches.append(sub(one(row, "uri")[1], uri))
        if one(row, "disabled"):
            patches.append(drop(one(row, "disabled")))
    if additions:
        patches.append((root.end - 1, root.end - 1, "\n" + "\n".join(additions) + "\n"))
    return edit(source, patches), pending


def connect_project(project, library, workspace, *, write_tables=True):
    """Copy dependencies. With KiCad open, leave the editor in charge of saving its tables."""
    project = Path(project).resolve()
    need(project.is_file() and project.suffix.lower() == ".kicad_pro", "Bir KiCad projesi seçin.")
    base = project.parent
    destination = base / PROJECT_LIBS
    files, external = native_files(library, workspace, PROJECT_PREFIX)
    changes, directories = {}, set()
    entries = {"sym": {}, "fp": {}}
    for relative, data in files.items():
        target = destination / relative
        need(target.resolve() == target and not target.is_symlink(), f"Bağlantılı hedefe yazılamaz: {target}")
        if not isinstance(data, Path) and relative.parts[0] in ("symbols", "footprints"):
            kind = "sym" if relative.parts[0] == "symbols" else "fp"
            item = Path(*relative.parts[:2])
            entries[kind][item.stem] = PROJECT_PREFIX + "/" + item.as_posix()
        if data is None:
            directories.add(target)
            continue
        if target.exists():
            need(target.is_file() and content_hash(target) == content_hash(data),
                 f"Projedeki dosya farklı. Üzerine yazılmadı: {target}")
        else:
            changes[target] = data

    rows = []
    for kind, libraries in entries.items():
        if not libraries:
            continue
        table = base / (kind + "-lib-table")
        need(table.resolve() == table and not table.is_symlink(), f"Bağlantılı tabloya yazılamaz: {table}")
        text, pending = project_table(table, kind, libraries.items(), for_editor=not write_tables)
        if write_tables and (not table.exists() or text != read(table)):
            changes[table] = text.encode("utf8")
        rows.extend(pending)
    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True)
    apply_files(changes, HOME / "library-table-backups" / uuid4().hex)
    return rows, external


def global_editor_rows(library, database=None, *, repeat_native=False):
    """Prepare missing rows, or recopy a native row absent from an older editor session."""
    rows = []
    if database is None:
        kind = "fp" if library.suffix.lower() == ".pretty" else "sym"
        candidates = [(kind, library.stem, "KiCad", library)]
    else:
        from .catalog_data import registry_snapshot
        snap = registry_snapshot(database)
        candidates = []
        for name, (folder, filename) in snap.libs.items():
            need(folder in ("symbols", "footprints") and Path(filename).name == filename,
                 "Geçersiz katalog bağlantısı.")
            asset = asset_root(database.parent) / folder / filename
            candidates.append(("sym" if folder == "symbols" else "fp", name, "KiCad", asset))
        candidates.append(("sym", f"KPY_{snap.cat}_Catalog", "Database", library))
    known = {}
    for kind, name, plugin, path in candidates:
        need(path.exists(), f"Kaynak bulunamadı: {path}")
        if kind not in known:
            known[kind] = global_tables(library.parent, kid(), kind, [])
        if repeat_native and database is None:
            alias = next((key for key, entry in known[kind].items() if entry == ("KiCad", path)), None)
            need(alias, "Kayıt değişti. Global listeyi yenileyin.")
            return [(kind, alias, plugin, path.as_posix())]
        if name in known[kind]:
            current_type, current = known[kind][name]
            need("${KPY_CFG_" not in str(current),
                 f"{name} için KiCad yol değişkeni eksik. KiCad kapalıyken kataloğu yeniden global bağlayın.")
            need(current_type == plugin and current.resolve() == path.resolve(),
                 f"{name} global tabloda devre dışı veya farklı bir konuma bağlı. KiCad’de mevcut satırı kontrol edin.")
            continue
        rows.append((kind, name, plugin, path.resolve().as_posix()))
    return rows


def clipboard_tables(rows):
    """KiCad's Manage Libraries grid accepts complete S-expression tables."""
    tables = {}
    for kind in ("sym", "fp"):
        lines = [f' (lib (name {q(name)}) (type {q(plugin)}) (uri {q(uri)}) (options "") (descr ""))'
                 for table, name, plugin, uri in rows if table == kind]
        if lines:
            tables[kind] = "\n".join([f"({kind}_lib_table", " (version 7)", *lines, ")"])
    return tables
