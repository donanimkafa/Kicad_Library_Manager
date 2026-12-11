"""KiCad Manager — previews."""

from functools import lru_cache
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from .catalog_assets import embedded_symbol_library
from .common import kicad_cli, kicad_python, kicad_share, need, put, read
from .kicad_assets import (
    asset_source_path,
    find_asset_library,
    footprint_model,
    project_board_footprint,
)
from .sexpr import ch, drop, edit, parse, sub


@lru_cache(maxsize=64)
def render_library_entry(directory, entry, field, *, catalog=False):
    programs = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    cli = kicad_cli()
    inkscape = shutil.which("inkscape.com") or programs / "Inkscape" / "bin" / "inkscape.com"
    library, name = entry.split(":", 1)
    options = {"check": True, "capture_output": True, "timeout": 15,
               "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    with tempfile.TemporaryDirectory(prefix="kicad-preview-") as folder:
        if field == "symbol":
            command = ["sym", "export", "svg", "--symbol", name, "--output", folder,
                       str(directory / f"{library}.kicad_sym")]
        else:
            preview_library = Path(folder) / "preview.pretty"
            preview_library.mkdir()
            source = directory / f"{library}.pretty" / f"{name}.kicad_mod"
            target = preview_library / source.name
            if catalog:
                text = source.read_text(encoding="utf-8-sig")
                changes = []
                for node in ch(parse(text)):
                    if node[0] == "property" and node[1] in ("Reference", "Value"):
                        changes.append(sub(node[2], ""))
                    elif node[0] == "fp_text" and (node[1] in ("reference", "value")
                            or node[2] in ("${REFERENCE}", "${VALUE}", "%R", "%V")):
                        changes.append(drop(node))
                target.write_text(edit(text, changes), encoding="utf-8")
            else:
                shutil.copyfile(source, target)
            command = ["fp", "export", "svg", "--footprint", name,
                       "--layers", "F.Cu,F.SilkS,F.Fab,F.CrtYd",
                       "--output", folder, str(preview_library)]
        subprocess.run([str(cli), *command], **options)
        units = sorted(Path(folder).glob("*.svg"))
        if not units:
            raise ValueError("KiCad önizleme çizimi üretmedi.")
        svg = units[0]
        _, _, width, height = map(float, ET.parse(svg).getroot().get("viewBox").split())
        dimension = f"--export-width={1200 if catalog else 280}" if width >= height else (
            f"--export-height={1200 if catalog else 255}")
        png = svg.with_suffix(".png")
        area = ["--export-area-drawing"] if catalog and field == "footprint" else []
        subprocess.run([str(inkscape), str(svg), f"--export-filename={png}", dimension, *area], **options)
        return png.read_bytes(), len(units)


@lru_cache(maxsize=32)
def render_footprint_3d(directory, entry, explicit_model, schematic_folder, *, catalog=False):
    standard = kicad_share()
    library, name = entry.split(":", 1)
    model_name = explicit_model or footprint_model(directory, entry)
    if not model_name:
        raise ValueError("Footprint için 3B model tanımlanmamış.")
    model_path = asset_source_path(model_name, schematic_folder, standard)
    if model_path is None or not model_path.is_file():
        raise ValueError("3B model dosyası bulunamadı.")
    script = '''
import sys
import pcbnew as pcb
library, name, model_path, output = sys.argv[1:]
board = pcb.BOARD()
footprint = pcb.FootprintLoad(library, name)
footprint.SetPosition(pcb.VECTOR2I(pcb.FromMM(50), pcb.FromMM(50)))
footprint.Reference().SetVisible(False)
footprint.Value().SetVisible(False)
models = footprint.Models()
if len(models):
    model = models[0]
else:
    model = pcb.FP_3DMODEL()
    model.m_Scale.x = model.m_Scale.y = model.m_Scale.z = 1.0
model.m_Filename = model_path
model.m_Show = True
model.m_Opacity = 1
replacement = pcb.FP_3DMODEL()
for field in ("m_Filename", "m_Scale", "m_Offset", "m_Rotation", "m_Show", "m_Opacity"):
    setattr(replacement, field, getattr(model, field))
models.clear()
footprint.Add3DModel(replacement)
board.Add(footprint)
box = footprint.GetBoundingBox(False, False)
edge = pcb.PCB_SHAPE()
edge.SetShape(pcb.SHAPE_T_RECT)
edge.SetLayer(pcb.Edge_Cuts)
margin = pcb.FromMM(0.9)
edge.SetStart(pcb.VECTOR2I(box.GetLeft() - margin, box.GetTop() - margin))
edge.SetEnd(pcb.VECTOR2I(box.GetRight() + margin, box.GetBottom() + margin))
board.Add(edge)
pcb.SaveBoard(output, board)
'''
    options = dict(check=True, capture_output=True, timeout=30,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    with tempfile.TemporaryDirectory(prefix="kicad-3d-") as folder:
        board = Path(folder) / "preview.kicad_pcb"
        image = Path(folder) / "preview.png"
        subprocess.run([str(kicad_python()), "-c", script,
                        str(directory / f"{library}.pretty"), name, str(model_path), str(board)], **options)
        subprocess.run([str(kicad_cli()), "pcb", "render",
                        "--width", "960" if catalog else "300", "--height", "880" if catalog else "275",
                        "--side", "top", "--rotate", "-35,0,30",
                        "--output", str(image), str(board)], **options)
        return image.read_bytes()


def footprint_preview(library, name, part, mode, project):
    reference = f"{library.stem}:{name}"
    if mode == 2:
        return render_footprint_3d(library.parent, reference, part["model_3d"], project)
    return render_library_entry(library.parent, reference, "footprint")[0]


def schematic_preview(part, mode, schematic, refs=()):
    entry = part["symbol" if mode == 0 else "footprint"]
    if not re.fullmatch(r"[^:/\\]+:[^:/\\]+", entry):
        raise ValueError("Geçerli kütüphane referansı bulunamadı.")
    standard = kicad_share()
    project = schematic.parent if schematic.is_file() else schematic
    kind = "symbols" if mode == 0 else "footprints"
    lib, name = entry.split(":", 1)
    if mode == 0:
        library_text = embedded_symbol_library(schematic, entry)
        if library_text:
            with tempfile.TemporaryDirectory(prefix="kicad-embedded-") as folder:
                directory = Path(folder)
                (directory / "embedded.kicad_sym").write_text(library_text, encoding="utf-8")
                return render_library_entry(directory, f"embedded:{name}", "symbol")[0]
    library = find_asset_library(lib, kind, project, standard)
    if mode == 0:
        if library is None or not library.is_file() or library.suffix.lower() != ".kicad_sym":
            raise ValueError("Sembol şemada veya bağlı kütüphanelerde bulunamadı.")
        return render_library_entry(library.parent, f"{library.stem}:{name}", "symbol")[0]
    if library is not None and (library / f"{name}.kicad_mod").is_file():
        return footprint_preview(library, name, part, mode, project)
    content = project_board_footprint(schematic, entry, refs)
    if not content:
        raise ValueError("Footprint kütüphanede veya proje PCB dosyasında bulunamadı.")
    with tempfile.TemporaryDirectory(prefix="kicad-board-preview-") as folder:
        library = Path(folder) / "embedded.pretty"
        library.mkdir()
        (library / f"{name}.kicad_mod").write_bytes(content)
        return footprint_preview(library, name, part, mode, project)


def render_side(a):
    model=getattr(a,'model_override',None) or next((p for _,p in a.models if p),None)
    need(a.fpfile and model,'Erişilebilir model yok')
    # Use a disposable single-footprint library. Keep the first model transform.
    with tempfile.TemporaryDirectory(prefix='KPM_view_') as folder:
        folder=Path(folder);lib=folder/'Preview.pretty';lib.mkdir()
        s=read(a.fpfile);n=parse(s);changes=[sub(n[1],'Preview')]
        m=ch(n,'model')
        if m:
            j=next((j for j,(_,p) in enumerate(a.models) if p==model and j<len(m)),0)
            changes.extend(drop(z) for z in m if z is not m[j]);changes.append(sub(m[j][1],model.as_posix()))
        put(lib/'Preview.kicad_mod',edit(s,changes))
        return render_footprint_3d(folder,'Preview:Preview',model.as_posix(),folder)
