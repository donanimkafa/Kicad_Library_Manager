"""Download a single LCSC part in isolation and import selected KiCad assets."""
from dataclasses import replace
from pathlib import Path
from uuid import uuid4
import re
import shutil
import subprocess
import sys
import tempfile

from .common import APP_DIR, HOME, apply_files, content_hash, kicad_cli, need, read
from .custom_properties import read_properties, update_properties
from .model_pose import with_pose
from .native_parts import NativeParts
from .project_import import Component, footprint_file, properties, save_catalog_component, split_ref
from .sexpr import ch, drop, edit, field, parse, prop, raw, sub, symtext, v
from .symbol_library import SymbolLibrary, append_nodes, property_text

PACKAGE = "JLC2KiCadLib==1.3.2"
ENV_NAME = "jlc-1.3.2-py%d%d" % sys.version_info[:2]
RUNTIME = HOME / ENV_NAME
ENTRY = """import sys, importlib.metadata as md
sys.path.insert(0, sys.argv.pop(1))
entry = next(e for e in md.distribution('JLC2KiCadLib').entry_points
             if e.group == 'console_scripts' and e.name.lower() == 'jlc2kicadlib')
sys.exit(entry.load()())
"""


def code_from(text):
    text = text.strip().upper()
    if text.startswith(("HTTPS://", "HTTP://")):
        text = text.partition("?")[0].partition("#")[0].rstrip("/")
        match = re.search(r"[/_-](C[0-9]{1,12})(?:\.HTML?)?$", text)
        if match:
            return match[1]
    need(re.fullmatch(r"C[0-9]{1,12}", text),
         "Tek bir LCSC kodu veya ürün bağlantısı girin. Örnek: C25804")
    return text


def python_cmd():
    if getattr(sys, "frozen", False):
        return shutil.which("python") or shutil.which("py")
    if Path(sys.executable).name.lower() == "pythonw.exe":
        return str(Path(sys.executable).with_name("python.exe"))
    return sys.executable


def runtime_command(folder):
    return [python_cmd(), "-I", "-B", "-X", "utf8", "-c", ENTRY, str(folder)]


def command():
    for folder in (RUNTIME, APP_DIR / ".venv" / ENV_NAME):
        if (folder / "JLC2KiCadLib").is_dir() and python_cmd():
            return runtime_command(folder)
    exe = shutil.which("JLC2KiCadLib")
    if not exe and not getattr(sys, "frozen", False):
        exe = shutil.which("JLC2KiCadLib", path=str(Path(sys.executable).parent / "Scripts"))
    return [exe] if exe else []


def run(args, folder, timeout=120):
    try:
        result = subprocess.run(args, cwd=folder, capture_output=True, encoding="utf8", errors="replace",
                                timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise ValueError("İşlem zaman aşımına uğradı. Bağlantınızı kontrol edip tekrar deneyin.") from None
    if result.returncode:
        error = (result.stderr or result.stdout or "İşlem başarısız.").strip()
        raise ValueError(error[-450:])


def install():
    exe = python_cmd()
    need(exe, "Kurulum için Python ve pip gerekli.")
    HOME.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=HOME) as tmp:
        dest = Path(tmp) / "packages"
        run([exe, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "--no-cache-dir",
             "--target", str(dest), PACKAGE], tmp, 240)
        run([*runtime_command(dest), "--version"], tmp)
        dest.rename(RUNTIME)


def upgrade(folder, code):
    symbols = list(folder.glob("symbol/*.kicad_sym"))
    footprints = list(folder.glob("JLC.pretty/*.kicad_mod"))
    need(len(symbols) == len(footprints) == 1,
         f"{code} için sembol ve footprint alınamadı. LCSC kodunu ve EasyEDA kaydını kontrol edin.")
    cli = kicad_cli()
    need(cli.is_file(), "Dönüştürme için KiCad 10 kicad-cli bulunamadı. KICAD10_BIN_DIR yolunu kontrol edin.")
    # JLC2KiCadLib 1.3.2 emits legacy module coordinates and KiCad 6 symbols.
    # Let KiCad convert geometry, model offsets, pin and property syntax.
    sym = folder / "Converted.kicad_sym"
    pretty = folder / "Converted.pretty"
    run([cli, "fp", "upgrade", "--force", "-o", pretty, footprints[0].parent], folder)
    run([cli, "sym", "upgrade", "--force", "-o", sym, symbols[0]], folder)
    converted = list(pretty.glob("*.kicad_mod"))
    need(sym.is_file() and len(converted) == 1, f"{code} çizimleri KiCad biçimine dönüştürülemedi.")
    return sym, converted[0]


