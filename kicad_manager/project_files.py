"""KiCad Manager — project files."""

from pathlib import Path
import collections
import json
import os
import re
import stat

from .common import digest, local, need, read
from .library_tables import env_for, expand, status, tables
from .sexpr import ch, field, one, parse, ref, v


class Item:
    def __init__(self,kind,id,refs,state,file,node,uses=()):
        self.kind=kind; self.id=id; self.refs=refs; self.state=state; self.file=file
        self.node=node; self.uses=uses; self.on=bool(node) and state!='Bulundu' and not state.startswith('Belirsiz')
        self.models=[]; self.target=''; self.info=''
        for n in list(uses)+[node]:
            if not n: continue
            a=[field(n,k) for k in ('Value','MPN','Manufacturer Part Number','Manufacturer','IPN','LCSC','LCSC Part #')]
            self.info='   '.join(dict.fromkeys(x for x in a if x))
            if self.info: break
    def modelstate(self):
        if not self.models: return '—'
        bad=sum(1 for old,p in self.models if not p and not old.startswith('kicad-embed://'))
        if bad: return str(bad)+' eksik'
        return 'Gömülü yol' if any(p is None for _,p in self.models) else 'Mevcut'
    def row(self): return ['Evet' if self.on else '—',self.kind,self.refs,self.id,self.state,self.modelstate(),self.info,self.target]


class SheetChoice(ValueError):
    def __init__(self,project,candidates):
        self.project=project
        self.candidates=candidates
        lines=['Ana şema otomatik belirlenemedi.', 'Beklenen dosya',str(project.with_suffix('.kicad_sch'))]
        if candidates:
            lines+=['', 'Bulunan şemalar']+[str(p.relative_to(project.parent)) for p in candidates[:7]]
            if len(candidates)>7:lines.append('… ve '+str(len(candidates)-7)+' dosya daha')
        else:
            lines+=['','Proje dizininde taranabilir bir .kicad_sch bulunamadı. Eski .sch dosyalarını önce KiCad ile dönüştürün.']
        lines+=['','Proje tara ile ana .kicad_sch dosyasını seçebilirsiniz. Yalnız PCB varsa Yerel onarım seçeneğini kullanın.']
        super().__init__('\n'.join(lines))


