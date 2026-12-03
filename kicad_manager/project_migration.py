"""KiCad Manager — project migration."""

from contextlib import closing
from pathlib import Path
from types import SimpleNamespace as NS
import collections
import csv
import html
import json
import os
import shutil
import tempfile

from .catalog_data import registry_snapshot
from .catalog_import import global_model_uri
from .catalog_paths import installed, portable_env
from .common import HOME, clean, copy_project, digest, local, need, put, q, read, stamp
from .geometry import safe_model, same_models
from .global_index import global_3d, global_state
from .library_tables import append_table, expand, project_library_table
from .matching_history import history
from .portable import normalized_model, project_portable_table
from .project_files import Project
from .project_repair import checks, export_fps, export_syms, link_fields
from .sexpr import ch, drop, edit, field, one, parse, prop, sub, symtext, v
from .widgets import modeltext


def dbtables(S,root,ids):
    paths={'sym':root/'sym-lib-table','fp':root/'fp-lib-table'}
    nick='KPY_'+S.snap.cat+'_Catalog'
    if paths['sym'].exists():
        for a in ch(parse(read(paths['sym'])),'lib'):
            if v(a,'type')=='Database' and expand(v(a,'uri'),S.P.env,root).resolve()==S.dbl:nick=v(a,'name')
    entries={'sym':[(nick,'Database',S.dbl)],'fp':[]}
    for i in ids:
        p=S.snap.parts[i];a=S.asset(i)
        for key,kind,path in [('symbol','sym',a.symfile),('footprint','fp',a.fpfile.parent)]:
            alias=p[key].partition(':')[0]
            entry=(alias,'KiCad',path)
            if entry not in entries[kind]:entries[kind].append(entry)
    for kind,path in paths.items():
        def linked_table(target):
            if installed(S.db):return project_portable_table(target,kind,S.db,S.dbl,entries[kind])
            text=project_library_table(target,kind+'_lib_table',entries[kind])
            key='KICAD10_SYMBOL_DIR' if kind=='sym' else 'KICAD10_FOOTPRINT_DIR'
            base=Path(S.P.env[key])
            changes=[]
            for item in ch(parse(text),'lib'):
                uri=v(item,'uri')
                if v(item,'type')=='KiCad' and Path(uri).is_absolute() and base.is_absolute() and local(Path(uri),base):
                    changes.append(sub(one(item,'uri')[1],'$'+'{'+key+'}/'+Path(uri).resolve().relative_to(base.resolve()).as_posix()))
            return edit(text,changes)
        put(path,linked_table(path))
        # KiCad also reads tables beside a separately opened root schematic.
        folder=root/S.P.sch.parent.relative_to(S.P.root)
        if folder!=root:
            table=folder/path.name
            put(table,linked_table(table))
    return nick


def setfield(n,k,value,changes):
    a=prop(n,k)
    if a:changes.append(sub(a[2],value))
    else:
        anchor=one(n,'instances') or one(n,'pin')
        pos=anchor.start if anchor else n.end-1
        changes.append((pos,pos,'\n(property '+q(k)+' '+q(value)+' (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))\n'))


