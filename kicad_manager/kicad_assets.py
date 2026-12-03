"""KiCad Manager — kicad assets."""

from functools import lru_cache
from pathlib import Path
import json
import os
import re
import subprocess
import tempfile

from .common import kid
from .library_tables import env_for, global_tables
from .sexpr import sexpr_children


STOCK_SYMBOL = re.compile(r'^\t\(symbol\s+"((?:[^"\\]|\\.)*)"', re.MULTILINE)


def stock_symbols(directory):
    symbols = set()
    for file in directory.glob("*.kicad_sym"):
        names = STOCK_SYMBOL.findall(file.read_text(encoding="utf-8-sig"))
        symbols.update(f"{file.stem}:{name}" for name in names)
    return sorted(symbols, key=str.casefold)


def stock_footprints(directory):
    return sorted(
        (f"{file.parent.stem}:{file.stem}" for file in directory.glob("*.pretty/*.kicad_mod")),
        key=str.casefold,
    )


@lru_cache(maxsize=128)
def footprint_geometry(directory, entry):
    library, name = entry.split(":", 1)
    source = directory / f"{library}.pretty" / f"{name}.kicad_mod"
    stack = [[]]
    for token in re.findall(r'"(?:[^"\\]|\\.)*"|[^\s()"]+|[()]', source.read_text(encoding="utf-8-sig")):
        if token == "(":
            node = []
            stack[-1].append(node)
            stack.append(node)
        elif token == ")":
            stack.pop()
        else:
            stack[-1].append(token.strip('"'))
    return stack[0][0]


def footprint_model(directory, entry):
    if not re.fullmatch(r"[^:/\\]+:[^:/\\]+", entry):
        return ""
    try:
        geometry = footprint_geometry(directory, entry)
    except (OSError, ValueError, IndexError):
        return ""
    return next(
        (node[1] for node in geometry if isinstance(node, list) and len(node) > 1 and node[0] == "model"),
        "",
    )


def asset_source_path(value, project, standard):
    variables = {
        "KICAD10_SYMBOL_DIR": str(standard / "symbols"),
        "KICAD10_FOOTPRINT_DIR": str(standard / "footprints"),
        "KICAD10_3DMODEL_DIR": str(standard / "3dmodels"),
    }
    variables.update(env_for(project or Path.home(),kid())[0])
    if project is not None:
        variables["KIPRJMOD"] = str(project)
    value = re.sub(r"\$\{([^}]+)\}", lambda m: os.environ.get(m[1], variables.get(m[1], m[0])), value)
    path = Path(value)
    if not path.is_absolute() and project is not None:
        path = project / path
    if path.is_absolute() and not value.startswith(("\\\\", "//")):
        return path
    return None


def find_asset_library(alias, kind, project, standard):
    filename = "sym-lib-table" if kind == "symbols" else "fp-lib-table"
    user_config = Path(os.environ.get("APPDATA") or Path.home()) / "kicad" / "10.0"
    for config in (project, user_config):
        if config is None or not (config / filename).is_file():
            continue
        table = (config / filename).read_text(encoding="utf-8-sig")
        for entry in sexpr_children(table):
            name = re.search(r'\(name\s+"([^"]+)"\)', entry)
            uri = re.search(r'\(uri\s+"([^"]+)"\)', entry)
            if name and uri and name[1] == alias:
                source = asset_source_path(uri[1], project, standard)
                if source is not None and source.exists():
                    return source
                if config == project:
                    adjacent = project / f"{alias}{'.kicad_sym' if kind == 'symbols' else '.pretty'}"
                    return adjacent if adjacent.exists() else None
    kind_key='sym' if kind=='symbols' else 'fp'
    default_root=project or Path.home()
    registered=global_tables(default_root,kid(),kind_key,[]).get(alias)
    if registered and registered[0]=='KiCad':return registered[1]
    variable, suffix = (("KICAD10_SYMBOL_DIR", ".kicad_sym") if kind == "symbols"
                        else ("KICAD10_FOOTPRINT_DIR", ".pretty"))
    if project is not None and (project / (alias + suffix)).exists():
        return project / (alias + suffix)
    return Path(os.environ.get(variable) or standard / kind) / (alias + suffix)


def project_board_footprint(schematic, entry, refs):
    if schematic is None or not refs:
        return None
    board = schematic.with_suffix(".kicad_pcb")
    if not board.is_file():
        return None
    return extract_board_footprint(board, board.stat().st_mtime_ns, entry, tuple(refs))


@lru_cache(maxsize=64)
def extract_board_footprint(board, modified, entry, refs):
    programs = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    python = programs / "KiCad" / "10.0" / "bin" / "python.exe"
    script = '''
import json
import sys
import pcbnew as pcb
board_name, library, entry, refs = sys.argv[1:]
references = set(json.loads(refs))
board = pcb.LoadBoard(board_name)
for footprint in board.GetFootprints():
    if footprint.GetReference() in references and footprint.GetFPIDAsString() == entry:
        if footprint.GetLayer() == pcb.B_Cu:
            footprint.Flip(footprint.GetPosition(), pcb.FLIP_DIRECTION_LEFT_RIGHT)
        footprint.SetOrientationDegrees(0)
        footprint.SetPosition(pcb.VECTOR2I(0, 0))
        pcb.PCB_IO_KICAD_SEXPR().FootprintSave(library, footprint)
        break
'''
    with tempfile.TemporaryDirectory(prefix="kicad-board-footprint-") as folder:
        library = Path(folder) / "embedded.pretty"
        library.mkdir()
        subprocess.run(
            [str(python), "-c", script, str(board), str(library), entry, json.dumps(refs)],
            check=True, timeout=30, capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        footprint = library / f"{entry.partition(':')[2]}.kicad_mod"
        return footprint.read_bytes() if footprint.is_file() else None