def prepare_symbol(path, code, product):
    lib = SymbolLibrary(path)
    need(len(lib.symbols) == 1, "Tek bir sembol bekleniyordu.")
    original, node = next(iter(lib.symbols.items()))
    data = properties(node)
    need(data["lcsc"].upper() == code, "İndirilen sembolün LCSC kodu istekle eşleşmedi.")
    # KiCad decodes {slash} in identifiers. Keep a valid library name and retain the actual value.
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", original).rstrip(" .")
    split_ref("JLC:" + name)
    edits = [sub(node[1], name)]
    for unit in ch(node, "symbol"):
        need(unit[1].startswith(original + "_"), "Sembol birimi tanınmadı.")
        edits.append(sub(unit[1], name + unit[1][len(original):]))
    values = {"Value": (data["resistance"] or original).replace("{slash}", "/"), "Footprint": ""}
    if product:
        need(code_from(product.code) == code, "Seçilen tedarikçi ürünü değişti.")
        values.update({"MPN": product.mpn, "Manufacturer": product.details.get("Üretici"),
                       "Description": product.description, "Datasheet": product.datasheet})
    additions = []
    for key, value in values.items():
        if not value and key != "Footprint":
            continue
        existing = prop(node, key)
        if existing:
            edits.append(sub(existing[2], value))
        elif value:
            additions.append(property_text(key, value))
    if additions:
        pos = prop(node, "Value").end
        edits.append((pos, pos, "\n" + "\n".join(additions)))
    path.write_text(edit(lib.text, edits), "utf8")
    return name, properties(SymbolLibrary(path).symbols[name])


def _valid_step(path, folder):
    if not (path.suffix.lower() in (".step", ".stp") and path.resolve().is_relative_to(folder.resolve())
            and path.is_file()):
        return False
    with path.open("rb") as stream:
        return stream.read(64).lstrip().startswith(b"ISO-10303-21;")


def model_paths(row, *, require_all=False):
    """Return validated STEP sources in the same order as the preview footprint."""
    nodes = ch(parse(read(row.local_fp)), "model") if row.local_fp and row.local_fp.is_file() else []
    paths = (Path(node[1]) for node in nodes if len(node) > 1 and isinstance(node[1], str))
    valid = tuple(path.resolve() for path in paths if _valid_step(path, row.sheet.parent))
    if require_all:
        need(valid and len(valid) == len(nodes), "Seçilen STEP dosyası bulunamadı veya geçersiz.")
    return valid


def prepare(folder, code, product=None):
    sym, fp = upgrade(folder, code)
    name, data = prepare_symbol(sym, code, product)
    data.update(lcsc=code, symbol=f"JLC:{name}", footprint=f"JLC:{fp.stem}")
    split_ref(data["footprint"])
    text = read(fp)
    root = parse(text)
    need(root[0] == "footprint" and v(root, "layer") == "F.Cu", "Geçersiz JLC footprint dosyası.")
    edits = []
    for model in ch(root, "model"):
        filename = model[1].replace("\\", "/").split("/")[-1]
        match = folder / "JLC.pretty" / "packages3d" / filename
        valid = Path(filename).name == filename and _valid_step(match, folder)
        edits.append(sub(model[1], match.resolve().as_posix()) if valid else drop(model))
    fp.write_text(edit(text, edits), "utf8")
    status = "Var" if edits and all(t[2] for t in edits) else "Eksik"
    row = Component(code, sym, data, "", local_symbol=sym, local_fp=fp)
    return [row], [], [("Var", "JLC", status)]


def download(text, product=None, *, install_missing=False):
    code = code_from(text)
    if not command() and install_missing:
        install()
    cmd = command()
    need(cmd, "JLC2KiCadLib kurulu değil.")
    temp = tempfile.TemporaryDirectory(prefix="kpm-jlc-")
    try:
        folder = Path(temp.name)
        args = [*cmd, code, "-dir", str(folder), "-symbol_lib", "JLC",
                "-footprint_lib", "JLC.pretty", "-models"]
        try:
            run([*args, "STEP"], folder)
        except ValueError as error:
            if "modules.easyeda.com" not in str(error):
                raise
            # The 3D service may be unavailable while the drawings API still works.
            run(args, folder)
        return temp, prepare(folder, code, product)
    except Exception:
        temp.cleanup()
        raise