def dbpatch(S,root,rows,nick,notes):
    P=S.P;mods=collections.defaultdict(list);defs=collections.defaultdict(dict);moved=set()
    for r in rows:
        i=r.approved;data=S.snap.parts[i];target=nick+':Parts/'+i; fp=data['footprint']
        need(not S.diff(r,i),'Güncel katalog kaydı uyumsuz • '+i)
        for p,n in r.instances:
            need((p,n.start) not in moved,'Bir sembole birden çok kayıt seçildi.')
            moved.add((p,n.start));c=mods[p];c.append(sub(one(n,'lib_id')[1],target))
            if one(n,'lib_name'):c.append(drop(one(n,'lib_name')))
            setfield(n,'Footprint',fp,c);setfield(n,'KPY_IPN',i,c)
            for key,label in [('mpn','MPN'),('lcsc','LCSC'),('mouser','Mouser'),('digikey','DigiKey'),('maker','Manufacturer'),('datasheet','Datasheet'),('category','Category'),('part_code','Part Code')]:
                if data.get(key) and not field(n,label):setfield(n,label,data[key],c)
            a=S.asset(i);s=a.symtext_source
            # Mirror the fields supplied by the active KiCad database plugin.
            config=json.loads(read(S.dbl))['libraries'][0];extra=[]
            for spec in config['fields']:
                setfield(a.sym,spec['name'],str(data.get(spec['column']) or ''),extra)
            setfield(a.sym,'Footprint',fp,extra)
            setfield(a.sym,'ki_fp_filters',fp,extra)
            setfield(a.sym,'Description',data.get('description',''),extra)
            if data.get('mpn') or prop(a.sym,'ki_keywords'):
                setfield(a.sym,'ki_keywords',data.get('mpn',''),extra)
            defs[p][target]=symtext(s,a.sym,'Parts/'+i,target,extra)
        for b in r.boards:
            mods[P.pcb].append(sub(b.node[1],fp))
            if not r.apply_model and installed(S.db):
                asset=S.asset(i)
                for node,(old,source),(uri,target_model) in zip(ch(b.node,'model'),b.models,asset.footprint_models):
                    if target_model and (not source or source.resolve()==target_model.resolve() or digest(source.read_bytes())==digest(target_model.read_bytes())):
                        portable=normalized_model(uri,S.db,portable_env(S.db)[0],notes,S.snap.cat)
                        if portable.startswith('$') and 'KIPRJMOD' not in portable:mods[P.pcb].append(sub(node[1],portable))
                    elif Path(old).is_absolute():notes.append(b.refs+' • Projeye özel model yolu korunuyor. Taşımadan önce kontrol edin • '+old)
            elif not r.apply_model and fp in S.global_index.paths['fp']:
                asset=S.asset(i)
                if same_models(r,NS(node=asset.fp,models=asset.footprint_models)):
                    for model,(_,old),(uri,path) in zip(ch(b.node,'model'),b.models,asset.footprint_models):
                        if not old and path and '$'+'{KIPRJMOD}' not in uri:
                            mods[P.pcb].append(sub(model[1],global_model_uri(S,path) or path.as_posix()))
                            notes.append(b.refs+' • Eksik 3D bağlantısı global footprint üzerinden tamamlandı. Konumu kontrol edin.')
            if r.apply_model:
                path=r.model_override or next((p for _,p in S.asset(i).models if p),None)
                need(safe_model(path),'Seçilen model bulunamadı • '+i)
                folder=root/'KPM_Models';folder.mkdir(exist_ok=True)
                uri=global_model_uri(S,path)
                if not uri:
                    data3=path.read_bytes();filename=clean(path.stem)+'_'+digest(data3)[:12]+path.suffix
                    (folder/filename).write_bytes(data3)
                    uri='$'+'{KIPRJMOD}/KPM_Models/'+filename
                models=ch(b.node,'model')
                if models:mods[P.pcb].append(sub(models[0][1],uri))
                else:mods[P.pcb].append((b.node.end-1,b.node.end-1,'\n(model '+q(uri)+')\n'))
                notes.append(b.refs+' • İlk 3D model yolu güncellendi. Yerleşimi kontrol edin.')
        notes.append(', '.join(r.refs)+' → '+target+' • '+fp)
    for p,values in defs.items():
        s,t=P.docs[p];lib=one(t,'lib_symbols')
        keep={v(n,'lib_name') or v(n,'lib_id') for n in ch(t,'symbol') if (p,n.start) not in moved}
        old={v(n,'lib_name') or v(n,'lib_id') for n in ch(t,'symbol') if (p,n.start) in moved}
        for n in ch(lib,'symbol'):
            if n[1] in values:
                need(n[1] not in keep,'Aynı katalog sembolü seçilmemiş bir birimde kullanılıyor. İlgili tüm satırları seçin.')
                mods[p].append(drop(n))
            elif n[1] in old and n[1] not in keep:mods[p].append(drop(n))
        mods[p].append((lib.end-1,lib.end-1,'\n'+'\n'.join(values.values())+'\n'))
    for p,c in mods.items():
        output=edit(P.docs[p][0],c);parse(output);put(root/p.relative_to(P.root),output)


