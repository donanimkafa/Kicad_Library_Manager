"""KiCad Manager — github files."""

from pathlib import Path
from pathlib import PurePosixPath
from urllib.error import HTTPError
from urllib.error import URLError
from urllib.parse import quote
from urllib.parse import unquote
from urllib.parse import urlsplit
from urllib.request import Request
from urllib.request import urlopen
import json
import os
import re
import threading

from .github import github_repository_url
from .kicad_assets import find_asset_library, project_board_footprint
from .sexpr import sexpr_children


def github_read(url, limit):
    request = Request(url, headers={"User-Agent": "KiCad-Parca-Yoneticisi"})
    try:
        with urlopen(request, timeout=20) as response:
            data = response.read(limit + 1)
    except HTTPError as error:
        if error.code == 404:
            raise FileNotFoundError("GitHub dosyası veya herkese açık depo bulunamadı.") from error
        if error.code in (403, 429):
            raise ValueError("GitHub erişimi veya anonim sorgu limiti nedeniyle işlem tamamlanamadı.") from error
        if error.code == 422:
            raise FileNotFoundError("GitHub dalı veya commit bulunamadı.") from error
        raise OSError(f"GitHub HTTP {error.code} hatası verdi.") from error
    except URLError as error:
        raise OSError("GitHub bağlantısı kurulamadı.") from error
    if len(data) > limit:
        raise ValueError("GitHub dosyası önizleme için çok büyük.")
    return data


