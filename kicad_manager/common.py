"""KiCad Manager — common."""

from pathlib import Path
import datetime
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile


def digest(s): return hashlib.sha256(s if isinstance(s,bytes) else s.encode()).hexdigest()


def read(p): return p.read_bytes().decode('utf-8-sig')


def put(p,s): p.write_bytes(s.encode('utf-8'))


def q(s): return json.dumps(str(s),ensure_ascii=False)


def need(ok,msg):
    if not ok: raise ValueError(msg)


def clean(s): return re.sub(r'[^A-Za-z0-9_.+-]+','_',s).strip(' .')[:88] or 'Part'


def kid():
    p=Path(os.getenv('ProgramFiles','C:/Program Files'))/'KiCad'/'10.0'/'bin'
    return Path(shutil.which('kicad-cli')).parent if not p.exists() and shutil.which('kicad-cli') else p


def run(args):
    r=subprocess.run(list(map(str,args)),capture_output=True,timeout=450,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    need(r.returncode==0,'KiCad işlemi başarısız '+str(r.returncode)+'\n'+(r.stdout+r.stderr).decode('utf8','replace')[-1500:])


def local(p,root): return p.resolve().is_relative_to(root.resolve())


def copy_project(src,dest,notes,exclude=()):
    def ignore(base,names):
        skip=[]
        for n in names:
            p=Path(base)/n
            if p.resolve() in exclude or n in ('kataloglar.local.json','github.local.json','github-publish.local.json'):skip.append(n)
            elif n in ('.git','.svn','__pycache__','fp-info-cache') or n.endswith(('.lck','.kicad_prl','-backups')) or n.startswith(('~','_autosave-')): skip.append(n)
            elif p.is_symlink() or getattr(p.lstat(),'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT:
                skip.append(n); notes.append('Bağlantı atlandı • '+str(p))
        return skip
    shutil.copytree(src,dest,ignore=ignore,copy_function=shutil.copyfile,dirs_exist_ok=True)


def file_atomic(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            if isinstance(content, Path):
                with content.open("rb") as source:
                    shutil.copyfileobj(source, file)
            else:
                file.write(content)
        except Exception:
            file.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def content_hash(content):
    if isinstance(content, Path):
        checksum = hashlib.sha256()
        with content.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                checksum.update(block)
        return checksum.hexdigest()
    return digest(content) if content is not None else None


def apply_files(changes, backup, *, commit=None):
    previous = {path: content_hash(path) if path.exists() else None for path in changes}
    expected = {path: content_hash(data) for path, data in changes.items()}
    changed = [path for path in changes if expected[path] != previous[path]]
    if not changed:
        if commit:
            commit()
        return 0
    backup.mkdir(parents=True, exist_ok=True)
    saved = {}
    for index, path in enumerate(changed):
        if previous[path] is None:
            saved[path] = None
            continue
        target = backup / f"{index}_{path.name}"
        shutil.copyfile(path, target)
        need(content_hash(target) == previous[path], "Dosya eşzamanlı değişti • " + str(path))
        saved[path] = target
    manifest = {str(path): target.name if target else None for path, target in saved.items()}
    put(backup / "files.json", json.dumps(manifest, indent=2, ensure_ascii=False))
    done = []
    try:
        for path in changed:
            need((content_hash(path) if path.exists() else None) == previous[path],
                 "Dosya eşzamanlı değişti • " + str(path))
            data = changes[path]
            if data is None:
                path.unlink()
            else:
                need(content_hash(data) == expected[path], "Hazırlanan dosya değişti • " + str(path))
                file_atomic(path, data)
            done.append(path)
        if commit:
            commit()
    except Exception:
        for path in reversed(done):
            if saved[path] is None:
                path.unlink(missing_ok=True)
            else:
                file_atomic(path, saved[path])
        raise
    return len(changed)


HOME=Path(os.getenv('LOCALAPPDATA',str(Path.home())))/'KiCadLibraryProjectManager'


def stamp(): return datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')


def norm(x): return ' '.join(str(x or '').strip().casefold().split())


PACKAGE_DIR = Path(__file__).resolve().parent
APP_DIR = PACKAGE_DIR.parent
LAUNCHER_PATH = APP_DIR / "KiCad_Manager.pyw"