def hybrid_rest(S,root,work,nick,notes,log):
    P=Project(root/S.P.file.name,S.P.bin,log,sch=root/S.P.sch.relative_to(S.P.root));tag='ProjectLocal';i=1
    folder=P.sch.parent
    used={name for libs in P.libs.values() for name in libs}
    if folder!=root:
        for kind in ('sym','fp'):
            table=folder/(kind+'-lib-table')
            if table.is_file():used.update(v(n,'name') for n in ch(parse(read(table)),'lib'))
    while (root/tag).exists() or tag in used:i+=1;tag='ProjectLocal_'+str(i)
    lib=root/tag;lib.mkdir();patch=collections.defaultdict(list)
    linked={b.refs for r in S.rows if r.approved for b in r.boards}
    for x in P.items:
        x.on=bool(x.node) and (x.refs not in linked if x.kind=='Footprint' else not x.id.startswith(nick+':Parts/'))
    export_fps(P,root,work,lib,tag,patch,True,notes,log)
    mapping=link_fields(P,patch,notes)
    export_syms(P,root,lib,tag,patch,mapping,notes,P.bin/'kicad-cli.exe',work)
    if folder!=root:
        for kind,name in [('sym','Symbols.kicad_sym'),('fp','Footprints.pretty')]:
            asset=lib/name
            if asset.exists():
                uri='${KIPRJMOD}/'+Path(os.path.relpath(asset,folder)).as_posix()
                append_table(folder/(kind+'-lib-table'),kind,tag,uri)
        notes.append('Alt dizindeki ana şema için kütüphane tabloları kopyada güncellendi.')
    for p,c in patch.items():
        output=edit(P.docs[p][0],c);parse(output);put(p,output)