class GitHubProjectFiles:
    def __init__(self, url, root):
        parsed = urlsplit(url.strip())
        pieces = unquote(parsed.path).strip("/").split("/")
        if parsed.scheme != "https" or parsed.netloc.lower() != "github.com" or len(pieces) < 2:
            raise ValueError("Herkese açık bir https://github.com/ bağlantısı gir.")
        owner, repo = pieces[0], pieces[1].removesuffix(".git")
        self.repo = github_repository_url(f"{owner}/{repo}").removeprefix("https://github.com/").removesuffix(".git")
        self.root = root.resolve()
        self.lock = threading.Lock()
        api = f"https://api.github.com/repos/{self.repo}"
        tail = pieces[2:]
        target = ""
        if not tail:
            info = json.loads(github_read(api, 1024 * 1024))
            commit = json.loads(github_read(f"{api}/commits/{quote(info['default_branch'], safe='')}", 8 * 1024 * 1024))
        elif tail[0] in ("blob", "tree") and len(tail) >= 2:
            # Branch names can contain slashes. Try the shortest plausible ref first.
            for cut in range(2, len(tail) + (tail[0] == "tree")):
                ref = quote("/".join(tail[1:cut]), safe="")
                try:
                    commit = json.loads(github_read(f"{api}/commits/{ref}", 8 * 1024 * 1024))
                    target = "/".join(tail[cut:])
                    break
                except FileNotFoundError:
                    continue
            else:
                raise ValueError("Bağlantıdaki GitHub dalı bulunamadı.")
        else:
            raise ValueError("Depo, klasör veya KiCad dosyası bağlantısını gir.")
        self.commit = commit["sha"]
        tree_sha = commit["commit"]["tree"]["sha"]
        tree = json.loads(github_read(f"{api}/git/trees/{tree_sha}?recursive=1", 12 * 1024 * 1024))
        if tree.get("truncated"):
            raise ValueError("GitHub dosya listesini eksik döndürdü. Bu depo bu sürüm için çok büyük.")
        self.files = {item["path"] for item in tree["tree"] if item["type"] == "blob" and item["mode"] in ("100644", "100755")}
        if tail and tail[0] == "blob":
            schematic = str(PurePosixPath(target).with_suffix(".kicad_sch"))
            self.projects = [schematic] if target.endswith((".kicad_pro", ".kicad_sch")) and schematic in self.files else []
        else:
            matching = {path for path in self.files if not target or path.startswith(target.rstrip("/") + "/")}
            schematics = {path for path in matching if path.endswith(".kicad_sch")}
            self.projects = sorted(schematics, key=lambda path: (
                str(PurePosixPath(path).with_suffix(".kicad_pro")) not in self.files, path.casefold()
            ))
        if not self.projects:
            raise ValueError("Bu bağlantıda okunabilir bir .kicad_sch dosyası bulunamadı.")

    def fetch(self, path):
        if path not in self.files:
            return None
        relative = PurePosixPath(path)
        if relative.is_absolute() or any(
            part in ("", ".", "..") or re.search(r'[<>:"\\|?*\x00-\x1f]', part)
            or part.endswith((".", " ")) for part in relative.parts
        ):
            raise ValueError("Depoda desteklenmeyen bir dosya yolu var.")
        target = self.root.joinpath(*relative.parts)
        with self.lock:
            if not target.is_file():
                data = github_read(f"https://raw.githubusercontent.com/{self.repo}/{self.commit}/{quote(path)}", 48 * 1024 * 1024)
                if data.startswith(b"version https://git-lfs.github.com/spec/"):
                    raise ValueError("Git LFS dosyaları bu sürümde içe aktarılamıyor.")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
        return target

    def relative(self, folder, value):
        value = value.replace("\\", "/").replace("${KIPRJMOD}", folder.as_posix())
        if "${" in value:
            return None
        candidate = (folder / value).resolve()
        if not candidate.is_relative_to(self.root):
            return None
        return candidate.relative_to(self.root).as_posix()

    def stage_schematic(self, path):
        pending = [path]
        visited = set()
        main = self.fetch(path)
        if main is None:
            raise FileNotFoundError("Ana şema bulunamadı.")
        project = main.parent
        for name in ("sym-lib-table", "fp-lib-table", main.with_suffix(".kicad_pro").name):
            if (repo_path := self.relative(project, name)) is not None:
                self.fetch(repo_path)
        while pending:
            relative = pending.pop()
            if relative in visited:
                continue
            visited.add(relative)
            schematic = self.fetch(relative)
            if schematic is None:
                raise FileNotFoundError(f"Alt şema bulunamadı: {relative}")
            for node in sexpr_children(schematic.read_text(encoding="utf-8-sig")):
                if not node.startswith("(sheet") or re.match(r"\(sheet\s", node) is None:
                    continue
                for prop in sexpr_children(node):
                    sheet = re.match(r'\(property\s+"Sheetfile"\s+"([^"]+)"', prop, re.IGNORECASE)
                    if sheet:
                        child = self.relative(schematic.parent, sheet[1])
                        if child is None:
                            raise ValueError(f"Alt şema yolu depo dışında: {sheet[1]}")
                        pending.append(child)
        return main

    def stage_part(self, part, mode, schematic, refs):
        project = schematic.parent
        standard = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "KiCad" / "10.0" / "share" / "kicad"
        kind, field = ("symbols", "symbol") if mode == 0 else ("footprints", "footprint")
        alias, separator, name = part[field].partition(":")
        if not separator or not re.fullmatch(r"[^:/\\]+", alias) or not re.fullmatch(r"[^:/\\]+", name):
            return
        table_path = project / ("sym-lib-table" if mode == 0 else "fp-lib-table")
        if table_path.is_file():
            for row in sexpr_children(table_path.read_text(encoding="utf-8-sig")):
                library = re.search(r'\(name\s+"([^"]+)"\)', row)
                uri = re.search(r'\(uri\s+"([^"]+)"\)', row)
                if library and uri and library[1] == alias:
                    location = uri[1] if mode == 0 else f"{uri[1].rstrip('/')}/{name}.kicad_mod"
                    if (relative := self.relative(project, location)) is not None:
                        self.fetch(relative)
                    break
        adjacent = f"{alias}.kicad_sym" if mode == 0 else f"{alias}.pretty/{name}.kicad_mod"
        if (relative := self.relative(project, adjacent)) is not None:
            self.fetch(relative)
        if mode == 0:
            return
        library = find_asset_library(alias, kind, project, standard)
        footprint = library / f"{name}.kicad_mod" if library else None
        if footprint and footprint.is_file():
            content = footprint.read_bytes()
        else:
            if (relative := self.relative(project, schematic.with_suffix(".kicad_pcb").name)) is not None:
                self.fetch(relative)
            content = project_board_footprint(schematic, part[field], refs) if mode == 2 else None
        if mode == 2:
            models = [part["model_3d"]]
            if content:
                for node in sexpr_children(content.decode("utf-8-sig")):
                    model = re.match(r'\(model\s+"([^"]+)"', node)
                    if model:
                        models.append(model[1])
            for model in filter(None, models):
                if (relative := self.relative(project, model)) is not None:
                    self.fetch(relative)
