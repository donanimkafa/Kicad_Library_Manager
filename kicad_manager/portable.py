"""KiCad Manager — portable."""

from contextlib import closing
from pathlib import Path
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile

from .storage_layout import ASSET_FOLDERS, CENTRAL_DIR, LAYOUT_MARKER, asset_files, asset_prefix, asset_root
from .catalog_data import registry_snapshot
from .catalog_assets import store_catalog_asset
from .catalog_paths import (
    adapter,
    catalog_key,
    cfgvar,
    installed,
    liburi,
    portable_env,
    rootvar,
    varref,
)
from .common import (
    APP_DIR,
    HOME,
    LAUNCHER_PATH,
    PACKAGE_DIR,
    apply_files,
    digest,
    kid,
    local,
    need,
    put,
    q,
    read,
    stamp,
)
from .geometry import modelpaths, symbol_ranges
from .library_tables import env_for, expand, global_tables
from .sexpr import ch, edit, one, parse, sub, v


def normalized_model(uri,db,env,notes,key,*,copy_models=False,model_writes=None):
    if not uri:return ''
    if uri.startswith('kicad-embed://'):return uri
    name=Path(uri.replace('\\','/')).name
    path=expand(uri,env,db.parent);models=asset_root(db.parent)/'models'
    if local(path,models) and path.is_file():return liburi(key,path.resolve().relative_to(db.parent.resolve()).as_posix())
    localfile=models/name
    if localfile.is_file() and path.is_file() and digest(path.read_bytes())==digest(localfile.read_bytes()):
        return liburi(key,asset_prefix(db.parent,'models')+'/'+name)
    legacy = uri.replace('\\', '/')
    prefix = varref(rootvar(key)) + '/'
    legacy = legacy[len(prefix):] if legacy.startswith(prefix) else legacy
    # The old layout identifies this as our own catalog file. External paths
    # with the same name carry no such provenance.
    if not path.is_file() and legacy in ('assets/models/'+name, 'models/'+name) and localfile.is_file() and local(localfile, models):
        return liburi(key,asset_prefix(db.parent,'models')+'/'+name)
    if copy_models and path.is_file() and path.suffix.lower() in {'.step', '.stp', '.wrl', '.stpz', '.iges', '.igs', '.stl', '.glb'}:
        content = path.read_bytes()
        if model_writes is None:
            stored = store_catalog_asset(models, path.name, content)
        else:
            stored = next((item for item, staged in model_writes.items() if item.parent == models and content == staged), None)
            if stored is None:
                stored = models / path.name
                counter = 2
                while stored in model_writes or stored.exists():
                    stored = models / f'{path.stem}-{counter:02d}{path.suffix}'
                    counter += 1
                model_writes[stored] = content
        return liburi(key, asset_prefix(db.parent, 'models') + '/' + stored.name)
    standard=Path(env['KICAD10_3DMODEL_DIR'])
    if path.is_file() and local(path,standard):
        return varref('KICAD10_3DMODEL_DIR')+'/'+path.resolve().relative_to(standard.resolve()).as_posix()
    notes.append(('Harici model • ' if path.is_file() else 'Model bulunamadı • ')+uri)
    return uri


def portable_assets(db, *, copy_models=False):
    key=catalog_key(db);env,_=portable_env(db);notes=[];writes={};updates=[]
    snap=registry_snapshot(db);folder=asset_root(db.parent);first={}
    for p in (folder/'footprints').rglob('*.kicad_mod'):
        need(local(p,folder) and not p.is_symlink(),'Harici footprint bağlantısı • '+str(p))
        s=read(p);node=parse(s);changes=[]
        for j,m in enumerate(ch(node,'model')):
            uri=normalized_model(str(m[1]),db,env,notes,key,copy_models=copy_models,model_writes=writes)
            if j==0:first[p.resolve()]=uri
            if uri!=m[1]:changes.append(sub(m[1],uri))
        if changes:writes[p]=edit(s,changes).encode('utf8')
    for ident,row in snap.parts.items():
        old=row.get('model_3d') or '';new=normalized_model(old,db,env,notes,key,copy_models=copy_models,model_writes=writes)
        alias,_,name=row['footprint'].partition(':')
        typ,lib=snap.libs.get(alias,('',''))
        if typ=='footprints':
            path=(folder/typ/lib/(name+'.kicad_mod')).resolve()
            if path in first:
                if not new:new=first[path]
                elif new!=first[path]:notes.append(ident+' • Kayıt ve footprint model yolları farklı. İki seçim korundu.')
        if old!=new:updates.append((new,ident))
    return writes,updates,list(dict.fromkeys(notes))


