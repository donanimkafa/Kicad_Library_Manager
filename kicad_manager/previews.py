"""KiCad Manager — previews."""

from functools import lru_cache
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from .common import kicad_cli, kicad_python, kicad_share, need
from .kicad_assets import asset_source_path, entry_path, file_version, footprint_model
from .model_pose import validate_pose, with_pose
from .sexpr import ch, drop, edit, parse, sub


def render_library_entry(directory, entry, field, *, catalog=False):
    version = file_version(entry_path(directory, entry, field))
    return _render_entry(directory, entry, field, catalog, version)


@lru_cache(maxsize=64)
def _render_entry(directory, entry, field, catalog, version):
    programs = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
    cli = kicad_cli()
    inkscape = shutil.which("inkscape.com") or programs / "Inkscape" / "bin" / "inkscape.com"
    library, name = entry.split(":", 1)
    options = {"check": True, "capture_output": True, "timeout": 15,
               "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    with tempfile.TemporaryDirectory(prefix="kicad-preview-") as folder:
        if field == "symbol":
            # KiCad can hold its input open while Windows replaces a renamed part.
            source = directory / f"{library}.kicad_sym"
            if catalog:
                source = shutil.copyfile(source, Path(folder) / "preview.kicad_sym")
            command = ["sym", "export", "svg", "--symbol", name, "--output", folder, str(source)]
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


def render_footprint_3d(directory, entry, explicit_model, schematic_folder, *, catalog=False):
    standard = kicad_share()
    model_name = explicit_model or footprint_model(directory, entry)
    if not model_name:
        raise ValueError("Footprint için 3B model tanımlanmamış.")
    model_path = asset_source_path(model_name, schematic_folder, standard)
    if model_path is None or not model_path.is_file():
        raise ValueError("3B model dosyası bulunamadı.")
    footprint = entry_path(directory, entry, "footprint")
    return _render_3d(footprint, model_path, catalog, file_version(footprint), file_version(model_path))


def render_model_pose(footprint, model_path, pose, view):
    """Render an edited model on a temporary footprint, leaving both source files intact."""
    need(view in ("top", "side", "iso"), "Geçersiz 3B görünüm.")
    footprint, model_path = Path(footprint), Path(model_path)
    need(footprint.is_file(), "Footprint dosyası bulunamadı.")
    need(model_path.is_file(), "3B model dosyası bulunamadı.")
    return _render_3d(footprint, model_path, True, file_version(footprint), file_version(model_path),
                      validate_pose(pose), view)


@lru_cache(maxsize=32)
def _render_3d(footprint, model_path, catalog, footprint_version, model_version, pose=None, view="iso"):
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
        width, height = (960, 880) if catalog else (300, 275)
        if catalog:
            # Stage after the cache lookup so revisiting a pose reuses its PNG.
            source = footprint
            footprint = Path(folder) / "preview.pretty" / source.name
            footprint.parent.mkdir()
            if pose is None:
                shutil.copyfile(source, footprint)
            else:
                text = with_pose(source.read_text(encoding="utf-8-sig"), pose)
                footprint.write_text(text, encoding="utf-8")
                width, height = 720, 640
        camera = ["--side", "front" if view == "side" else "top"]
        if view == "iso":
            camera.extend(["--rotate", "-35,0,30"])
        subprocess.run([str(kicad_python()), "-c", script,
                        str(footprint.parent), footprint.stem, str(model_path), str(board)], **options)
        subprocess.run([str(kicad_cli()), "pcb", "render",
                        "--width", str(width), "--height", str(height), *camera,
                        "--output", str(image), str(board)], **options)
        return image.read_bytes()
