"""Managed files in new and legacy KiCad catalog layouts."""

import shutil

from .common import local, need


CENTRAL_DIR = "KiCad_Kutuphane"
LAYOUT_MARKER = ".kpm_central"
ASSET_FOLDERS = ("symbols", "footprints", "models")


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