class ReplacementRequired(ValueError):
    """Keep the user's approval tied to the exact targets and versions shown."""

    def __init__(self, targets):
        self.targets = targets
        super().__init__("Hedefte şu kayıtlar zaten var.\n\n" +
                         "\n".join(f"• {label}" for label, _ in targets))


def _confirm(targets, approved):
    if approved is not None:
        need(targets == approved, "Hedefler onay sırasında değişti. Kontrol edip tekrar aktarın.")
    elif targets:
        raise ReplacementRequired(targets)


def _standalone_models(sources, models):
    files = {}
    for source in sources:
        checksum = content_hash(source)
        target = models / checksum / source.name
        need(not target.is_symlink() and target.resolve().is_relative_to(models.resolve()),
             "Geçersiz 3B model hedefi.")
        if target.exists():
            need(content_hash(target) == checksum, f"Hedef 3B model değişmiş: {target}")
        files[target] = source
    return files


def _merge_properties(text, old_text, *, preserve_models=False, skip=()):
    """Keep local metadata and unselected model transforms when changing a drawing."""
    old, new = parse(old_text), parse(text)
    keep = [raw(old_text, p) for p in ch(old, "property")
            if len(p) > 2 and p[1] not in skip and not prop(new, p[1])]
    if preserve_models:
        keep.extend(raw(old_text, item) for item in ch(old, "model"))
    return append_nodes(text, new, keep) if keep else text


def _native_transfer(row, symbol, footprint, models, paths, work, approved, saved_assets):
    conflicts = {}
    files = {}
    library = SymbolLibrary(symbol) if symbol else None
    if library:
        original = name = split_ref(row.values["symbol"])[1]
        # The part may have been renamed locally since the previous import.
        matches = [key for key, node in library.symbols.items()
                   if field(node, "LCSC").strip().upper() == row.values["lcsc"]]
        if name not in matches:
            need(len(matches) <= 1, "Bu LCSC koduyla birden fazla sembol kayıtlı. Hedefi kontrol edin.")
            if matches:
                name = matches[0]
        old = library.symbols.get(name)
        if old:
            label = f"Şematik · {symbol.name} / {name}"
            conflicts[label, symbol] = content_hash(library.data)

    if footprint:
        folder = work / "prepared"
        folder.mkdir()
        fp = footprint_file(row, folder, row.sheet.parent, {}, native_target=footprint)
        target = footprint / fp.name
        need(not target.is_symlink(), "Footprint dosyası başka bir konuma bağlı.")
        previous = target.read_bytes() if target.is_file() else None
        if previous is not None:
            label = f"Footprint · {footprint.name} / {target.name}"
            conflicts[label, target] = content_hash(previous)
    _confirm(conflicts, approved)

    results = []
    if footprint:
        store = NativeParts(footprint)
        text = store.collect_relative_models(fp, read(fp), files)
        if previous is not None:
            text = _merge_properties(text, previous.decode("utf-8-sig"), preserve_models=not models)
        files[target] = text.encode("utf8")
        link = f"{footprint.stem}:{fp.stem}"
        results.append(link)
    elif models:
        files = _standalone_models(paths, models)
        results.extend(str(path) for path in files)

    if models:
        # Resolve the actual persisted file, including reuse of an existing STEP.
        model = v(parse(text), "model") if footprint else next(iter(files)).resolve().as_posix()
    if library:
        source = SymbolLibrary(row.local_symbol)
        library.check_source_version(source)
        snippet = symtext(source.text, source.symbols[original], name)
        if old:
            snippet = _merge_properties(snippet, raw(library.text, old), skip=("3D Model",) if models else ())
            custom = read_properties(old)
            if custom:
                snippet = update_properties(snippet, custom, original={})
        update = {"Footprint": link if footprint else field(old or [], "Footprint")}
        if models:
            update["3D Model"] = model
        node = parse(snippet)
        edits = []
        for key, value in update.items():
            item = prop(node, key)
            if item:
                edits.append(sub(item[2], value))
            elif value:
                edits.append((node.end - 1, node.end - 1, "\n" + property_text(key, value) + "\n"))
        snippet = edit(snippet, edits)
        content = (edit(library.text, [(old.start, old.end, snippet)]) if old else
                   append_nodes(library.text, library.root, [snippet]))
        results.insert(0, name)

    if footprint:
        need((target.read_bytes() if target.exists() else None) == previous,
             "Footprint aktarım sırasında değişti. Kontrol edip tekrar aktarın.")
    if library:
        library._save(content, files)
    else:
        apply_files(files, HOME / "footprint-backups" / uuid4().hex)
    # Publish only committed targets. Both the symbol name and the footprint
    # filename can change when matching an LCSC code or resolving a collision.
    if saved_assets is not None:
        if library:
            saved_assets.update(symbol=f"{symbol.stem}:{name}", symbol_library=symbol)
        if footprint:
            saved_assets.update(footprint=link, footprint_library=footprint)
        if models:
            saved_assets["model_3d"] = model
    return " · ".join(results)