def normalize_catalog(db,backup,*,copy_models=False):
    writes,updates,notes=portable_assets(db,copy_models=copy_models)
    if not writes and not updates:return notes
    backup.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(db)) as c,closing(sqlite3.connect(backup/'parts.sqlite')) as b:
        c.backup(b);c.execute('BEGIN IMMEDIATE')
        try:
            c.executemany('UPDATE resistors SET model_3d=? WHERE id=?',updates)
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='kpm_global_links'").fetchone():
                c.executemany('UPDATE kpm_global_links SET model=? WHERE id=?',updates)
            apply_files(writes,backup/'models',commit=c.commit)
        except Exception:c.rollback();raise
    return notes


def same_catalog(file,key):
    try:
        conn=json.loads(read(file))['source']['connection_string']
        old=Path(re.search(r'(?:^|;)\s*Database=([^;]+)',conn,re.I)[1])
        if not old.is_file():return False
        with closing(sqlite3.connect(old.resolve().as_uri()+'?mode=ro',uri=True)) as c:
            return c.execute('SELECT id FROM catalog_identity WHERE singleton=1').fetchone()==(key,)
    except (OSError,ValueError,KeyError,TypeError,sqlite3.Error):return False


def previous_names(db):
    key=catalog_key(db);env,cfg=env_for(db.parent,kid());path=cfg/'sym-lib-table';names=set()
    with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True)) as c:
        if c.execute("SELECT 1 FROM sqlite_master WHERE name='kpm_previous_names'").fetchone():
            names.update(a[0] for a in c.execute('SELECT name FROM kpm_previous_names'))
    if path.exists():
        for a in ch(parse(read(path)),'lib'):
            if v(a,'type')=='Database' and v(a,'name').startswith('KPY_') and same_catalog(expand(v(a,'uri'),env,cfg),key):
                names.add(str(v(a,'name')))
    names.discard('KPY_'+key+'_Catalog')
    return sorted(n for n in names if re.fullmatch(r'KPY_[\w.-]+',n))


def project_portable_table(path,kind,db,dbl,entries=()):
    key=catalog_key(db);env,_=portable_env(db);owned=managed_entries(db)[kind]
    dburi=varref(cfgvar(key))+'/ParcaKatalogu.kicad_dbl'
    original=read(path) if path.exists() else '('+kind+'_lib_table\n (version 7)\n)\n'
    if kind=='sym':
        nick='KPY_'+key+'_Catalog'
        for a in ch(parse(original),'lib'):
            if v(a,'type')=='Database' and expand(v(a,'uri'),env,path.parent).resolve() in (Path(dbl).resolve(),adapter(key)/'ParcaKatalogu.kicad_dbl'):
                nick=v(a,'name');break
        owned.append((nick,'Database',dburi))
        for other in ['KPY_'+key+'_Catalog']+previous_names(db):
            if other!=nick:owned.append((other,'Database',dburi))
    aliases={a for a,_,_ in owned}
    for alias,typ,file in entries:
        if alias in aliases:continue
        if typ=='Database':
            owned.append((alias,typ,dburi));aliases.add(alias);continue
        standard='KICAD10_SYMBOL_DIR' if kind=='sym' else 'KICAD10_FOOTPRINT_DIR'
        folder=Path(env[standard])
        if local(file,folder):
            uri=varref(standard)+'/'+file.resolve().relative_to(folder.resolve()).as_posix()
        elif local(file,db.parent):
            uri=liburi(key,file.resolve().relative_to(db.parent).as_posix())
        else:
            # Custom global entries must be installed independently on the other PC.
            continue
        owned.append((alias,typ,uri))
    return table_merge(path,kind,owned,aliases,original)


def portable_bind(db,dbl,project):
    need(installed(db),'Önce Kütüphaneler > KiCad bağlantıları > Bu PC’ye global bağla seçeneğini çalıştırın.')
    backup=HOME/'backups'/('project_'+stamp());notes=normalize_catalog(db,backup)
    changes=generated_tables(db)
    for kind in ('sym','fp'):
        path=project.parent/(kind+'-lib-table')
        changes[path]=project_portable_table(path,kind,db,dbl).encode('utf8')
    apply_files(changes,backup/'tables')
    return len(notes)


