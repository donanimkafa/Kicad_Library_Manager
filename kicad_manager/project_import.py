"""Read-only project scan and selective import into existing libraries."""
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
import json
import sqlite3
import re
import subprocess
import tempfile

from .catalog_data import FIELDS
from .catalog_records import save_record
from .common import kid, kicad_share, need
from .kicad_assets import asset_source_path, find_asset_library
from .native_parts import NativeParts
from .sexpr import ch, drop, edit, field, one, parse, ref, sexpr_children, sub, symtext, v
from .symbol_library import SymbolLibrary, VERSION


@dataclass
class Component:
    reference: str
    sheet: Path
    values: dict
    drawing: str
    board: Path | None = None
    uuid: str = ""
    local_symbol: Path | None = None
    local_fp: Path | None = None


def properties(node):
    props = {str(p[1]).casefold(): str(p[2]).strip() for p in ch(node, "property") if len(p) > 2}

    def get(*names):
        return next((props[n] for n in names if props.get(n) not in (None, "", "~")), "")

    return dict(resistance=get("value"), footprint=get("footprint"), symbol=v(node, "lib_id"),
                mpn=get("mpn", "manufacturer part number", "manufacturer part", "mfr part #"),
                maker=get("manufacturer", "maker", "mfr", "üretici"), description=get("description"),
                lcsc=get("lcsc", "lcsc part", "lcsc part #", "lcsc part number"),
                mouser=get("mouser", "mouser part number"), digikey=get("digikey", "digi-key"),
                datasheet=get("datasheet"), part_code=get("part code", "ipn"))


def scan_project(selected):
    selected = Path(selected).resolve()
    need(selected.is_file(), "Proje dosyası bulunamadı.")
    root = selected.parent
    sch = selected.with_suffix(".kicad_sch")
    pcb = selected.with_suffix(".kicad_pcb")
    rows, notes, visited = [], [], set()
    excluded = set()
    units = {}

    def scan(path):
        path = path.resolve()
        if path in visited:
            return
        visited.add(path)
        if not path.is_file() or path.suffix.lower() != ".kicad_sch":
            notes.append(f"Alt sayfa açılamadı · {path.name}")
            return
        text = path.read_text("utf-8-sig")
        sheet = parse(text)
        need(sheet[0] == "kicad_sch", "Geçersiz şematik.")
        symbols = {s[1]: s for s in ch(one(sheet, "lib_symbols"), "symbol")}
        drawings = {}
        for node in ch(sheet, "symbol"):
            data = properties(node)
            lib = data["symbol"]
            label = ref(node)
            if label.startswith("#") or lib.lower().startswith("power:") or v(node, "in_bom") == "no":
                if label and "?" not in label:
                    excluded.add(label)
                continue
            unit = v(node, "unit")
            if unit and label and "?" not in label:
                seen = units.setdefault((label, lib), set())
                if seen and unit not in seen:
                    seen.add(unit)
                    continue
                seen.add(unit)
            name = lib.partition(":")[2]
            source = v(node, "lib_name") or lib
            if source in symbols and name:
                if source not in drawings:
                    drawings[source] = symtext(text, symbols[source], name)
                for key, value in properties(symbols[source]).items():
                    if not data[key] and key not in ("symbol", "resistance"):
                        data[key] = value
            rows.append(Component(label, path, data, drawings.get(source, "")))
        for child in ch(sheet, "sheet"):
            filename = field(child, "Sheetfile") or field(child, "Sheet file")
            if filename:
                scan(path.parent / filename.replace("$" + "{KIPRJMOD}", str(root)))

    if sch.is_file():
        scan(sch)
    if pcb.is_file():
        by_ref = {}
        for row in rows:
            by_ref.setdefault(row.reference, []).append(row)
        for snippet in sexpr_children(pcb.read_text("utf-8-sig")):
            if not re.match(r"\(footprint\s", snippet):
                continue
            fp = parse(snippet)
            label = ref(fp)
            if (v(fp, "in_bom") == "no" or "exclude_from_bom" in (one(fp, "attr") or [])
                    or (label in excluded and label not in by_ref)):
                continue
            targets = by_ref.get(label, [])
            if not targets:
                data = properties(fp)
                data["footprint"] = fp[1]
                data["symbol"] = v(fp, "sheetfile_symbol") or data["symbol"]
                targets = [Component(label, pcb, data, "")]
                rows.extend(targets)
            for row in targets:
                if row.values["footprint"] and row.values["footprint"] != fp[1]:
                    notes.append(f"{label} · PCB footprint farklı, şematik esas alındı.")
                    continue
                row.values["footprint"] = fp[1]
                row.board = pcb
                row.uuid = v(fp, "uuid") or v(fp, "tstamp")
    need(sch.is_file() or pcb.is_file(), "Aynı isimli şematik veya PCB bulunamadı. Dosyayı doğrudan seçin.")
    return rows, notes