def sheet_candidates(root):
    def allowed(p):
        n=p.name.casefold()
        return (not n.startswith(('.','~','_autosave-','kpm_report_')) and
                not n.endswith(('-backups','.pretty','.bak')) and
                not re.search(r'_(?:kpm|repaired)_\d',n) and
                not p.is_symlink() and
                not getattr(p.lstat(),'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT)
    for base,dirs,files in os.walk(root):
        base=Path(base)
        dirs[:]=[n for n in dirs if allowed(base/n)]
        for name in files:
            p=base/name
            if p.suffix.casefold()=='.kicad_sch' and allowed(p):yield p


def matching_sheet(project,selected=None):
    project=Path(project).resolve()
    need(project.is_file(),'Proje dosyası bulunamadı • '+str(project))
    expected=project.with_suffix('.kicad_sch')
    if selected is not None:
        p=Path(selected).resolve()
        need(p.is_file() and p.suffix.lower()=='.kicad_sch' and local(p,project.parent),
             'Ana şema proje klasöründe veya bir alt klasörde olmalıdır.\n'+str(p))
        return p
    if expected.is_file():return expected.resolve()
    candidates=sorted(sheet_candidates(project.parent),key=lambda p:(len(p.parts),str(p).casefold()))
    try:
        sheets=json.loads(read(project)).get('sheets',[])
        ids={s[0].casefold() for s in sheets if isinstance(s,list) and len(s)>1
             and isinstance(s[0],str) and s[0] and str(s[1]).casefold()=='root'}
    except (ValueError,OSError,AttributeError,TypeError):ids=set()
    if len(ids)==1:
        matches=[]
        for p in candidates:
            try:
                # Only the document UUID identifies a root. Never match a nested symbol UUID.
                with p.open('rb') as f:header=f.read(65536).lower()
                if next(iter(ids)).encode() not in header:continue
                doc=parse(read(p))
                if doc and doc[0]=='kicad_sch' and v(doc,'uuid').casefold() in ids:matches.append(p)
            except (OSError,ValueError,IndexError,AttributeError):continue
        if len(matches)==1:return matches[0].resolve()
        if matches:candidates=matches
    raise SheetChoice(project,candidates)


class Project:
    def __init__(self,file,bin,log=lambda x:None,sch=None):
        self.file=Path(file).resolve(); self.root=self.file.parent; self.bin=Path(bin)
        self.notes=[]; self.items=[]; self.docs={}; self.hashes={}; self.instances=[]
        self.env,_=env_for(self.root,self.bin)
        self.libs={k:tables(self.root,self.bin,k,self.notes) for k in ['sym','fp']}
        self.sch=self.file.with_suffix('.kicad_sch'); self.pcb=self.file.with_suffix('.kicad_pcb')
        if sch is not None:self.sch=Path(sch).resolve()
        if self.sch!=self.file.with_suffix('.kicad_sch'):
            self.notes.append('Seçilen ana şema • '+str(self.sch.relative_to(self.root))+
                              ' • Dosya adları ve dizinler korunur. KiCad’de bu şemayı doğrudan açın ve proje ayarlarını kontrol edin.')
        self.cache={}
        if self.sch.exists(): self.sheet(self.sch,log)
        if self.pcb.exists():
            log('PCB ve model yolları okunuyor…')
            b=self.doc(self.pcb); need(b[0]=='kicad_pcb','PCB okunamadı')
            for n in ch(b,'footprint'):
                it=Item('Footprint',n[1],ref(n),status(self.libs['fp'],n[1],'fp',self.cache),self.pcb,n)
                for m in ch(n,'model'):
                    p=expand(m[1],self.env,self.root)
                    it.models.append([str(m[1]),p.resolve() if p.is_file() else None])
                self.items.append(it)
        need(self.docs,'Aynı isimli .kicad_sch veya .kicad_pcb bulunamadı. Eski .sch projelerini önce KiCad ile dönüştürün.')
        for p in [self.file,self.root/'sym-lib-table',self.root/'fp-lib-table']:
            if p.is_file(): self.hashes[p]=digest(p.read_bytes())
    def doc(self,p):
        data=p.read_bytes(); s=data.decode('utf-8-sig'); n=parse(s)
        self.docs[p]=(s,n); self.hashes[p]=digest(data); return n
    def sheet(self,p,log):
        p=p.resolve()
        if p in self.docs: return
        need(local(p,self.root) and p.exists(),'Alt sayfa eksik veya proje klasörü dışında.\n'+str(p))
        log('Şema okunuyor • '+p.name)
        t=self.doc(p); need(t[0]=='kicad_sch','Şema okunamadı '+str(p))
        defs={x[1]:x for x in ch(one(t,'lib_symbols'),'symbol')}
        groups=collections.defaultdict(list)
        for n in ch(t,'symbol'):
            key=v(n,'lib_name') or v(n,'lib_id')
            groups[key].append(n); self.instances.append((p,n))
        for key,uses in groups.items():
            d=defs.get(key); id=v(uses[0],'lib_id')
            refs=', '.join(dict.fromkeys(ref(n) for n in uses))
            st=status(self.libs['sym'],id,'sym',self.cache) if d else 'Gömülü veri yok'
            self.items.append(Item('Sembol',id,refs,st,p,d,uses))
        for sh in ch(t,'sheet'):
            name=field(sh,'Sheetfile') or field(sh,'Sheet file')
            need(name and not Path(name).is_absolute() and '$' not in name,'Alt sayfa için göreli yol gerekli • '+str(name))
            self.sheet(p.parent/name,log)
