"""KiCad Manager — global index."""

from contextlib import closing
from pathlib import Path
from types import SimpleNamespace as NS
import collections
import os
import re
import sqlite3

from .common import HOME, digest, need, read
from .geometry import (
    fp_rules,
    geom,
    model_status,
    modelpaths,
    same_models,
    symbol_ranges,
    symbol_source,
)
from .library_tables import env_for, global_tables
from .sexpr import parse, v


class GlobalIndex:
    def __init__(self,S):
        self.S=S;P=S.P;self.env,cfg=env_for(P.root,P.bin)
        self.names={};self.paths={};self.byname={};self.cache={};self.partial={};self.libraries={}
        self.model_files=collections.defaultdict(list)
        S.notes.append('KiCad global tabloları • '+str(cfg))
        for kind,label in [('sym','sembol'),('fp','footprint')]:
            S.log('Global '+label+' kütüphaneleri taranıyor…')
            start=len(S.notes);libs=global_tables(P.root,P.bin,kind,S.notes);self.libraries[kind]=libs
            index=self.paths[kind]={};lookup=self.byname[kind]=collections.defaultdict(list)
            if not (cfg/(kind+'-lib-table')).is_file():S.notes.append('Global tablo bulunamadı • '+str(cfg/(kind+'-lib-table')))
            for j,(alias,(typ,path)) in enumerate(libs.items()):
                if typ=='Disabled':continue
                if typ!='KiCad':
                    if typ!='Database':S.notes.append('Desteklenmeyen global kaynak • '+alias+' • '+typ)
                    continue
                if j%30==0:S.log('Global '+label+' • '+str(j+1)+' / '+str(len(libs))+' • '+alias)
                try:
                    if kind=='sym':entries=((name,path) for name in symbol_ranges(path))
                    else:
                        need(path.is_dir(),'Klasör bulunamadı • '+str(path))
                        entries=((p.stem,p) for p in path.glob('*.kicad_mod'))
                    for name,file in entries:
                        ref=alias+':'+name;index[ref]=file;lookup[name.casefold()].append(ref)
                except (ValueError,OSError) as e:S.notes.append('Global '+alias+' • '+str(e))
            self.partial[kind]=len(S.notes)>start
            self.names[kind]=sorted(index,key=str.casefold)
            S.notes.append('Global '+label+' • '+str(len(index))+' kayıt. Database tabloları ticari katalog olarak ayrı değerlendirilir.')
        folder=Path(self.env.get('KICAD10_3DMODEL_DIR',''))
        if folder.is_absolute() and folder.is_dir():
            for base,dirs,files in os.walk(folder):
                for f in files:
                    if Path(f).suffix.lower() in ('.step','.stp','.wrl','.stpz','.iges','.igs','.glb','.stl'):
                        self.model_files[Path(f).stem.casefold()].append(Path(base)/f)
        S.notes.append('Standart 3D dizini • '+str(folder)+' • '+str(sum(map(len,self.model_files.values())))+' dosya')
        for r in S.rows:
            r.global_hits={};r.links={};r.global_models=[]
            for kind,original in [('sym',r.sid),('fp',r.fid)]:
                name=original.partition(':')[2] or original
                hits=r.global_hits[kind]=[self.check(r,kind,k) for k in self.byname[kind].get(name.casefold(),[])]
                eligible=[a for a in hits if a.ok and (kind=='sym' or a.models_ok)]
                direct=next((a for a in eligible if a.ref==original),None)
                chosen=direct or (eligible[0] if len(eligible)==1 else None)
                r.links[kind]=chosen.ref if chosen else ''
            stems={Path(x.replace('\\','/')).stem.casefold() for x,_ in r.models}
            stems.add(r.fid.split(':')[-1].casefold())
            r.global_models=sorted({p for name in stems for p in self.model_files.get(name,[])},key=str)

    def check(self,r,kind,ref,fresh=False):
        P=self.S.P;alias,_,name=ref.partition(':')
        a=NS(ref=ref,path=self.paths[kind].get(ref),node=None,ok=False,models=[],models_ok=False,reason='',kind=kind)
        try:
            need(a.path,'Global kayıt artık bulunamıyor.')
            key=(kind,ref)
            if fresh or key not in self.cache:
                if kind=='sym':s,n=symbol_source(a.path,name)
                else:s=read(a.path);n=parse(s);need(n[0]=='footprint','Footprint biçimi desteklenmiyor.')
                self.cache[key]=(n,geom(n,None) if kind=='sym' else geom(None,n),digest(s))
            a.node,g,a.hash=self.cache[key]
            if kind=='fp':
                a.models=modelpaths(a.node,P.root,self.env)
                a.models_ok=same_models(r,a) if r.fp else False
            location=a.path if kind=='sym' else a.path.parent
            binding=P.libs[kind].get(alias)
            need(binding and binding[0]=='KiCad' and binding[1].resolve()==location.resolve(),'Proje aynı takma adı farklı kaynağa bağlıyor')
            need(alias not in self.S.snap.libs,'Katalog takma adıyla çakışıyor')
            j=0 if kind=='sym' else 1
            need(r.geo[j] and r.geo[j]==g[j],'Pinler farklı veya eksik' if j==0 else 'Padler farklı veya eksik')
            need(r.geo[j+2]==g[j+2],'Çizim farklı')
            if kind=='fp':need(fp_rules(r.fp)==fp_rules(a.node),'Üretim ayarları farklı')
            a.ok=True
            a.reason='Pinler ve çizim aynı' if kind=='sym' else ('Padler ve çizim aynı' if a.models_ok else 'Geometri aynı, 3D bağlantısını inceleyin')
        except (OSError,ValueError,IndexError,TypeError,KeyError,AttributeError) as e:a.reason=str(e)
        return a

    def deep(self,log):
        # Compare all names, including renamed drawings. Keep only small signatures
        # between scans. A hit is re-read and verified before it can be selected.
        count=skipped=0;HOME.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(HOME/'geometry_v1.sqlite',timeout=30)) as db:
            db.execute('CREATE TABLE IF NOT EXISTS shapes(file TEXT,name TEXT,stamp TEXT,shape TEXT,PRIMARY KEY(file,name))')
            for j,kind in enumerate(('sym','fp')):
                wanted=collections.defaultdict(list)
                for r in self.S.rows:
                    if r.geo[j]:wanted[digest(repr((r.geo[j],r.geo[j+2])))].append(r)
                if not wanted:continue
                counts={len(r.geo[j]) for rows in wanted.values() for r in rows}
                pattern=re.compile(rb'\(pin\s' if not j else rb'\(pad\s')
                files=collections.defaultdict(list)
                for ref,p in self.paths[kind].items():files[p].append(ref)
                for ix,(p,refs) in enumerate(files.items()):
                    if ix%25==0:log(('Sembol' if not j else 'Footprint')+' geometrisi • '+str(ix+1)+' / '+str(len(files)))
                    try:
                        st=p.stat();stamp=str((st.st_mtime_ns,st.st_size));buf=None
                        cached=dict(db.execute('SELECT name,shape FROM shapes WHERE file=? AND stamp=?',(str(p),stamp)))
                        for ref in refs:
                            name=ref.partition(':')[2];key=cached.get(name)
                            if key is None:
                                if buf is None:buf=p.read_bytes()
                                if j:fragment=buf
                                else:
                                    lo,hi=symbol_ranges(p)[name];fragment=buf[lo:hi]
                                if b'(extends' not in fragment and len(pattern.findall(fragment)) not in counts:continue
                                try:
                                    node=parse(fragment.decode('utf-8-sig'))
                                    if j:g=geom(None,node)
                                    else:
                                        if v(node,'extends'):node=symbol_source(p,name)[1]
                                        g=geom(node,None)
                                    key=digest(repr((g[j],g[j+2])))
                                except (OSError,ValueError,TypeError,IndexError,KeyError,AttributeError):
                                    skipped+=1;continue
                                db.execute('INSERT OR REPLACE INTO shapes VALUES(?,?,?,?)',(str(p),name,stamp,key))
                            for r in wanted.get(key,[]):
                                if any(a.ref==ref for a in r.global_hits[kind]):continue
                                a=self.check(r,kind,ref)
                                if a.ok:r.global_hits[kind].append(a);count+=1
                    except (OSError,ValueError,KeyError):
                        skipped+=1
                    if ix%50==0:db.commit()
            db.commit()
        result=f'{count} ek geometri adayı bulundu. {skipped} kayıt veya dosya okunamadı. Global kütüphaneler bölümünden seçim yapabilirsiniz.'
        self.S.notes.append(result);return result

    def validated(self,r,kind):
        ref=r.links[kind]
        if not ref:return None
        old=next(x for x in r.global_hits[kind] if x.ref==ref)
        a=self.check(r,kind,ref,True)
        need(a.ok and a.hash==old.hash,'Global kayıt değişti veya uyumsuz. Yeniden tarayın • '+ref+' • '+a.reason)
        need(kind!='fp' or all(p for _,p in a.models),'Global footprint model dosyası eksik • '+ref)
        return a


def global_state(S,r,kind):
    hits=r.global_hits[kind]
    if r.links[kind]:return 'Var • seçili'
    if any(a.ok for a in hits):return 'Var • incele'
    if hits:return 'Ad var • incele'
    return 'Tarama kısmi' if S.global_index.partial[kind] else 'Ad yok'


def global_3d(r):
    hits=r.global_hits['fp']
    if r.links['fp']:hits=[a for a in hits if a.ref==r.links['fp']]
    states=[model_status(a.models) for a in hits]
    if 'Var' in states:return 'Var' if r.links['fp'] else 'Aday'
    if r.global_models:return 'Dosya adayı'
    return next((x for x in states if x!='Yok'),'Yok')


def link_summary(r):
    return 'Sembol '+(r.links['sym'] or 'yerel')+'  /  Footprint '+(r.links['fp'] or 'yerel')