def split_ref(value):
    alias, sep, name = value.partition(":")
    for item in (alias, name):
        need(sep and item and item not in (".", "..") and not item.endswith((" ", "."))
             and not PureWindowsPath(item).is_reserved() and not re.search(r'[<>:"/\\|?*\x00-\x1f]', item),
             f"Geçersiz kütüphane referansı · {value}")
    return alias, name


EXPORT = """
import json, sys, pcbnew
board = pcbnew.LoadBoard(sys.argv[1])
io = pcbnew.PCB_IO_MGR.FindPlugin(pcbnew.PCB_IO_MGR.KICAD_SEXP)
names = json.load(sys.stdin)
for fp in board.GetFootprints():
    name = names.get(fp.m_Uuid.AsString().lower())
    if name:
        fp.SetFPIDAsString('Imported:' + name)
        fp.SetReference('REF**')
        fp.SetValue(name)
        io.FootprintSave(sys.argv[2], fp)
"""


def export_board(rows, work):
    names = {r.uuid.lower(): f"Item{i}" for i, r in enumerate(rows) if r.uuid}
    if not names:
        return {}
    folder = work / "Board.pretty"
    folder.mkdir()
    board = next(r.board for r in rows if r.uuid)
    result = subprocess.run([kid() / "python.exe", "-I", "-c", EXPORT, board, folder],
                            input=json.dumps(names), text=True, capture_output=True, timeout=120,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    need(result.returncode == 0, "KiCad PCB footprint dışa aktarımı başarısız.")
    return {uid: folder / (name + ".kicad_mod") for uid, name in names.items()}


def symbol_file(row, work, root):
    alias, name = split_ref(row.values["symbol"])
    if row.local_symbol:
        return row.local_symbol
    if not row.drawing:
        source = find_asset_library(alias, "symbols", root, kicad_share())
        need(source and source.is_file(), "Sembol kaynağı bulunamadı.")
        return source
    path = work / "Source.kicad_sym"
    path.write_text(f'(kicad_symbol_lib (version {VERSION}) (generator "kicad_manager")\n{row.drawing}\n)', "utf8")
    return path


def footprint_file(row, work, root, exported, native_target=None):
    alias, name = split_ref(row.values["footprint"])
    source = row.local_fp or exported.get(row.uuid.lower())
    if row.local_fp and native_target:
        # Several LCSC parts share a package name. Keep distinct downloads separate.
        existing = native_target / (name + ".kicad_mod")
        code = row.values["lcsc"]
        if existing.is_file() and re.fullmatch(r"C[0-9]+", code):
            old = parse(existing.read_text("utf-8-sig"))
            codes = set(re.findall(r"\bC[0-9]+\b", v(old, "tags").upper()))
            old_code = field(old, "LCSC").strip().upper()
            if old_code:
                codes = {old_code}
            if codes and code not in codes:
                name += "_" + code
    if not source or not source.is_file():
        lib = find_asset_library(alias, "footprints", root, kicad_share())
        need(lib and (lib / (name + ".kicad_mod")).is_file(), "Footprint kaynağı bulunamadı.")
        source = lib / (name + ".kicad_mod")
    text = source.read_text("utf-8-sig")
    fp = parse(text)
    need(fp[0] == "footprint" and v(fp, "layer") == "F.Cu", "Footprint yönünü doğrulayın.")
    edits = [sub(fp[1], name)]
    if source in exported.values():
        for item in ch(fp):
            if item[0] in ("sheetfile", "sheetname", "path", "locked", "component_classes"):
                edits.append(drop(item))
            elif item[0] == "property" and item[1] == "Value":
                edits.append(sub(item[2], name))
            elif item[0] == "property" and item[1] not in ("Reference", "Datasheet", "Description"):
                edits.append(drop(item))
        for pad in ch(fp, "pad"):
            edits.extend(drop(n) for n in ch(pad) if n[0] in ("net", "pinfunction", "pintype"))
    for model in ch(fp, "model"):
        if model[1].startswith("kicad-embed://"):
            continue
        path = asset_source_path(model[1], root, kicad_share())
        if path and path.is_file():
            if native_target and path.suffix.lower() in (".step", ".stp", ".wrl", ".stl", ".glb", ".iges", ".igs"):
                import os
                try:
                    relative = os.path.relpath(path.resolve(), work)
                except ValueError:
                    import shutil
                    relative = str(len(edits)) + "-" + path.name
                    shutil.copyfile(path, work / relative)
                edits.append(sub(model[1], Path(relative).as_posix()))
            else:
                edits.append(sub(model[1], path.resolve().as_posix()))
    target = work / (name + ".kicad_mod")
    target.write_text(edit(text, edits), "utf8")
    return target


def board_sources(rows, work):
    try:
        return export_board(rows, work)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def inspect_project(project):
    rows, notes = scan_project(project)
    root = Path(project).resolve().parent
    checks = []
    symbols, footprints = {}, {}
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        exported = board_sources(rows, work)
        for row in rows:
            key = (row.values["symbol"], row.drawing)
            if key not in symbols:
                try:
                    source = symbol_file(row, work, root)
                    name = split_ref(key[0])[1]
                    symbols[key] = "Var" if name in SymbolLibrary(source).symbols else "Eksik"
                except (OSError, ValueError, IndexError, KeyError, RuntimeError):
                    symbols[key] = "Eksik"
            fp = (row.values["footprint"], row.uuid.lower())
            if fp not in footprints:
                try:
                    path = footprint_file(row, work, root, exported)
                    models = ch(parse(path.read_text("utf8")), "model")
                    missing = [m for m in models if not m[1].startswith("kicad-embed://")
                               and not (Path(m[1]).is_absolute() and Path(m[1]).is_file())]
                    model = "Eksik" if missing else "Var" if models else "Tanımsız"
                    origin = "PCB" if fp[1] in exported and exported[fp[1]].is_file() else "Kütüphane"
                    footprints[fp] = (origin, model)
                except (OSError, ValueError, IndexError, KeyError, RuntimeError):
                    footprints[fp] = ("Eksik" if fp[0] else "Tanımsız", "—")
            checks.append((symbols[key], *footprints[fp]))
    return rows, notes, checks


def save_catalog_component(row, target, category, folder, root, exported):
    """Keep the committed IPN and managed library references available to the caller."""
    data = row.values
    need(category.strip() and data["resistance"], "Kategori ve değer gerekli.")
    assets = {"symbol": symbol_file(row, folder, root)}
    if data["footprint"]:
        assets["footprint"] = footprint_file(row, folder, root, exported).parent
    values = dict(data, category=category.strip())
    return save_record(
        target, None, None, None, [values.get(k, "") for k, _ in FIELDS],
        data["maker"], "{}", data["mpn"], project_assets=assets)


def transfer(rows, project, target, category, footprint_target=None):
    root = Path(project).resolve().parent
    target = Path(target)
    native = target.suffix.lower()
    need(target.exists(), "Hedef kütüphane bulunamadı.")
    store = NativeParts(target) if native == ".pretty" else None
    symbols = SymbolLibrary(target) if native == ".kicad_sym" else None
    need(store or symbols or target.name == "parts.sqlite", "Geçersiz hedef.")
    results = []
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        if footprint_target:
            need(symbols and Path(footprint_target).is_dir() and Path(footprint_target).suffix == ".pretty",
                 "Şematik ve footprint hedeflerini kontrol edin.")
            store = NativeParts(footprint_target)
        exported = board_sources(rows, work) if store or not symbols else {}
        for i, row in enumerate(rows):
            folder = work / str(i)
            folder.mkdir()
            data = row.values
            try:
                if symbols:
                    source = symbol_file(row, folder, root)
                    name = split_ref(data["symbol"])[1]
                    if store:
                        fp = footprint_file(row, folder, root, exported, native_target=store.path)
                        link = f"{store.path.stem}:{fp.stem}"
                        symbols.import_symbol(SymbolLibrary(source), name, footprint=link,
                                              files=store.footprint_changes(fp))
                        result = f"{name} → {link}"
                    else:
                        symbols.import_symbol(SymbolLibrary(source), name)
                        result = name
                elif store:
                    source = footprint_file(row, folder, root, exported, native_target=store.path)
                    result = store.import_footprint(source)
                else:
                    result, _, missing = save_catalog_component(row, target, category, folder, root, exported)
                    if missing:
                        result += " · 3B model bağlantısını kontrol edin"
                if row.uuid and (store or not symbols) and row.uuid.lower() not in exported:
                    result += " · PCB yerine kütüphane çizimi kullanıldı"
                results.append((True, result))
            except (OSError, ValueError, IndexError, KeyError, RuntimeError, sqlite3.Error) as error:
                results.append((False, str(error)))
    return results