def table_merge(path,kind,entries,owned=(),source=None):
    s=source if source is not None else (read(path) if path.exists() else '('+kind+'_lib_table\n (version 7)\n)\n')
    root=parse(s);need(root[0]==kind+'_lib_table','Geçersiz tablo • '+str(path))
    existing={v(a,'name'):a for a in ch(root,'lib')};patch=[];lines=[]
    for name,typ,uri in entries:
        a=existing.get(name)
        if a:
            need(v(a,'type')==typ and not one(a,'disabled'),'Kütüphane devre dışı veya türü farklı • '+name)
            if v(a,'uri')!=uri:
                need(name in owned,'Aynı ad başka kaynağa bağlı • '+name)
                patch.append(sub(one(a,'uri')[1],uri))
        else:lines.append(' (lib (name '+q(name)+') (type '+q(typ)+') (uri '+q(uri)+') (options "") (descr "KiCad Library Project Manager"))')
    if lines:patch.append((root.end-1,root.end-1,'\n'+'\n'.join(lines)+'\n'))
    return edit(s,patch)


def managed_entries(db):
    snap=registry_snapshot(db);entries={'sym':[],'fp':[]}
    for alias,(kind,file) in snap.libs.items():
        need(kind in ('symbols','footprints') and file==Path(file).name and file not in ('','.','..'),'Geçersiz kütüphane yolu.')
        rel=asset_prefix(db.parent,kind)+'/'+file
        entries['sym' if kind=='symbols' else 'fp'].append((alias,'KiCad',liburi(snap.cat,rel)))
    return entries


def generated_tables(db):
    key=catalog_key(db);out={}
    for kind,items in managed_entries(db).items():
        path=adapter(key)/(kind+'-lib-table')
        out[path]=table_merge(path,kind,items,source='('+kind+'_lib_table\n (version 7)\n)\n').encode('utf8')
    return out


def direct_catalog_tables(db):
    """Publish managed aliases when the user registered the database library directly."""
    env, cfg = env_for(db.parent, kid())
    sym_table = cfg / 'sym-lib-table'
    if not sym_table.is_file():
        return {}
    dbl = (db.parent / 'ParcaKatalogu.kicad_dbl').resolve()
    registered = any(
        typ == 'Database' and path.resolve() == dbl
        for typ, path in global_tables(db.parent, kid(), 'sym', []).values()
    )
    if not registered or not dbl.is_file():
        return {}
    connection = json.loads(read(dbl))['source']['connection_string']
    target = re.search(r'(?:^|;)\s*Database=([^;]+)', connection, re.I)
    if not target or expand(target[1], env, dbl.parent).resolve() != db.resolve():
        return {}
    changes = {}
    catalog_env = {rootvar(catalog_key(db)): str(db.parent)}
    for kind, items in managed_entries(db).items():
        if not items:
            continue
        path = cfg / (kind + '-lib-table')
        known = global_tables(db.parent, kid(), kind, [])
        entries = []
        for alias, typ, uri in items:
            # Direct bindings work without this catalog's portable environment variables.
            asset = expand(uri, catalog_env, db.parent).resolve()
            if alias in known:
                existing_type, location = known[alias]
                need(existing_type == typ and location.resolve() == asset,
                     'Aynı ad başka kaynağa bağlı • ' + alias)
                continue
            entries.append((alias, typ, asset.as_posix()))
        if entries:
            if not path.exists():
                standard = kid().parent / 'share' / 'kicad' / 'template' / path.name
                if standard.is_file():
                    entries.insert(0, ('KiCad', 'Table', standard.as_posix()))
            changes[path] = table_merge(path, kind, entries).encode('utf8')
    return changes


def refresh_portable(db, *, normalize=True):
    try:
        backup=HOME/'backups'/('portable_'+stamp())
        if not installed(db):
            changes = direct_catalog_tables(db)
            if changes and apply_files(changes, backup/'tables'):
                return ' • KiCad sembol ve footprint bağlantıları güncellendi. Açık KiCad oturumunu yeniden başlatın.'
            return ''
        notes=normalize_catalog(db,backup) if normalize else []
        apply_files(generated_tables(db),backup/'tables')
        return ' • Global tablolar güncellendi.'+(' Model uyarıları için kütüphane kontrolünü açın.' if notes else '')
    except Exception as e:return ' • Global bağlantıları yeniden kurun • '+str(e)


