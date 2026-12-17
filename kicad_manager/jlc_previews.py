"""Preview the converted files from one JLC download before importing them."""

import subprocess
from xml.etree.ElementTree import ParseError

from .common import need
from .jlc_import import model_paths as models
from .previews import render_footprint_3d, render_library_entry, render_model_pose
from .project_import import split_ref


def render(row, field):
    """Return the PNG for a single asset. No KiCad library registration is needed."""
    return _render(row, field)


def render_pose(row, pose, view):
    """Preview the first model's proposed position without changing the download."""
    return _render(row, "model_3d", transform=(pose, view))


def _render(row, field, *, transform=None):
    need(field in ("symbol", "footprint", "model_3d"), "Geçersiz önizleme türü.")
    try:
        if field == "symbol":
            path = row.local_symbol
            need(path and path.is_file(), "Sembol dosyası bulunamadı.")
            _, name = split_ref(row.values["symbol"])
            directory, entry = path.parent, f"{path.stem}:{name}"
        else:
            path = row.local_fp
            need(path and path.is_file(), "Footprint dosyası bulunamadı.")
            directory, entry = path.parent.parent, f"{path.parent.stem}:{path.stem}"
            if field == "model_3d":
                if transform is not None:
                    return render_model_pose(path, models(row, require_all=True)[0], *transform)
                paths = models(row)
                need(paths, "Bu parça için STEP modeli bulunamadı.")
                return render_footprint_3d(directory, entry, str(paths[0]), directory, catalog=True)
        return render_library_entry(directory, entry, field, catalog=True)[0]
    except FileNotFoundError as error:
        tools = "KiCad 10 ve KiCad Python" if field == "model_3d" else "KiCad 10 ve Inkscape"
        raise ValueError(f"Önizleme için {tools} kurulumunu kontrol edin.") from error
    except subprocess.TimeoutExpired as error:
        raise ValueError("Önizleme zaman aşımına uğradı.") from error
    except (OSError, subprocess.CalledProcessError, ParseError, IndexError, KeyError) as error:
        raise ValueError("Önizleme oluşturulamadı.") from error
