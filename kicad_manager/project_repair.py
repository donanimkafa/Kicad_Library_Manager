"""KiCad Manager — project repair."""

from pathlib import Path
import collections
import csv
import datetime
import html
import json
import re
import tempfile
import xml.etree.ElementTree as ET

from .common import LAUNCHER_PATH, clean, copy_project, digest, local, need, put, read, run
from .library_tables import append_table, status, tables
from .sexpr import N, ch, drop, edit, field, one, parse, prop, raw, ref, sub, symtext, v, walk


HEAD=['Kurtar','Tür','Referans','Kütüphane kimliği','Kaynak kaydı','3D model','Değer / parça bilgisi','Yeni bağlantı']


def csvout(path,items):
    with open(path,'w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f,delimiter=';'); w.writerow(HEAD+['Dosya','Modeller'])
        for x in items:
            w.writerow([("'"+s if s.lstrip().startswith(('=','+','-','@')) else s) for s in x.row()+[x.file.name,' | '.join(str(p or old) for old,p in x.models)]])


def signature(n):
    if not isinstance(n,N): return str(n)
    return tuple(signature(x) for x in n if not (isinstance(x,N) and x and x[0] in ('uuid','tstamp')))


def allocate(used,base,key):
    name=clean(base); sig=digest(repr(key)); candidate=name
    if re.fullmatch(r'(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?',candidate): candidate='K_'+name
    if candidate.lower() in used and used[candidate.lower()][0]!=sig: candidate=name+'_'+sig[:12]
    old=used.setdefault(candidate.lower(),(sig,candidate))
    need(old[0]==sig,'İsim çakışması '+candidate)
    return old[1]


def netcheck(cli,p,out):
    run([cli,'sch','export','netlist','--format','kicadxml','-o',out,p])
    t=ET.parse(out)
    return (sorted((n.get('ref'),n.findtext('value','')) for n in t.findall('./components/comp')),
        sorted((n.get('name',''),sorted((a.get('ref',''),a.get('pin','')) for a in n.findall('node'))) for n in t.findall('./nets/net')))


def checks(cli,root,P,report,stage,log,notes):
    counts={}; net=None
    for mode,cmd,p in [('sch','erc',P.sch),('pcb','drc',P.pcb)]:
        if p not in P.docs: continue
        log(stage+' • KiCad '+cmd.upper())
        dest=report/(stage+'_'+cmd+'.json')
        source=root/p.relative_to(P.root)
        run([cli,mode,cmd,'--format','json','-o',dest,source])
        d=json.loads(read(dest)); rows=d.get('violations',[])+d.get('unconnected_items',[])
        for sheet in d.get('sheets',[]): rows+=sheet.get('violations',[])
        counts[cmd]=collections.Counter((x.get('severity'),x.get('type')) for x in rows if not x.get('excluded'))
        errors=sum(b for (a,_),b in counts[cmd].items() if a=='error')
        notes.append(stage+' '+cmd.upper()+' • '+str(errors)+' hata, toplam '+str(sum(counts[cmd].values()))+' bulgu (hariç tutulanlar sayılmadı).')
        if mode=='sch': net=netcheck(cli,source,report/(stage+'_net.xml'))
    return counts,net


def export_fps(P,root,work,lib,tag,patch,models,notes,log):
    fps=[x for x in P.items if x.kind=='Footprint' and x.on]
    if not fps: return
    log('KiCad ile footprintler çıkarılıyor…')
    tmp=work/'raw.pretty'; tmp.mkdir(); job=work/'job.json'
    pairs=[(v(x.node,'uuid') or v(x.node,'tstamp'),'KPR'+str(i)) for i,x in enumerate(fps)]
    need(all(u for u,_ in pairs) and len(set(u for u,_ in pairs))==len(pairs),'Eksik veya yinelenen PCB UUID')
    put(job,json.dumps(dict(board=str(root/P.pcb.name),dest=str(tmp),items=pairs)))
    run([P.bin/'python.exe','-I',LAUNCHER_PATH,'--native',job])
    need(job.with_suffix('.ok').exists(),'KiCad footprint aktarımı tamamlanmadı.')
    dest=lib/'Footprints.pretty'; dest.mkdir(); used={}
    for x,(_,temp) in zip(fps,pairs):
        s=read(tmp/(temp+'.kicad_mod')); n=parse(s)
        need(v(n,'layer')=='F.Cu','Arka yüz dönüştürülemedi '+x.refs)
        c=[drop(a) for a in ch(n) if a[0] in ('sheetfile','sheetname','path','locked','component_classes') or (a[0]=='property' and a[1] not in ('Reference','Value','Description','Datasheet'))]
        for a in ch(n,'pad'):
            c.extend(drop(b) for b in ch(a) if b[0] in ('net','pinfunction','pintype'))
        oldmodels=ch(x.node,'model'); newmodels=ch(n,'model')
        if models:
            need(len(oldmodels)==len(newmodels),'Model sayısı değişti '+x.refs)
            for a,b,(old,p) in zip(oldmodels,newmodels,x.models):
                if p is None:
                    notes.append(x.refs+' • Model yolu korundu, harici kullanımını doğrulayın • '+old); continue
                if p.suffix.lower() not in ('.step','.stp','.wrl','.glb','.iges','.igs','.stpz','.brep','.ply','.xao','.obj','.stl','.vrml','.idf','.emn'):
                    notes.append(x.refs+' • Model biçimi kopyalanmadı • '+str(p)); continue
                data=p.read_bytes(); filename=clean(p.stem)+'_'+digest(data)[:12]+p.suffix
                folder=lib/'Models'; folder.mkdir(exist_ok=True)
                if not (folder/filename).exists(): (folder/filename).write_bytes(data)
                path='${KIPRJMOD}/'+lib.name+'/Models/'+filename
                patch[P.pcb].append(sub(a[1],path)); c.append(sub(b[1],path))
        def text(name):
            return raw(s,n,c+[sub(n[1],name),sub(prop(n,'Value')[2],name)])
        # Reference and value text placement is specific to a board instance.
        # Keep the first library label layout. Never rewrite any board drawing.
        norm=parse(text('PART'))
        for a in ch(norm,'property'):
            if a[1] in ('Reference','Value','Description','Datasheet'):
                a[:]=a[:3]
        name=allocate(used,x.id.split(':')[-1],signature(norm))
        file=dest/(name+'.kicad_mod')
        if not file.exists(): put(file,text(name))
        x.target=tag+':'+name; patch[P.pcb].append(sub(x.node[1],x.target))
    append_table(root/'fp-lib-table','fp',tag,'${KIPRJMOD}/'+lib.name+'/Footprints.pretty')
    notes.append(str(len(fps))+' PCB yerleşiminden '+str(len(used))+' footprint kaydedildi.')


def link_fields(P,patch,notes):
    byuid=collections.defaultdict(list); byref=collections.defaultdict(list)
    for x in P.items:
        if x.kind!='Footprint': continue
        uid=v(x.node,'path').split('/')[-1].lower()
        if uid: byuid[uid].append(x)
        byref[x.refs].append(x)
    mapping={}; touched=set()
    for p,n in P.instances:
        refs={a[1] for a in walk(one(n,'instances')) if a[0]=='reference'}
        if not refs: refs={ref(n)}
        candidates=byuid.get(v(n,'uuid').lower(),[])
        # A package has one board path, even when represented by several
        # schematic units. Include every instance of a repeated sheet.
        if refs and all('?' not in r and len(byref.get(r,[]))==1 for r in refs):
            rows=[byref[r][0] for r in sorted(refs)]
            if all(field(n,'Footprint').split(':')[-1]==a.id.split(':')[-1] for a in rows):
                if not candidates or all(a.refs in refs for a in candidates): candidates=rows
        if not any(x.target for x in candidates): continue
        names={x.target or x.id for x in candidates}
        if len(names)!=1:
            notes.append('Manuel kontrol • Ortak şema sembolünde farklı footprintler • '+', '.join(sorted(refs))); continue
        x=candidates[0]; target=next(iter(names)); old=field(n,'Footprint')
        if old and any(old.split(':')[-1]!=a.id.split(':')[-1] for a in candidates):
            notes.append('Şema ve PCB eski atamaları farklı, şema korundu • '+ref(n)+' • '+old); continue
        f=prop(n,'Footprint')
        if not f:
            notes.append('Şemada Footprint alanı yok • '+ref(n)); continue
        patch[p].append(sub(f[2],target)); mapping[(p,n.start)]=target
        touched.update(id(a) for a in candidates)
    # Keep all units on their original links if any unit cannot migrate.
    groups=collections.defaultdict(list)
    for p,n in P.instances:
        refs={a[1] for a in walk(one(n,'instances')) if a[0]=='reference'} or {ref(n)}
        for r in refs:
            if '?' not in r: groups[r].append((p,n))
    changed=True
    while changed:
        changed=False
        for r,units in groups.items():
            if len({mapping.get((p,n.start),field(n,'Footprint')) for p,n in units})<2: continue
            for p,n in units:
                target=mapping.pop((p,n.start),None)
                if target:
                    patch[p].remove(sub(prop(n,'Footprint')[2],target))
                    notes.append('Birimler farklı footprintlere bağlanacaktı. Eski şema ataması korundu • '+r)
                    changed=True
    if P.instances:
        missing=[x.refs for x in P.items if x.kind=='Footprint' and x.target and id(x) not in touched]
        if missing: notes.append('Şemada eşleşmeyen PCB yerleşimleri (mekanik parçalar dahil) • '+', '.join(missing))
    for p,n in P.instances:
        old=field(n,'Footprint')
        if old and (p,n.start) not in mapping and status(P.libs['fp'],old,'fp',P.cache)!='Bulundu':
            notes.append('Şema footprint bağlantısını kontrol edin • '+p.name+' • '+ref(n)+' • '+old)
    return mapping


def export_syms(P,root,lib,tag,patch,mapping,notes,cli,work):
    used={}; entries={}; versions=set()
    for x in P.items:
        if x.kind!='Sembol' or not x.on: continue
        s,t=P.docs[x.file]; n=x.node; versions.add(int(v(t,'version')))
        extra=[]; f=prop(n,'Footprint'); targets={mapping.get((x.file,u.start),field(u,'Footprint')) for u in x.uses}
        if f and len(targets)==1 and next(iter(targets)).startswith(tag+':'): extra.append(sub(f[2],next(iter(targets))))
        elif f and f[2] and len(targets)>1: notes.append(x.id+' • Birden fazla footprint ataması var. Sembol varsayılanını kontrol edin.')
        key=signature(parse(symtext(s,n,'PART',more=extra)))
        name=allocate(used,x.id.split(':')[-1],key)
        x.target=tag+':'+name
        entries[name]=symtext(s,n,name,more=extra)
        patch[x.file].append((n.start,n.end,symtext(s,n,name,x.target,extra)))
        for u in x.uses:
            patch[x.file].append(sub(one(u,'lib_id')[1],x.target))
            if one(u,'lib_name'): patch[x.file].append(drop(one(u,'lib_name')))
    if not entries: return
    ver=max(versions)
    fmt=20251024 if ver>=20250901 else 20241209 if ver>=20241201 else 20231120 if ver>=20231001 else 20220914 if ver>=20220901 else 20211014
    src=work/'symbols.kicad_sym'; dst=lib/'Symbols.kicad_sym'
    put(src,'(kicad_symbol_lib (version '+str(fmt)+') (generator kpr)\n'+'\n'.join(entries.values())+'\n)\n')
    run([cli,'sym','upgrade','--force','-o',dst,src])
    need({a[1] for a in ch(parse(read(dst)),'symbol')}==set(entries),'Sembol kütüphanesi doğrulanamadı.')
    append_table(root/'sym-lib-table','sym',tag,'${KIPRJMOD}/'+lib.name+'/Symbols.kicad_sym')
    notes.append(str(len(entries))+' sembol kaydedildi.')


def report_html(path,P,notes):
    esc=html.escape
    def row(r,tag='td'): return '<tr>'+''.join('<'+tag+'>'+esc(str(z))+'</'+tag+'>' for z in r)+'</tr>'
    put(path,'<!doctype html><meta charset="utf-8"><title>KiCad • Onarım</title><style>body{font:15px Segoe UI,sans-serif;margin:4%;color:#183448}table{border-collapse:collapse;width:100%}td,th{padding:9px;text-align:left;border-bottom:1px solid #ccd8df;overflow-wrap:anywhere}th{background:#154558;color:white}tr:nth-child(even){background:#eff6f6}li{margin:6px}</style><h1>'+esc(P.file.stem)+' • Onarım raporu</h1><p>Kaynak kayıt durumu tarama anına aittir. Yeni bağlantısı boş olan satırın kütüphane kimliği korunmuştur.</p><ul>'+''.join('<li>'+esc(z)+'</li>' for z in notes)+'</ul><table>'+row(HEAD,'th')+''.join(row(x.row()) for x in P.items)+'</table>')


def repair(P,parent,models=True,verify=True,log=lambda s:None):
    parent=Path(parent).resolve(); need(not local(parent,P.root),'Çıktı için proje klasörünün dışını seçin.')
    need(any(x.on for x in P.items),'En az bir satırı kurtarma listesine ekleyin.')
    cli=P.bin/'kicad-cli.exe'; need(cli.exists(),'KiCad 10 bin klasörünü seçin.')
    notes=P.notes.copy(); patch=collections.defaultdict(list)
    for x in P.items: x.target=''
    stamp=datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    dest=parent/(P.file.stem+'_Repaired_'+stamp); need(not dest.exists(),'Çıktı zaten var. Tekrar deneyin.')
    with tempfile.TemporaryDirectory(prefix='KPR_',dir=parent) as wd:
        work=Path(wd); root=work/'project'; log('Proje ayrı klasöre kopyalanıyor…')
        copy_project(P.root,root,notes)
        for p,h in P.hashes.items():
            need(digest((root/p.relative_to(P.root)).read_bytes())==h,'Tarama sonrası dosya değişti. Tekrar tarayın • '+str(p))
        tag='Recovered'; i=1
        while (root/tag).exists() or any(tag in l for l in P.libs.values()):
            i+=1; tag='Recovered_'+str(i)
        lib=root/tag; lib.mkdir(); report=lib/'Report'; report.mkdir()
        if verify: before,net=checks(cli,root,P,report,'Once',log,notes)
        export_fps(P,root,work,lib,tag,patch,models,notes,log)
        mapping=link_fields(P,patch,notes); log('Semboller ve proje bağlantıları hazırlanıyor…')
        export_syms(P,root,lib,tag,patch,mapping,notes,cli,work)
        for p,c in patch.items():
            s=edit(P.docs[p][0],c); parse(s); put(root/p.relative_to(P.root),s)
        log('Yeni kütüphane yolları doğrulanıyor…')
        cache={}; found=0
        for kind,label in [('sym','Sembol'),('fp','Footprint')]:
            libs=tables(root,P.bin,kind,notes)
            for x in P.items:
                if x.kind!=label or not x.on: continue
                need(x.target and status(libs,x.target,kind,cache)=='Bulundu','Yeni kayıt bulunamadı • '+x.id)
                found+=1
        notes.insert(0,str(found)+' satırın yeni kütüphane kaydı doğrulandı.')
        if verify:
            after,new=checks(cli,root,P,report,'Sonra',log,notes)
            need(net==new,'Şema netleri veya bileşen değerleri değişti. Çıktı yayımlanmadı.')
            if net is not None: notes.append('Net adları, referans-pin bağlantıları ve bileşen değerleri aynı.')
            for k in after:
                for (sev,kind),num in (after[k]-before[k]).items(): notes.append('İnceleyin • '+k.upper()+' '+str(kind)+' / '+str(sev)+' sayısı '+str(num)+' arttı.')
        else: notes.append('ERC, DRC ve net karşılaştırması kapalıydı.')
        notes.append('Aynı footprintin farklı etiket yerleşimlerinde ilk örneğin etiket düzeni kütüphaneye alınır. Kart üzerindeki etiketler korunur.')
        notes.append('Kart yerleşimi ve yollar yeniden çizilmedi. Üretimden önce raporları, alt sayfaları, modelleri ve kütüphane farklarını inceleyin.')
        csvout(report/'Inventory.csv',P.items); report_html(report/'Repair.html',P,notes)
        root.rename(dest)
    return dest, dest/tag/'Report'/'Repair.html',notes