def install_portable(db,dbl):
    db=Path(db).resolve();key=catalog_key(db);env,cfg=env_for(db.parent,kid())
    backup=HOME/'backups'/('portable_'+stamp());conn=adapter(key)
    common=cfg/'kicad_common.json'
    config=json.loads(read(common)) if common.is_file() else {}
    section=config.setdefault('environment',{})
    variables=section.get('vars') or {};section['vars']=variables
    for k,p in [(rootvar(key),db.parent),(cfgvar(key),conn),('KPY_MODELS_'+key,asset_root(db.parent)/'models')]:
        need(not os.environ.get(k) or Path(os.environ[k]).resolve()==p.resolve(),'Windows ortam değişkeni başka bir klasöre bağlı • '+k)
        variables[k]=p.as_posix()
    writes={common:json.dumps(config,ensure_ascii=False,indent=2).encode('utf8')}
    settings=json.loads(read(dbl));settings['source']['connection_string']='Driver={SQLite3 ODBC Driver};Database='+str(db)+';'
    localdbl=conn/'ParcaKatalogu.kicad_dbl'
    writes[localdbl]=json.dumps(settings,ensure_ascii=False,indent=2).encode('utf8')
    writes.update(generated_tables(db))
    for kind in ('sym','fp'):
        path=cfg/(kind+'-lib-table');alias='KPY_'+key+'_'+kind
        entries=[(alias,'Table',varref(cfgvar(key))+'/'+kind+'-lib-table')];owned=[alias]
        standard=kid().parent/'share'/'kicad'/'template'/path.name
        if not path.exists() and standard.is_file():
            entries.insert(0,('KiCad','Table',standard.as_posix()))
        if kind=='sym':
            existing={v(a,'name'):a for a in ch(parse(read(path)),'lib')} if path.exists() else {}
            for name in ['KPY_'+key+'_Catalog']+previous_names(db):
                uri=varref(cfgvar(key))+'/'+localdbl.name
                if name in existing and v(existing[name],'uri')!=uri:
                    previous=expand(v(existing[name],'uri'),env,cfg).resolve()
                    need(previous in (Path(dbl).resolve(),localdbl.resolve()) or same_catalog(previous,key),'Başka bir veritabanı bu adı kullanıyor • '+name)
                entries.append((name,'Database',uri));owned.append(name)
        writes[path]=table_merge(path,kind,entries,owned).encode('utf8')
    notes=normalize_catalog(db,backup)
    n=apply_files(writes,backup/'settings')
    notes+=portable_check(db)
    return 'Global bağlantılar hazır. KiCad’i yeniden açın.\n'+rootvar(key)+' = '+str(db.parent)+'\n'+str(n)+' ayar dosyası güncellendi.'+('\nYedek • '+str(backup) if backup.exists() else '')+'\n\n'+'\n'.join(dict.fromkeys(notes))


def portable_check(db):
    env,cfg=portable_env(db);notes=[];snap=registry_snapshot(db)
    libs={kind:global_tables(db.parent,kid(),kind,notes) for kind in ('sym','fp')}
    for ident,row in snap.parts.items():
        for kind,fieldname in [('sym','symbol'),('fp','footprint')]:
            alias,_,name=row[fieldname].partition(':');typ,p=libs[kind].get(alias,('',None))
            if typ!='KiCad' or not p or not p.exists():
                notes.append(ident+' • Global kaynak bulunamadı • '+row[fieldname]);continue
            if kind=='sym' and name not in symbol_ranges(p):notes.append(ident+' • Sembol eksik')
            if kind=='fp':
                file=p/(name+'.kicad_mod')
                if not file.exists():notes.append(ident+' • Footprint eksik');continue
                for uri,model in modelpaths(parse(read(file)),db.parent,env):
                    if not model:notes.append(ident+' • Model eksik • '+uri)
    return notes


