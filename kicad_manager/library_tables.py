"""KiCad Manager — library tables."""

from pathlib import Path
import json
import os
import re

from .common import kid, need, put, q, read
from .sexpr import ch, one, parse, sexpr_children, tok, v


def append_table(p,kind,nick,uri):
    tag=kind+'_lib_table'; s=read(p) if p.exists() else '('+tag+'\n (version 7)\n)\n'
    t=parse(s); need(t[0]==tag,'Geçersiz tablo '+str(p))
    line='\n (lib (name '+q(nick)+') (type "KiCad") (uri '+q(uri)+') (options "") (descr "Project Repair"))\n'
    put(p,s[:t.end-1]+line+s[t.end-1:])


def expand(s,env,base):
    for _ in range(5):
        z=re.sub(r'\$\{([^}]+)\}',lambda m:str(env.get(m[1],m[0])),str(s))
        if z==s: break
        s=z
    return base/Path(z.replace('\\','/'))


def env_for(root,bin):
    share=bin.parent/'share'/'kicad'; cfg=Path(os.getenv('APPDATA',str(Path.home()/'.config')))/'kicad'/'10.0'
    if os.environ.get('KICAD_CONFIG_HOME'):cfg=Path(os.environ['KICAD_CONFIG_HOME'])/'10.0'
    e={'KICAD10_'+k+'_DIR':str(share/d) for k,d in [('SYMBOL','symbols'),('FOOTPRINT','footprints'),('3DMODEL','3dmodels')]}
    try: e.update(json.loads(read(cfg/'kicad_common.json'))['environment']['vars'])
    except (OSError,KeyError,ValueError,TypeError): pass
    e.update(os.environ); e['KIPRJMOD']=str(root)
    for version in range(6,10):
        for suffix in ('SYMBOL_DIR','FOOTPRINT_DIR','3DMODEL_DIR'):
            e.setdefault('KICAD'+str(version)+'_'+suffix,e['KICAD10_'+suffix])
    return e,cfg


def tables(root,bin,kind,notes,global_only=False):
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
    if not global_only:load(root/name)
    return libs


def status(libs,id,kind,cache):
    nick,sep,name=id.partition(':')
    if not sep or nick not in libs: return 'Bağ yok'
    typ,p=libs[nick]
    if typ!='KiCad': return 'Belirsiz • '+typ
    if kind=='fp':
        if not p.is_dir(): return 'Yol eksik'
        return 'Bulundu' if (p/(name+'.kicad_mod')).is_file() else 'Kayıt yok'
    if not p.is_file(): return 'Yol eksik'
    if p not in cache:
        try:
            depth=0; prev=False; names=set()
            for m in tok.finditer(read(p)):
                t=m[0]
                if t.isspace() or t.startswith(';'): continue
                if prev: names.add(json.loads(t) if t.startswith('"') else t)
                prev=depth==2 and t=='symbol'
                if t=='(': depth+=1
                elif t==')': depth-=1
            cache[p]=names
        except (OSError,ValueError): cache[p]=None
    if cache[p] is None: return 'Okunamadı'
    return 'Bulundu' if name in cache[p] else 'Kayıt yok'


def project_library_table(path, root_name, entries):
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


def global_tables(root,bin,kind,notes):
    return tables(root,bin,kind,notes,global_only=True)