def transfer_selected(row, *, symbol=None, footprint=None, models=None, catalog=None, category="", approved=None,
                      saved_assets=None, model_pose=None):
    """Use native destination paths or, for a catalog, symbol/footprint flags."""
    need(symbol or footprint or models, "En az bir dosya türü seçin.")
    need(model_pose is None or (footprint and models), "Hizalamayı kaydetmek için footprint ve 3B modeli seçin.")
    if catalog:
        need(symbol, "Veritabanına kaydetmek için şematik seçin.")
        need(Path(catalog).name == "parts.sqlite" and Path(catalog).is_file(), "Katalog bulunamadı.")
    else:
        if symbol:
            need(symbol.suffix.lower() == ".kicad_sym" and symbol.is_file(), "Şematik hedefi bulunamadı.")
        if footprint:
            need(footprint.suffix.lower() == ".pretty" and footprint.is_dir(), "Footprint hedefi bulunamadı.")
        if models:
            need(not models.is_symlink() and (not models.exists() or models.is_dir()), "Geçersiz 3B model hedefi.")
            if footprint:
                need(models.resolve() == (footprint.parent.parent / "models").resolve(),
                     "3B model hedefi footprint ile aynı çalışma alanında olmalı.")
    if symbol:
        need(row.local_symbol and row.local_symbol.is_file(), "İndirilen şematik bulunamadı.")
    if footprint or models:
        need(row.local_fp and row.local_fp.is_file(), "İndirilen footprint bulunamadı.")

    values = dict(row.values, model_3d="")
    if not footprint:
        values["footprint"] = ""
    selected = replace(row, values=values)
    with tempfile.TemporaryDirectory(prefix="kpm-selected-") as tmp:
        work = Path(tmp)
        paths = ()
        if models:
            paths = model_paths(row, require_all=True)
            if model_pose is not None:
                # The STEP stays byte-identical. Only the staged footprint holds the transform.
                selected.local_fp = work / "aligned" / row.local_fp.name
                selected.local_fp.parent.mkdir()
                selected.local_fp.write_text(with_pose(read(row.local_fp), model_pose), "utf8")
            if catalog and not footprint:
                need(len(set(paths)) == 1, "Birden fazla 3B model için footprint'i de seçin.")
                values["model_3d"] = paths[0].as_posix()
        elif footprint:
            # Strip model clauses in a copy so subsequent selections can still use the preview.
            text = read(row.local_fp)
            selected.local_fp = work / row.local_fp.name
            selected.local_fp.write_text(edit(text, [drop(node) for node in ch(parse(text), "model")]), "utf8")
        if not catalog:
            return _native_transfer(selected, symbol, footprint, models, paths, work, approved, saved_assets)

        from .jlc_catalog import find_existing, replace_existing
        existing = find_existing(catalog, row)
        conflicts = {}
        if existing:
            label = f"Database Lib · {existing[0]} · {existing[1][0]}"
            conflicts[label, catalog] = existing
        _confirm(conflicts, approved)
        if existing:
            ipn, record, missing = replace_existing(catalog, selected, existing, category, include_model=bool(models))
        else:
            ipn, record, missing = save_catalog_component(selected, catalog, category, work, row.sheet.parent, {})
        if saved_assets is not None:
            saved_assets.update(catalog=catalog, ipn=ipn, category=record[0], symbol=record[2])
            if footprint:
                saved_assets["footprint"] = record[3]
            if models:
                saved_assets["model_3d"] = record[4]
        return ipn + (" · 3B model bağlantısını kontrol edin" if missing else "")
