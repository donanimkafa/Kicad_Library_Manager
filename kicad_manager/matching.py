"""KiCad Manager — matching."""

from contextlib import closing
from pathlib import Path
from types import SimpleNamespace as NS
import collections
import json
import re
import shutil
import tempfile

from .storage_layout import asset_root
from .catalog_paths import portable_env
from .catalog_data import IMPORT_FIELDS, MAKER_ALIASES, TECH, TECH_ALIASES, registry_snapshot
from .catalog_import import prepare_symbols
from .common import digest, kid, need, norm, read, stamp
from .geometry import canonical, geom, modelpaths, symbol_source
from .global_index import GlobalIndex
from .library_tables import expand
from .matching_history import history
from .project_files import Project, matching_sheet
from .project_repair import export_fps
from .reuse_plan import ModelComparison, drawing_key, local_ipn, model_transform
from .sexpr import N, ch, field, one, parse, ref, v, walk


def valuekey(x):
    # Preserve SI prefix case, e.g. milliohm versus megaohm.
    return re.sub(r'\s+','',str(x)).replace('µ','u').replace('μ','u')


def attrkey(k): return re.sub('[^a-z0-9]','',k.casefold())


def meta(n):
    d={attrkey(a[1]):str(a[2]).strip() for a in ch(n,'property') if len(a)>2}
    get=lambda *ks:next((d[k] for k in ks if d.get(k)),'')
    out={k:get(*aliases) for k,aliases in IMPORT_FIELDS.items()}
    out.update(resistance=field(n,'Value'),category=field(n,'Category'),description=field(n,'Description'),datasheet=field(n,'Datasheet'),maker=get(*MAKER_ALIASES),ipn=get('ipn','internalpartnumber','kpyipn'))
    for k,aliases in TECH_ALIASES.items(): out[k]=get(*aliases)
    return out


def recordkey(r):
    return digest(json.dumps([r.sid,r.fid,{k:r.data.get(k,'') for k in ('resistance','maker','mpn','lcsc','mouser','digikey','part_code',*TECH)},drawing_key("sym", r.sym, r.geo), drawing_key("fp", r.fp, r.geo),
                              model_transform(r.fp), [(a,str(b or '')) for a,b in r.models]],sort_keys=True))


def guesscat(row,cats):
    if row.data.get('category') in cats:return row.data['category']
    prefix=re.match('[A-Za-z]+',row.refs[0]); prefix=prefix[0].upper() if prefix else ''
    choices={'R':['resistor','resistors','direnç','dirençler'],'C':['capacitor','capacitors','kondansatör','kondansatörler'],'L':['inductor','inductors'],'J':['connector','connectors','konnektör'],'D':['diode','diodes'],'Q':['transistor','transistors'],'U':['integrated circuits','ic','ics']}.get(prefix,[])
    return next((a for a in cats if norm(a) in choices),'')


def normmodels(n):
    return [(Path(a[1]).name,canonical(N(a[2:]))) for a in ch(n or [],'model')]


