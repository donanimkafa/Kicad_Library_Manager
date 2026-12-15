"""Managed files in new and legacy KiCad catalog layouts."""

import shutil
from pathlib import Path

from .common import local, need


CENTRAL_DIR = "KiCad_Kutuphane"
LAYOUT_MARKER = ".kpm_central"
ASSET_FOLDERS = ("symbols", "footprints", "models")
DEFAULT_WORKSPACE = Path.home() / "Desktop" / "KiCad_Calisma_Alani"
WORKSPACE_MARKER = ".kpm_workspace"


def workspace_model(reference, owner, root):
    value = reference.replace("\\", "/")
    for prefix in ("${KPM_LIBRARY_ROOT}/", "${KIPRJMOD}/"):
        if value.startswith(prefix):
            return root / value[len(prefix):]
    path = Path(value)
    if path.is_absolute():
        return path
    return next((folder / path for folder in (owner.parent, root, root / "models")
                 if (folder / path).is_file()), owner.parent / path)


def create_workspace(root):
    """Create empty library shelves without opening a catalog or registering KiCad paths."""
    root = Path(root).resolve()
    for name in ("catalogs", *ASSET_FOLDERS):
        folder = root / name
        need(folder.resolve() == folder, f"Çalışma alanı klasörü başka bir konuma bağlı • {folder}")
        folder.mkdir(parents=True, exist_ok=True)
    marker = root / WORKSPACE_MARKER
    if not marker.exists():
        marker.touch(exist_ok=False)
    return root


def asset_root(catalog_dir):
    return catalog_dir if (catalog_dir / LAYOUT_MARKER).is_file() else catalog_dir / "assets"


def asset_prefix(catalog_dir, kind):
    return (asset_root(catalog_dir) / kind).relative_to(catalog_dir).as_posix()


def asset_files(root):
    for kind in ASSET_FOLDERS:
        folder = root / kind
        need(not folder.is_symlink() and local(folder, root), f"Harici kütüphane dizini • {folder}")
        for path in folder.rglob("*"):
            need(not path.is_symlink() and local(path, folder), f"Harici kütüphane dosyası • {path}")
            if path.is_file():
                yield path


def copy_assets(source, target):
    for path in asset_files(source):
        destination = target / path.relative_to(source)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, destination)
