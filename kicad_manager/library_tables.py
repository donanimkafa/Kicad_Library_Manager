"""KiCad Manager — library tables."""

from pathlib import Path
import json
import os
import re

from .common import kicad_config_dir, kid, read
from .sexpr import ch, one, parse, sexpr_children, v


def expand(s,env,base):
    for _ in range(5):
        z=re.sub(r'\$\{([^}]+)\}',lambda m:str(env.get(m[1],m[0])),str(s))
        if z==s: break
        s=z
    return base/Path(z.replace('\\','/'))


def env_for(root,bin):
    share=bin.parent/'share'/'kicad'; cfg=kicad_config_dir()
    e={'KICAD10_'+k+'_DIR':str(share/d) for k,d in [('SYMBOL','symbols'),('FOOTPRINT','footprints'),('3DMODEL','3dmodels')]}
    try: e.update(json.loads(read(cfg/'kicad_common.json'))['environment']['vars'])
    except (OSError,KeyError,ValueError,TypeError): pass
    e.update(os.environ); e['KIPRJMOD']=str(root)
    for version in range(6,10):
        for suffix in ('SYMBOL_DIR','FOOTPRINT_DIR','3DMODEL_DIR'):
            e.setdefault('KICAD'+str(version)+'_'+suffix,e['KICAD10_'+suffix])
    return e,cfg


def global_tables(root,bin,kind,notes):
    env,cfg=env_for(root,bin); name=kind+'-lib-table'; libs={}; seen=set()
    def load(p):
        if p in seen or not p.is_file(): return
        seen.add(p)
        try:
            for x in ch(parse(read(p)),'lib'):
                k=v(x,'name'); typ=v(x,'type'); path=expand(v(x,'uri'),env,root)
                if one(x,'disabled'): libs[k]=('Disabled',path)
                elif typ=='Table':
                    if not path.is_file():notes.append('Alt tablo bulunamadı • '+str(path))
                    else:load(path)
                else: libs[k]=(typ,path)
        except Exception as exc: notes.append(str(p)+' • '+str(exc))
    load(cfg/name)
    return libs


def library_table(path, root_name, entries):
    source = path.read_text(encoding="utf-8-sig") if path.exists() else f"({root_name}\n)\n"
    if not re.match(rf"\s*\({root_name}\b", source) or not source.rstrip().endswith(")"):
        raise ValueError(f"KiCad kütüphane tablosu okunamadı: {path.name}")
    known = {}
    for row in sexpr_children(source):
        if not re.match(r"\(lib\s", row):
            continue
        name = re.search(r'\(name\s+("(?:[^"\\]|\\.)*"|[^()\s]+)\)', row)
        uri = re.search(r'\(uri\s+("(?:[^"\\]|\\.)*"|[^()\s]+)\)', row)
        if name and uri:
            nickname, location = (json.loads(value) if value.startswith('"') else value for value in (name[1], uri[1]))
            known[nickname] = location
    additions = []
    for name, kind, asset in entries:
        location = asset.resolve().as_posix()
        if name in known:
            existing = expand(known[name],env_for(path.parent,kid())[0],path.parent)
            if existing.resolve() != asset.resolve():
                raise ValueError(f"Projede {name} adı başka bir kütüphaneye bağlı.")
            continue
        if kind == "Database" and any(
            Path(value.replace("${KIPRJMOD}", str(path.parent))).resolve() == asset.resolve()
            for value in known.values()
        ):
            continue
        additions.append(f'  (lib (name "{name}") (type "{kind}") (uri {json.dumps(location, ensure_ascii=False)}) (options "") (descr ""))')
    if not additions:
        return source
    return source.rstrip()[:-1].rstrip() + "\n" + "\n".join(additions) + "\n)\n"