def package_catalog(db,output):
    db=Path(db).resolve();output=Path(output).resolve();key=catalog_key(db)
    need(all(not local(output,asset_root(db.parent)/kind) for kind in ASSET_FOLDERS),'ZIP için kaynak dosya dizinleri dışında bir konum seçin.')
    with tempfile.TemporaryDirectory(prefix='KPY_export_') as temp:
        tmp=Path(temp);base=tmp/CENTRAL_DIR;base.mkdir();copy=base/'parts.sqlite'
        (base/LAYOUT_MARKER).touch()
        with closing(sqlite3.connect(db)) as src,closing(sqlite3.connect(copy)) as dst:src.backup(dst)
        for p in asset_files(asset_root(db.parent)):
            if not p.is_file() or p.suffix.lower() not in ('.kicad_sym','.kicad_mod','.step','.stp','.stpz','.wrl','.iges','.igs','.stl','.glb','.obj','.brep','.vrml','.xao','.ply'):continue
            need(local(p,asset_root(db.parent)) and not p.is_symlink(),'Harici bağlantı • '+str(p))
            target=base/p.relative_to(asset_root(db.parent));target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,target)
        names=previous_names(db)
        if names:
            with closing(sqlite3.connect(copy)) as c,c:
                c.execute('CREATE TABLE IF NOT EXISTS kpm_previous_names(name TEXT PRIMARY KEY)')
                c.executemany('INSERT OR IGNORE INTO kpm_previous_names VALUES(?)',[(n,) for n in names])
        notes=normalize_catalog(copy,tmp/'backup')
        snap=registry_snapshot(copy)
        external=sorted({row[f].partition(':')[0] for row in snap.parts.values() for f in ('symbol','footprint') if row[f] and row[f].partition(':')[0] not in snap.libs})
        guide=('KiCad 10 • Taşınabilir katalog\n\n1. ZIP içeriğini yazılabilir bir klasöre çıkarın. KiCad’i kapatın.\n'
               '2. Python 3.10+ (Tk desteği), KiCad 10 standart kütüphaneleri ve 64 bit SQLite3 ODBC Driver gerekir.\n'
               '3. Paketteki KiCad_Manager.pyw dosyasını çalıştırın. kicad_manager klasörü yanında kalmalıdır. Kütüphaneler > KiCad bağlantıları > Bu PC’ye global bağla seçeneğini kullanın.\n'
               '4. KiCad’i açın. Tercihler > Yolları Yapılandır içinde '+rootvar(key)+' değişkenini kontrol edin.\n'
               '5. Her bilgisayarda ve klasör değiştiğinde bağlantıyı tekrar kurun. Aynı katalog kimliği bu bilgisayarda tek klasöre bağlanır.\n'
               'Proje klasörü için KIPRJMOD kullanılır. Yerel ODBC bağlantısı her bilgisayarda yeniden oluşturulur.\n'
               'Bu paket bağımsız bir kopyadır. Güncellemeleri taşımak için yeni ZIP oluşturun. GitHub sekmesi katalogla birlikte yönetilen kütüphane dosyalarını da eşitler.\n'
               'Eski projelerin kendi tabloları global yolları geçersiz kılabilir. Kütüphaneler > KiCad projesine bağla ile güncelleyin.\n'
               'Yeni projelerde KPY_'+key+'_Catalog adını kullanın. Eski adlar aynı veritabanına yönlendirilir.\n'
               'Ayrıca kurulu olması gereken kütüphaneler • '+(', '.join(external) or 'Yok')+'\n\n'+'\n'.join(notes))
        put(tmp/'KURULUM.txt',guide)
        with tempfile.NamedTemporaryFile(dir=output.parent,suffix='.zip',delete=False) as f:archive=Path(f.name)
        try:
            with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
                z.write(LAUNCHER_PATH, LAUNCHER_PATH.name)
                z.write(tmp / 'KURULUM.txt', 'KURULUM.txt')
                for module_path in sorted(PACKAGE_DIR.glob('*.py')):
                    z.write(module_path, module_path.relative_to(APP_DIR).as_posix())
                for p in base.rglob('*'):
                    if p.is_file():z.write(p,p.relative_to(tmp).as_posix())
            with zipfile.ZipFile(archive) as z:need(z.testzip() is None,'ZIP doğrulanamadı.')
            archive.replace(output)
        finally:archive.unlink(missing_ok=True)
    return notes
