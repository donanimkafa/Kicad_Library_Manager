"""Read-only index of KiCad symbol and footprint sources for the part editor."""

from contextlib import closing
from dataclasses import dataclass
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import sqlite3

from .common import kid, read
from .kicad_assets import file_version
from .library_tables import env_for, expand, global_tables
from .storage_layout import asset_root


@dataclass(frozen=True, slots=True)
class LibraryEntry:
    alias: str
    name: str
    library: Path
    root: Path
    group: str

    @property
    def ref(self):
        return f"{self.alias}:{self.name}"

    @property
    def physical_ref(self):
        return f"{self.library.stem}:{self.name}"


# Top-level symbols can share a line, and a symbol may have multiple nested units.
# Skip strings/comments and only track nesting, without building the geometry tree.
_QUOTED = r'"[^"\\]*(?:\\.[^"\\]*)*"'
_MARKER = re.compile(rf'\(\s*symbol\s+({_QUOTED})|{_QUOTED}|;[^\r\n]*|[()]')
_KICAD_SYMBOL = re.compile(rf'\n\t\(symbol ({_QUOTED})')
_KICAD_UNIT = re.compile(r'\n\t\t\(symbol "[^"\r\n]+_\d+_\d+"')


@lru_cache(maxsize=1024)
def _symbol_names(path, version):
    text = read(path)
    if not re.match(r'(?:\s|;[^\r\n]*)*\(\s*kicad_symbol_lib\b', text):
        raise ValueError("Geçersiz sembol kütüphanesi")
    # KiCad's own writer indents symbol definitions once and units twice.
    # Use literal-prefix scanning for stock files, falling back on mixed formatting.
    if '\n\t(generator "kicad_symbol_editor")' in text[:256] and text[-8:].rstrip().endswith("\n)"):
        quoted = _KICAD_SYMBOL.findall(text)
        if quoted and len(quoted) + len(_KICAD_UNIT.findall(text)) == text.count('(symbol'):
            return tuple(json.loads(name) for name in quoted)
    depth = 0
    names = []
    for token in _MARKER.finditer(text):
        char = text[token.start()]
        if char == "(":
            if depth == 1 and token[1]:
                names.append(json.loads(token[1]))
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                break
    if depth:
        raise ValueError("Eksik veya bozuk sembol kütüphanesi")
    return tuple(names)


def _global_sources(root, kind, suffix, notes):
    binary = kid()
    env, _ = env_for(root, binary)
    table = "sym" if kind == "symbols" else "fp"
    registered = global_tables(root, binary, table, notes)
    # A renamed or disabled stock library must not reappear under its file stem.
    registered_paths = {path for _, path in registered.values()}
    for alias, (source_type, path) in registered.items():
        if source_type != "KiCad":
            continue
        base = path.parent.parent if path.parent.name == kind else path.parent
        if base.name == "assets":
            base = base.parent
        yield alias, path, base, alias
    variable = "KICAD10_SYMBOL_DIR" if kind == "symbols" else "KICAD10_FOOTPRINT_DIR"
    stock = expand(env[variable], env, root)
    for path in stock.glob("*" + suffix):
        if path.stem not in registered and path not in registered_paths:
            yield path.stem, path, stock.parent, path.stem


def _local_sources(root, kind, suffix, databases, notes):
    if root:
        for path in (root / kind).glob("*" + suffix):
            yield path.stem, path, root, path.stem
    for database, label in databases:
        try:
            with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
                rows = conn.execute("SELECT alias, filename FROM catalog_libraries WHERE kind=?", (kind,)).fetchall()
            folder = asset_root(database.parent) / kind
            for alias, filename in rows:
                if not isinstance(filename, str) or not filename or Path(filename).name != filename:
                    notes.append(f"{label} · Geçersiz kütüphane dosyası · {filename}")
                    continue
                path = folder / filename
                yield alias, path, database.parent, f"{label} · {path.stem}"
        except (OSError, ValueError, sqlite3.Error) as error:
            notes.append(f"{label} · {error}")


def scan_libraries(field, scope, native_root, databases=()):
    """List all selectable entries, preserving both KiCad nicknames and physical paths."""
    kind, suffix = {"symbol": ("symbols", ".kicad_sym"), "footprint": ("footprints", ".pretty")}[field]
    notes, entries = [], []
    if scope == "Global":
        sources = _global_sources(native_root or Path.home(), kind, suffix, notes)
    elif scope == "Yerel":
        sources = _local_sources(native_root, kind, suffix, databases, notes)
    else:
        raise ValueError("Geçersiz kütüphane kapsamı")
    for alias, path, root, group in sources:
        try:
            if path.suffix.lower() != suffix or not isinstance(alias, str) or not alias:
                raise ValueError("Geçersiz kütüphane")
            if field == "symbol":
                names = _symbol_names(path, file_version(path))
            else:
                with os.scandir(path) as children:
                    names = [Path(p.name).stem for p in children
                             if p.name.lower().endswith(".kicad_mod") and p.is_file()]
            entries.extend(LibraryEntry(alias, name, path, root, group) for name in names)
        except (OSError, ValueError) as error:
            notes.append(f"{alias} · {path} · {error}")
    entries.sort(key=lambda entry: (entry.group.casefold(), entry.name.casefold()))
    return entries, notes
