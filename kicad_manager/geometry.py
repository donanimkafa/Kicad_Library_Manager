"""KiCad Manager — geometry."""

from functools import lru_cache
from pathlib import Path
from uuid import uuid4
import json
import re

from .common import HOME, digest, need, put, read
from .library_tables import expand
from .sexpr import N, ch, drop, one, parse, prop, raw, symtext, v


def pinshape(n):
    if not n:return None
    rows=[]
    for u in ch(n,'symbol'):
        unit='_'.join(u[1].split('_')[-2:])
        for a in ch(u,'pin'):
            rows.append((unit,str(v(a,'number')),str(v(a,'name')),str(a[1]),tuple(map(str,one(a,'at')[1:])),str(v(a,'length'))))
    return sorted(rows) or None


def canonical(n,skip=()):
    if not isinstance(n,N):return str(n)
    return tuple(canonical(x,skip) for x in n if not (isinstance(x,N) and x and x[0] in skip))


def padshape(n):
    if not n:return None
    return sorted(repr(canonical(a,('uuid','tstamp','net','pinfunction','pintype','remove_unused_layers','keep_end_layers'))) for a in ch(n,'pad')) or None


def graphics(n,sym):
    if not n:return ''
    if sym:
        return digest(repr([(u[1].split('_')[-2:],canonical(N(u[2:]),('uuid','tstamp'))) for u in ch(n,'symbol')]))
    return digest(repr(sorted(repr(canonical(a,('uuid','tstamp','net','pinfunction','pintype'))) for a in ch(n) if a[0].startswith('fp_') or a[0] in ('pad','zone','clearance','solder_mask_margin','solder_paste_margin','solder_paste_ratio','attr'))))


def geom(sym,fp):
    return (pinshape(sym),padshape(fp),graphics(sym,True),graphics(fp,False))


def modelpaths(n,base,env):
    out=[]
    for a in ch(n or [],'model'):
        p=expand(a[1],env,base)
        out.append((str(a[1]),p if p.is_file() else None))
    return out


_boundaries=re.compile(rb'"(?:[^"\\]|\\.)*"|;[^\r\n]*|[()]')


_symhead=re.compile(rb'\(symbol\s+("(?:[^"\\]|\\.)*"|[^\s()]+)')


def symbol_ranges(path):
    st=path.stat()
    return _symbol_ranges(path,st.st_size,st.st_mtime_ns)


@lru_cache(maxsize=1024)
def _symbol_ranges(path,size,mtime):
    cache=HOME/'global-index-v1'/(digest(str(path))+'.json')
    try:
        stored=json.loads(read(cache))
        if stored[:2]==[size,mtime]:return stored[2]
    except (ValueError,OSError,TypeError,IndexError):pass
    data=path.read_bytes();depth=0;result={};start=None
    for m in _boundaries.finditer(data):
        token=data[m.start()]
        if token==40:
            if depth==1:start=m.start()
            depth+=1
        elif token==41:
            depth-=1
            if depth==1 and start is not None:
                h=_symhead.match(data,start)
                if h:
                    name=h[1].decode('utf8')
                    if name.startswith('"'):name=json.loads(name)
                    result[name]=[start,m.end()]
    need(depth==0,'Eksik sembol dosyası • '+str(path))
    try:
        cache.parent.mkdir(parents=True,exist_ok=True)
        tmp=cache.with_suffix('.'+uuid4().hex+'.tmp')
        put(tmp,json.dumps([size,mtime,result],ensure_ascii=False));tmp.replace(cache)
    except OSError:pass
    return result


def symbol_source(path,name,chain=()):
    need(name not in chain and len(chain)<32,'Döngüsel sembol kalıtımı')
    bounds=symbol_ranges(path).get(name)
    need(bounds,'Sembol bulunamadı • '+name)
    with path.open('rb') as f:
        f.seek(bounds[0]);s=f.read(bounds[1]-bounds[0]).decode('utf8')
    n=parse(s);need(n[0]=='symbol' and n[1]==name,'Sembol dizini değişti. Tekrar tarayın.')
    parent=v(n,'extends')
    if not parent:return s,n
    base,b=symbol_source(path,parent,chain+(name,))
    need(not ch(n,'symbol'),'Özel türetilmiş sembol elle incelenmeli.')
    changes=[]
    for a in ch(n):
        if a[0]=='extends':continue
        old=prop(b,a[1]) if a[0]=='property' else one(b,a[0])
        if old:changes.append(drop(old))
    extra='\n'.join(raw(s,a) for a in ch(n) if a[0]!='extends')
    changes.append((b.end-1,b.end-1,'\n'+extra+'\n'))
    text=symtext(base,b,name,more=changes)
    return text,parse(text)


def model_status(models):
    if not models:return 'Yok'
    count=sum(bool(p) for _,p in models)
    return 'Var' if count==len(models) else 'Kısmi' if count else 'Dosya eksik'


def fp_rules(n):
    # Include board fabrication settings outside the drawing/pad comparison.
    keys=('clearance','solder_mask_margin','solder_paste_margin','solder_paste_ratio',
          'zone_connect','thermal_width','thermal_gap','net_tie_pad_groups','attr','zone',
          'allow_soldermask_bridges','tenting','covering','plugging','capping','filling')
    return sorted(repr(canonical(x,('uuid','tstamp'))) for x in ch(n or []) if x[0] in keys)


def same_models(r,a):
    if not r.models:return not a.models or all(p for _,p in a.models)
    if len(r.models)!=len(a.models):return False
    if [canonical(N(x[2:])) for x in ch(r.fp,'model')]!=[canonical(N(x[2:])) for x in ch(a.node,'model')]:return False
    for (old,left),(new,right) in zip(r.models,a.models):
        if not right:return False
        if left:
            if left.resolve()!=right.resolve() and digest(left.read_bytes())!=digest(right.read_bytes()):return False
        elif Path(old).name.casefold()!=Path(new).name.casefold():return False
    return True


def safe_model(p):
    return p and p.is_file() and p.suffix.lower() in ('.step','.stp','.wrl','.glb','.iges','.igs','.stpz','.stl')