class MatchSession:
    def __init__(self,path,db,dbl,log=lambda s:None,sch=None,*,record_history=True):
        sch=matching_sheet(path,sch)
        self.db=Path(db).resolve(); self.dbl=Path(dbl).resolve(); self.log=log
        self.record_history=record_history
        self.tmp=tempfile.TemporaryDirectory(prefix='KPM_scan_'); self.work=Path(self.tmp.name)
        self.P=P=Project(path,kid(),log,sch=sch); self.notes=list(P.notes); self.rows=[]; self.cache={}
        self.notes.append('Ana şema • '+str(P.sch))
        self.notes.append('PCB • '+(str(P.pcb) if P.pcb in P.docs else 'Bulunamadı, yalnız şema tarandı. Beklenen dosya '+str(P.pcb)))
        self.base=self.db.parent; self.env,_=portable_env(self.db)
        need(P.sch in P.docs,'Eşleştirme için ana şema gerekli. Yalnız PCB içeren projelerde Yerel onarım seçeneğini kullanın.')
        self.snap=registry_snapshot(self.db)
        self.catalog_aliases = self.scoped_catalog_aliases()
        self.model_comparison = ModelComparison()
        self.extract(); self.global_index=GlobalIndex(self); self.reload()
    def scoped_catalog_aliases(self):
        libraries = self.P.libs["sym"]
        canonical_alias = f"KPY_{self.snap.cat}_Catalog"
        aliases = set() if canonical_alias in libraries else {canonical_alias}
        for alias, (kind, path) in libraries.items():
            if kind != "Database":
                continue
            if path.resolve() == self.dbl:
                aliases.add(alias)
                continue
            try:
                source = json.loads(read(path))["source"]["connection_string"]
                database = re.search(r"(?:^|;)\s*Database=([^;]+)", source, re.I)
                if database and Path(database[1]).resolve() == self.db:
                    aliases.add(alias)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return aliases

    def close(self): self.tmp.cleanup()
    def checksource(self):
        for p,h in self.P.hashes.items(): need(p.is_file() and digest(p.read_bytes())==h,'Proje değişti. Yeniden tarayın • '+str(p))
    def extract(self):
        P=self.P; root=self.work/'input';root.mkdir(); lib=root/'Scan';lib.mkdir()
        boards=[x for x in P.items if x.kind=='Footprint']
        if boards:
            shutil.copyfile(P.pcb,root/P.pcb.name)
            for x in boards:x.on=True
            export_fps(P,root,self.work,lib,'Scan',collections.defaultdict(list),False,self.notes,self.log)
        byref=collections.defaultdict(list); byuid=collections.defaultdict(list)
        for x in boards:
            byref[x.refs].append(x); byuid[v(x.node,'path').split('/')[-1]].append(x)
        grouped={}; seen=set()
        for item in P.items:
            if item.kind!='Sembol':continue
            for n in item.uses:
                if v(n,'exclude_from_bom')=='yes' or v(n,'in_bom')=='no':continue
                paths=ch(one(n,'instances'),'project')
                scope=next((a for a in paths if a[1]==P.file.stem),None)
                refs=sorted({str(a[1]) for a in walk(scope or one(n,'instances')) if a[0]=='reference'} or {str(ref(n))})
                refs=[a for a in refs if not a.startswith('#')]
                for label in refs:
                    opts=byref.get(label,[])
                    if not opts and v(n,'uuid') and len(refs)==1:opts=byuid.get(v(n,'uuid'),[])
                    board=opts[0] if len(opts)==1 else None
                    fid=board.id if board else field(n,'Footprint')
                    fpfile=None; fp=None; models=[]
                    if board:
                        seen.add(id(board)); fpfile=lib/'Footprints.pretty'/(board.target.partition(':')[2]+'.kicad_mod')
                        models=[tuple(a) for a in board.models]
                    elif ':' in fid:
                        alias,name=fid.split(':',1); typ,folder=P.libs['fp'].get(alias,('',None))
                        if typ=='KiCad' and folder and (folder/(name+'.kicad_mod')).is_file():fpfile=folder/(name+'.kicad_mod')
                        elif (P.root / f'{alias}.pretty' / f'{name}.kicad_mod').is_file():
                            fpfile = P.root / f'{alias}.pretty' / f'{name}.kicad_mod'
                    if fpfile:
                        fp=parse(read(fpfile))
                        if not board:models=modelpaths(fp,P.root,P.env)
                    sym=item.node; sid=v(n,'lib_id'); data=meta(n)
                    data['ipn'] = local_ipn(sid, self.snap.cat, self.catalog_aliases)
                    row=NS(sid=sid,fid=fid,data=data,sym=sym,fp=fp,fpfile=fpfile,models=models,geo=geom(sym,fp),refs=[],instances=[],boards=[],issues=set(),approved='',choice='',candidates=[],category='',manual=False,model_override=None)
                    key=recordkey(row); row=grouped.setdefault(key,row);row.key=key
                    if label not in row.refs:row.refs.append(label)
                    if not any(p==item.file and u.start==n.start for p,u in row.instances):row.instances.append((item.file,n))
                    if board and all(b is not board for b in row.boards):row.boards.append(board)
                    if len(opts)>1 or '?' in label:row.issues.add('Referans belirsiz')
                    if board and board.refs!=label:row.issues.add('PCB referansı farklı')
                    if board and field(n,'Footprint') and field(n,'Footprint').split(':')[-1]!=fid.split(':')[-1]:row.issues.add('Şema ve PCB ataması farklı')
                    if board and v(board.node,'path') and v(n,'uuid') and v(board.node,'path').split('/')[-1]!=v(n,'uuid') and not any(len(ch(d,'symbol'))>1 for d in [sym or []]):row.issues.add('Şema yolu farklı')
                    if not sym:row.issues.add('Gömülü sembol yok')
                    if not fp:row.issues.add('Footprint yok')
                    if not data['resistance']:row.issues.add('Değer yok')
        self.rows=list(grouped.values())
        # Normalize legacy notation (e.g. unnamed pins written as "~") with
        # KiCad itself before comparing drawings. Keep original nodes for export.
        convertible=[r for r in self.rows if r.sym]
        if convertible:
            self.log('Sembol biçimleri KiCad 10 ile karşılaştırmaya hazırlanıyor…')
            normalized=prepare_symbols(self,convertible,self.work)
            for r in convertible:
                r.geo=geom(normalized[r.key][1],r.fp)
                r.key=recordkey(r)
        related=collections.defaultdict(set)
        for row in self.rows:
            row.use_symbol='';row.use_fp='';row.apply_model=False
            for p,n in row.instances:related[(p,n.start)].add(row.key)
            for label in row.refs:related[label].add(row.key)
        for row in self.rows:
            if any(len(related[x])>1 for x in row.refs+[(p,n.start) for p,n in row.instances]):row.issues.add('Ortak birim veya alt sayfada farklı atamalar')
            row.refs.sort();row.category=guesscat(row,self.snap.cats)
        extra=[x.refs for x in boards if id(x) not in seen]
        if extra:self.notes.append('Şema listesi dışında kalan PCB öğeleri • '+', '.join(extra))
    def asset(self,ident):
        if ident in self.cache:return self.cache[ident]
        p=self.snap.parts[ident]; nodes=[]; files=[]; issues=[];symtext_source=None
        for key,kind in [('symbol','symbols'),('footprint','footprints')]:
            alias,_,name=p[key].partition(':'); folder=None; node=None; file=None
            if alias in self.snap.libs:
                typ,filename=self.snap.libs[alias]
                if typ==kind and Path(filename).name==filename:folder=asset_root(self.base)/kind/filename
            else:
                typ,folder=self.P.libs['sym' if key=='symbol' else 'fp'].get(alias,('',None))
                if typ!='KiCad':folder=None
            try:
                if folder and key=='symbol':
                    file=folder
                    symtext_source,node=symbol_source(file,name)
                elif folder and name and Path(name).name==name:
                    file=folder/(name+'.kicad_mod');node=parse(read(file))
            except (ValueError,OSError) as ex:issues.append(str(ex))
            if not node:issues.append(key+' kaynağı yok')
            nodes.append(node);files.append(file)
        models=modelpaths(nodes[1],self.base,self.env)
        if p.get('model_3d'):
            path=expand(p['model_3d'],self.env,self.base)
            if path.is_file() and not any(b==path for a,b in models):models.insert(0,(str(path),path))
        obj=NS(symtext_source=symtext_source,sym=nodes[0],fp=nodes[1],fpfile=files[1],symfile=files[0],geo=geom(*nodes),models=models,footprint_models=modelpaths(nodes[1],self.base,self.env),issues=issues,data=p)
        self.cache[ident]=obj;return obj
    def diff(self,r,i):
        a=self.asset(i); p=a.data; bad=list(sorted(r.issues))+a.issues
        if not r.geo[0] or r.geo[0]!=a.geo[0]:bad.append('Pinler farklı veya doğrulanamadı')
        if not r.geo[1] or r.geo[1]!=a.geo[1]:bad.append('Padler farklı veya doğrulanamadı')
        if r.geo[2]!=a.geo[2]:bad.append('Sembol çizimi farklı')
        if r.geo[3]!=a.geo[3]:bad.append('Footprint çizimi farklı')
        if r.geo[0] and a.geo[0] and drawing_key("sym", r.sym, r.geo) != drawing_key("sym", a.sym, a.geo):
            bad.append('Sembol veya pin ayarları farklı')
        if r.geo[1] and a.geo[1] and drawing_key("fp", r.fp, r.geo) != drawing_key("fp", a.fp, a.geo):
            bad.append('Footprint veya üretim ayarları farklı')
        if r.fp is not None and a.fp is not None:
            comparison = self.model_comparison
            target = NS(node=a.fp, models=getattr(a, 'footprint_models', a.models))
            if not comparison.fits(r, target, compare_override=True):
                bad.append('3D model, konum veya dönüş farklı')
        if valuekey(r.data['resistance'])!=valuekey(p['resistance']):bad.append('Değer farklı')
        for k in ('mpn','maker','lcsc','mouser','digikey',*TECH):
            if r.data.get(k) and p.get(k) and norm(r.data[k])!=norm(p[k]):bad.append(k+' farklı')
        return bad
    def reload(self):
        self.snap=registry_snapshot(self.db); self.cache={}
        self.model_comparison = ModelComparison()
        remembered = {}
        if self.record_history:
            with closing(history()) as h:
                remembered = dict(h.execute('SELECT k,ipn FROM decisions WHERE cat=?', (self.snap.cat,)))
        for r in self.rows:
            scores=[];data=r.data
            for i,p in self.snap.parts.items():
                reasons=[];score=0
                for k,points in [('mpn',80),('lcsc',70),('mouser',60),('digikey',60),('part_code',30)]:
                    if norm(data.get(k)) and norm(data[k])==norm(p[k]):score=max(score,points);reasons.append(k.upper())
                if norm(local_ipn(r.sid, self.snap.cat, self.catalog_aliases))==norm(i):score=max(score,90);reasons.append('IPN')
                if remembered.get(r.key)==i:score=110;reasons.append('Önceki onay')
                if valuekey(data['resistance'])==valuekey(p['resistance']):
                    score=max(score,10);reasons.append('Değer')
                    sid,fid=self.snap.src.get(i,(p['symbol'],p['footprint']))
                    if fid.split(':')[-1]==r.fid.split(':')[-1] and fid:
                        score+=3;reasons.append('Paket adı')
                    if sid==r.sid:score+=1;reasons.append('Sembol adı')
                sid,fid=self.snap.src.get(i,(p['symbol'],p['footprint']))
                if not score and r.fid and fid.split(':')[-1]==r.fid.split(':')[-1] and sid.split(':')[-1]==r.sid.split(':')[-1]:
                    score=1;reasons.append('Yalnız sembol ve paket adı')
                if score:scores.append((score,i,', '.join(reasons)))
            scores.sort(key=lambda x:(-x[0],x[1]));r.candidates=scores
            if r.approved not in self.snap.parts or (r.approved and self.diff(r,r.approved)):r.approved=''
            r.choice=r.approved or (scores[0][1] if scores else '')
            r.reason=scores[0][2] if scores else ''
            r.strong=False
            if r.choice:
                problems=self.diff(r,r.choice);p=self.snap.parts[r.choice]
                known=remembered.get(r.key)==r.choice
                own=local_ipn(r.sid,self.snap.cat,self.catalog_aliases)==r.choice
                exact=bool(data.get('mpn') and data.get('maker') and norm(data['mpn'])==norm(p['mpn']) and norm(data['maker'])==norm(p.get('maker')))
                unique=sum(1 for score,_,why in scores if score>=60)<=1
                r.strong=not problems and unique and (known or own or exact)
                if r.approved:r.state='Onaylı'
                elif problems:r.state='Fark var'
                elif r.strong:r.state='Güçlü'
                elif len(scores)>1:r.state='Çoklu aday'
                else:r.state='Aday'
            else:r.state='Eksik'
            if r.issues:r.state='İncele'
        if self.record_history:
            self.index()
    def index(self):
        with closing(history()) as h,h:
            h.execute('DELETE FROM usage WHERE cat=? AND project=?',(self.snap.cat,str(self.P.file)))
            for r in self.rows:
                i=r.approved or (r.choice if r.strong else '')
                h.execute('INSERT INTO usage VALUES(?,?,?,?,?,?)',(self.snap.cat,str(self.P.file),', '.join(r.refs),i,r.key,stamp()))
    def remember(self,r,i):
        need(not self.diff(r,i),'Bağlantı uygun değil • '+' / '.join(self.diff(r,i)))
        r.approved=r.choice=i;r.state='Onaylı'
        with closing(history()) as h,h:h.execute('INSERT OR REPLACE INTO decisions VALUES(?,?,?)',(self.snap.cat,r.key,i))
    def forget(self,r):
        r.approved=''
        with closing(history()) as h,h:h.execute('DELETE FROM decisions WHERE cat=? AND k=?',(self.snap.cat,r.key))