def inventory(S,path):
    with open(path,'w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,delimiter=';');w.writerow(['Referans','Değer','Kaynak sembol','Kaynak footprint','Üretici','MPN','LCSC','Kategori','Durum','Aday','Onaylanan IPN','Not','Global sembol','Sembol bağlantısı','Global footprint','Footprint bağlantısı','Global 3D','Proje 3D','Global adaylar'])
        for r in S.rows:
            row=[', '.join(r.refs),r.data['resistance'],r.sid,r.fid,r.data.get('maker',''),r.data['mpn'],r.data['lcsc'],r.category,r.state,r.choice,r.approved,' / '.join(sorted(r.issues)),global_state(S,r,'sym'),r.links['sym'],global_state(S,r,'fp'),r.links['fp'],global_3d(r),modeltext(r),' | '.join(a.ref+' • '+a.reason for hits in r.global_hits.values() for a in hits)]
            w.writerow(["'"+z if str(z).lstrip().startswith(('=','+','-','@')) else z for z in row])


def migrate(S,parent,hybrid=True,log=lambda s:None):
    S.checksource();P=S.P;parent=Path(parent).resolve();rows=[r for r in S.rows if r.approved]
    need(rows,'Önce en az bir katalog eşleşmesini onaylayın.')
    need(not local(parent,P.root) and not local(parent,S.base),'Çıktıyı kaynak proje ve katalog klasörlerinin dışında oluşturun.')
    need(S.dbl.is_file(),'Katalog bağlantı dosyası yok.')
    current=registry_snapshot(S.db)
    need(current.cat==S.snap.cat,'Aktif katalog değişti. Projeyi yeniden tarayın.')
    S.snap=current;S.cache={};S.model_comparison.hashes.clear()
    for row in rows:
        need(row.approved in S.snap.parts, 'Onaylı katalog kaydı kaldırıldı • '+row.approved)
        need(not S.diff(row,row.approved), 'Güncel katalog kaydı uyumsuz • '+row.approved)
    cli=P.bin/'kicad-cli.exe';dest=parent/(P.file.stem+'_KPM_'+stamp());notes=list(S.notes);warnings=[]
    with tempfile.TemporaryDirectory(prefix='KPM_',dir=parent) as wd:
        work=Path(wd);root=work/'project';log('Kaynak proje kopyalanıyor…');copy_project(P.root,root,notes,{S.base,HOME})
        for p,h in P.hashes.items():need(digest((root/p.relative_to(P.root)).read_bytes())==h,'Proje kopyalama sırasında değişti.')
        report=root/('KPM_Report_'+stamp());report.mkdir()
        # KiCad loads project library tables only with a matching project file.
        # Keep both original filenames and never overwrite an existing project.
        companion=root/P.sch.relative_to(P.root).with_suffix('.kicad_pro')
        if P.file.suffix.lower()=='.kicad_pro' and companion!=root/P.file.name:
            if not companion.exists():
                shutil.copyfile(root/P.file.name,companion)
                notes.append('Şema için yalnız çıktı kopyasında ek proje dosyası oluşturuldu • '+str(companion.relative_to(root))+
                             ' • Ayarlar bağımsızdır. PCB için asıl proje dosyasını kullanın.')
            else:
                warnings.append('Şemayla aynı adlı mevcut proje ayarları korundu. PCB ile ilişkisini kontrol edin • '+str(companion.relative_to(root)))
        before,net=checks(cli,root,P,report,'Once',log,notes)
        nick=dbtables(S,root,{r.approved for r in rows})
        dbpatch(S,root,rows,nick,notes)
        if hybrid:hybrid_rest(S,root,work,nick,notes,log)
        after,newnet=checks(cli,root,P,report,'Sonra',log,notes)
        need(net==newnet,'Şema netleri, pin bağlantıları veya değerleri değişti. Kopya yayımlanmadı.')
        notes.insert(0,'Net adları, referans-pin bağlantıları ve bileşen değerleri korundu.')
        for k in after:
            for (sev,kind),n in (after[k]-before[k]).items():warnings.append(k.upper()+' • '+str(kind)+' • '+str(sev)+' sayısı '+str(n)+' arttı.')
        for r in S.rows:
            if not r.approved and r.issues:notes.append('İnceleyin • '+', '.join(r.refs)+' • '+' / '.join(sorted(r.issues)))
        notes.insert(0,str(len(rows))+' grup katalog bağlantısına geçirildi. '+('Kalan kurtarılabilir öğeler için yerel kütüphane oluşturuldu.' if hybrid else 'Diğer bağlantılar korundu.'))
        notes.insert(0,'Katalog • '+str(S.db)+' • Başka bilgisayarda katalog yollarını yeniden tanımlayın.')
        notes.append('Seçilen model değişiklikleri dışında PCB model yolları korundu. 3D yerleşimlerini ve KiCad kütüphane karşılaştırmasını ayrıca inceleyin.')
        inventory(S,report/'Inventory.csv')
        esc=html.escape
        put(report/'Report.html','<!doctype html><meta charset="utf-8"><title>KiCad proje raporu</title><style>body{font:16px Segoe UI;margin:5%;color:#15394a}li{padding:5px}.warn{color:#a23e11}</style><h1>'+esc(P.file.stem)+'</h1><p><a href="Inventory.csv">Eşleştirme listesi</a> · <a href="Sonra_erc.json">ERC</a>'+(' · <a href="Sonra_drc.json">DRC</a>' if P.pcb in P.docs else '')+'</p><ul class="warn">'+''.join('<li>'+esc(z)+'</li>' for z in warnings)+'</ul><ul>'+''.join('<li>'+esc(z)+'</li>' for z in notes)+'</ul>')
        if warnings:dest=dest.with_name(dest.name+'_CHECK')
        root.rename(dest)
    with closing(history()) as h,h:h.execute('INSERT INTO runs VALUES(?,?,?,?)',(S.snap.cat,str(P.file),str(dest),stamp()))
    return dest,dest/report.name/'Report.html',warnings
