"""Atomic ZIP creation and native KiCad dependency collection."""

from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

from .common import need
from .sexpr import ch, drop, edit, field, parse, sub, v
from .storage_layout import workspace_model


def archive_target(path, protected=()):
    path = Path(path)
    need(path.suffix.lower() == ".zip" and not path.is_symlink(), "Hedef olarak bir .zip dosyası seçin.")
    path = path.resolve()
    for source in protected:
        need(not path.is_relative_to(source.resolve()), "ZIP için kaynak dizinleri dışında bir konum seçin.")
    return path


@contextmanager
def atomic_zip(output):
    with NamedTemporaryFile(dir=output.parent, delete=False) as temporary:
        path = Path(temporary.name)
    try:
        with ZipFile(path, "w", ZIP_DEFLATED) as archive:
            yield archive
        with ZipFile(path) as archive:
            need(archive.testzip() is None, "ZIP doğrulanamadı.")
        path.replace(output)
    finally:
        path.unlink(missing_ok=True)


def native_files(library, root, variable):
    """Collect the selected library and its local dependencies without changing sources."""
    root = Path(root).resolve()
    library = Path(library).resolve()
    need(library.parent.parent == root, "Kütüphane çalışma alanında bulunamadı.")
    models, external = set(), set()
    files = {}

    def model_reference(reference, owner):
        value = str(reference).replace("\\", "/")
        if not value or value.startswith("kicad-embed://"):
            return reference
        path = workspace_model(value, owner, root)
        if "${" in str(path):
            external.add(str(reference))
            return reference
        path = path.resolve()
        if not path.is_relative_to(root):
            external.add(str(reference))
            return reference
        need(path.is_file(), f"3B model bulunamadı: {reference}")
        models.add(path)
        return variable + "/" + path.relative_to(root).as_posix()

    pending = []
    symbol_files = {}
    included_symbols = {}
    footprints = set()

    def dependency(value, kind):
        alias, sep, name = value.partition(":")
        need(sep and all(part and part not in (".", "..") and Path(part).name == part
                         and ":" not in part for part in (alias, name)), f"Geçersiz KiCad bağlantısı: {value}")
        if kind == "symbol":
            path = root / "symbols" / (alias + ".kicad_sym")
            if path.is_file():
                pending.append((path, name))
                return
        else:
            folder = root / "footprints" / (alias + ".pretty")
            if folder.is_dir():
                pending.append((folder / (name + ".kicad_mod"), None))
                return
        external.add(str(value))

    if library.is_dir() and library.suffix.lower() == ".pretty":
        files[library.relative_to(root)] = None
        pending.extend((path, None) for path in library.glob("*.kicad_mod"))
    else:
        need(library.suffix.lower() == ".kicad_sym", "Geçersiz sembol kütüphanesi.")
        pending.append((library, None))
    while pending:
        path, name = pending.pop()
        need(path.resolve().is_relative_to(root) and path.is_file(), f"Kütüphane dosyası bulunamadı: {path}")
        if path.suffix.lower() == ".kicad_mod":
            if path in footprints:
                continue
            footprints.add(path)
            text = path.read_text(encoding="utf-8-sig")
            node = parse(text)
            symbol = field(node, "Symbol")
            if symbol:
                dependency(symbol, "symbol")
            changes = [sub(item[1], model_reference(item[1], path)) for item in ch(node, "model")]
            files[path.relative_to(root)] = edit(text, changes).encode("utf8")
            continue
        if path not in symbol_files:
            text = path.read_text(encoding="utf-8-sig")
            nodes = {node[1]: node for node in ch(parse(text), "symbol")}
            symbol_files[path] = text, nodes, []
            included_symbols[path] = set()
        text, nodes, changes = symbol_files[path]
        if name is None:
            pending.extend((path, key) for key in nodes)
            continue
        if name in included_symbols[path]:
            continue
        need(name in nodes, f"Sembol bulunamadı: {path.stem}:{name}")
        included_symbols[path].add(name)
        symbol = nodes[name]
        parent = v(symbol, "extends")
        if parent:
            pending.append((path, parent))
        footprint = field(symbol, "Footprint")
        if footprint:
            dependency(footprint, "footprint")
        model = field(symbol, "3D Model")
        if model:
            changes.append(sub(model, model_reference(model, path)))
    for path, (text, nodes, changes) in symbol_files.items():
        changes.extend(drop(node) for key, node in nodes.items() if key not in included_symbols[path])
        files[path.relative_to(root)] = edit(text, changes).encode("utf8")
    for path in sorted(models):
        files[path.relative_to(root)] = path
    return files, sorted(external)


def package_native(library, root, output):
    root = Path(root).resolve()
    output = archive_target(output, [root / folder for folder in ("symbols", "footprints", "models")])
    files, external = native_files(library, root, "${KPM_LIBRARY_ROOT}")
    with atomic_zip(output) as archive:
        for relative, data in files.items():
            if isinstance(data, bytes):
                archive.writestr(relative.as_posix(), data)
            else:
                archive.write(root / relative, relative)
        notes = []
        if any(isinstance(data, Path) for data in files.values()):
            notes.append("KiCad > Yolları Yapılandır içinde KPM_LIBRARY_ROOT yolunu ZIP’in çıkarıldığı klasöre ayarlayın.")
        notes.extend("Harici bağımlılık: " + value for value in sorted(external))
        if notes:
            archive.writestr("KURULUM.txt", "\n".join(notes))
    return notes
