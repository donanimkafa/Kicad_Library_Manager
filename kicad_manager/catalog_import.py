"""KiCad Manager — catalog import."""

from contextlib import closing
from pathlib import Path
from uuid import uuid4
import json
import shutil
import sqlite3
import tempfile

from .reuse_plan import ReuseIndex
from .storage_layout import asset_files, asset_prefix, asset_root, copy_assets
from .catalog_assets import add_category_symbol, category_asset_stem, store_catalog_asset
from .catalog_data import (
    FIELDS,
    TECH,
    catalog_asset_reference,
    catalog_id,
    next_ipn,
    registry_snapshot,
    remember_part_sources,
)
from .catalog_paths import installed, liburi
from .common import HOME, clean, digest, local, need, put, q, read, run, stamp
from .geometry import safe_model
from .portable import refresh_portable
from .project_repair import signature
from .sexpr import ch, edit, parse, prop, sub, symtext, v


def prepare_symbols(S,rows,folder):
    inputs=[]; names={}
    for j,r in enumerate(rows):
        p=r.instances[0][0]; s=S.P.docs[p][0]; name='KPM'+str(j)
        inputs.append(symtext(s,r.sym,name));names[r.key]=name
    src=folder/'source.kicad_sym';dst=folder/'converted.kicad_sym'
    ver=max(int(v(S.P.docs[r.instances[0][0]][1],'version')) for r in rows)
    fmt=20251024 if ver>=20250901 else 20241209 if ver>=20241201 else 20231120 if ver>=20231001 else 20220914 if ver>=20220901 else 20211014
    put(src,'(kicad_symbol_lib (version '+str(fmt)+') (generator kpm)\n'+'\n'.join(inputs)+'\n)\n')
    run([S.P.bin/'kicad-cli.exe','sym','upgrade','--force','-o',dst,src])
    s=read(dst);nodes={a[1]:a for a in ch(parse(s),'symbol')}
    return {key:(s,nodes[name]) for key,name in names.items()}


def global_model_uri(S,path):
    folder=Path(S.global_index.env.get('KICAD10_3DMODEL_DIR',''))
    if folder.is_absolute() and local(path,folder):
        return '$'+'{KICAD10_3DMODEL_DIR}/'+path.resolve().relative_to(folder.resolve()).as_posix()
    return ''


def copy_footprint(S, c, row, plan, category, root, index, alerts):
    asset = plan.footprint
    footprint_id = asset.ref if asset else row.fid
    text = asset.text if asset else read(row.fpfile)
    node = parse(text)
    models = asset.models if asset else row.models
    name_base = clean(footprint_id.split(':')[-1])
    folder = root / 'footprints' / (category_asset_stem(category) + '.pretty')
    changes, recorded_models = [], []

    def model_uri(path):
        standard = global_model_uri(S, path)
        if standard and not plan.copy_globals:
            size = path.stat().st_size
            file = next((item for item in (root/'models').glob('*') if safe_model(item)
                         and item.stat().st_size == size and index.models.equal(item, path)), None)
            if not file:
                return standard, standard
        else:
            file = store_catalog_asset(root/'models', clean(path.stem)+path.suffix, path.read_bytes())
        relative = Path(asset_prefix(S.base, 'models')) / file.name
        if installed(S.db):
            uri = liburi(catalog_id(c), relative.as_posix())
            return uri, uri
        return (S.base/relative).as_posix(), relative.as_posix()

    nodes = ch(node, 'model')
    for index, model in enumerate(nodes):
        path = row.model_override if index == 0 and row.model_override else (
            models[index][1] if index < len(models) else None
        )
        if safe_model(path):
            uri, recorded = model_uri(path)
            changes.append(sub(model[1], uri))
            recorded_models.append(recorded)
        else:
            alerts.append(f"{', '.join(row.refs)} • 3D model dosyası eksik • {model[1]}")
            recorded_models.append(str(model[1]))
    if not nodes and row.model_override:
        need(safe_model(row.model_override), 'Seçilen 3D model dosyası okunamadı.')
        uri, recorded = model_uri(row.model_override)
        changes.append((node.end-1, node.end-1, '\\n(model '+q(uri)+')\\n'))
        recorded_models.append(recorded)
    folder.mkdir(parents=True, exist_ok=True)
    index = 1
    while True:
        name = name_base if index == 1 else f'{name_base}-{index:02d}'
        path = folder / (name + '.kicad_mod')
        extra = [sub(node[1], name)]
        if prop(node, 'Value'):
            extra.append(sub(prop(node, 'Value')[2], name))
        content = edit(text, changes + extra)
        if not path.exists():
            put(path, content)
            break
        if signature(parse(read(path))) == signature(parse(content)):
            break
        index += 1
    return catalog_asset_reference(c, 'footprints', folder, name), folder, next(iter(recorded_models), '')


def store_part(S, c, row, source, plan, index, alerts, root):
    data = row.data
    existing = index.parts.get(plan.ipn, {})
    category = existing.get('category') if plan.mode == 'repair' else row.category.strip()
    need(category and len(category) <= 100, 'Kategori seçin • ' + row.refs[0])
    c.execute('INSERT OR IGNORE INTO categories(name) VALUES(?)', (category,))
    category = c.execute('SELECT name FROM categories WHERE name=? COLLATE NOCASE', (category,)).fetchone()[0]
    part = {key: str(data.get(key) or '') for key, _ in FIELDS}
    part['category'] = category
    original = dict(symbol=row.sid, footprint=row.fid)
    catalog_id(c)

    if plan.mode == 'repair' and 'footprint' not in plan.repair_fields:
        part['footprint'], part['model_3d'] = existing['footprint'], existing.get('model_3d', '')
    elif plan.footprint and (plan.footprint.central or not plan.copy_globals):
        part['footprint'] = plan.footprint.ref
        part['model_3d'] = plan.footprint.models[0][0] if plan.footprint.models else ''
        for uri, path in plan.footprint.models:
            if not safe_model(path):
                alerts.append(f"{', '.join(row.refs)} • 3D model dosyası eksik • {uri}")
        if plan.footprint.central and plan.footprint.models:
            uri, path = plan.footprint.models[0]
            if path and local(path, root/'models'):
                relative = f"{asset_prefix(S.base, 'models')}/{path.name}"
                part['model_3d'] = liburi(catalog_id(c), relative) if installed(S.db) else relative
    else:
        ref, folder, model = copy_footprint(S, c, row, plan, category, root, index, alerts)
        part['footprint'], part['model_3d'] = ref, model
        index.add_file('fp', ref, folder)

    if plan.mode == 'repair' and 'symbol' not in plan.repair_fields:
        part['symbol'] = existing['symbol']
    elif plan.symbol and (plan.symbol.central or not plan.copy_globals):
        part['symbol'] = plan.symbol.ref
    else:
        text, node = (plan.symbol.text, plan.symbol.node) if plan.symbol else source
        name = clean((plan.symbol.ref if plan.symbol else row.sid).split(':')[-1].split('/')[-1])
        # The database assigns its footprint. Symbol geometry can be shared across packages.
        extra = [sub(prop(node, 'Footprint')[2], '')] if prop(node, 'Footprint') else []
        stored = add_category_symbol(root/'symbols', category, name, {name: symtext(text, node, name, more=extra)})
        need(stored, 'Sembol yazılamadı • ' + name)
        part['symbol'] = catalog_asset_reference(c, 'symbols', *stored)
        index.add_file('sym', part['symbol'], stored[0])

    if plan.mode == 'repair':
        ipn = plan.ipn
        c.execute('UPDATE resistors SET symbol=?,footprint=?,model_3d=? WHERE id=?',
                  (part['symbol'], part['footprint'], part['model_3d'], ipn))
        current = {**existing, **{k: part[k] for k in ('symbol','footprint','model_3d')}}
    else:
        ipn = next_ipn(c, category, part['resistance'], row.fid, row.sid)
        fields = [k for k, _ in FIELDS]
        technical = {k: data[k] for k in TECH if data.get(k)}
        c.execute('INSERT INTO resistors(id,'+','.join(fields)+',technical_data) VALUES('
                  +','.join('?' for _ in range(len(fields)+2))+')',
                  [ipn]+[part[k] for k in fields]+[json.dumps(technical, ensure_ascii=False)])
        if data.get('maker'):
            c.execute('INSERT INTO kpm_manufacturers VALUES(?,?)', (ipn, data['maker']))
        current = dict(part, maker=data.get('maker', ''), **technical)
    remember_part_sources(c, ipn, original, part)
    c.execute('CREATE TABLE IF NOT EXISTS kpm_global_links(id TEXT PRIMARY KEY,symbol TEXT,footprint TEXT,model TEXT)')
    c.execute('CREATE TRIGGER IF NOT EXISTS kpm_remove_links AFTER DELETE ON resistors BEGIN DELETE FROM kpm_global_links WHERE id=OLD.id; END')
    refs = [part[field] if part[field].partition(':')[0] not in index.libraries else ''
            for field in ('symbol', 'footprint')]
    if any(refs) or part['model_3d'].startswith('$'+'{KICAD10_3DMODEL_DIR}'):
        c.execute('INSERT OR REPLACE INTO kpm_global_links VALUES(?,?,?,?)', (ipn, *refs, part['model_3d']))
    else:
        c.execute('DELETE FROM kpm_global_links WHERE id=?', (ipn,))
    index.add_part(ipn, current)
    return ipn


def plan_rows(session, rows, copy_globals=False, log=lambda s: None):
    session.checksource()
    snap = registry_snapshot(session.db)
    need(snap.cat == session.snap.cat, 'Aktif katalog değişti. Projeyi yeniden tarayın.')
    log('Çizimler ve parça kimlikleri kontrol ediliyor…')
    index = ReuseIndex(session, asset_root(session.base), dict(snap.libs), dict(snap.parts))
    return [index.plan(row, copy_globals=copy_globals) for row in rows]


def import_rows(S,rows,log=lambda s:None,*,skip_unavailable=False,approved=None,copy_globals=False,result=None):
    S.checksource();need(rows,'Aktarılacak satır seçin.')
    need(registry_snapshot(S.db).cat==S.snap.cat,'Aktif katalog değişti. Projeyi yeniden tarayın.')
    alerts, added, ready = [], [], []
    approved = approved or {}
    for row in rows:
        if not row.sym or not row.fp or not row.data['resistance']:
            details = 'Sembol, footprint veya değer eksik. Footprint için Yerel onarımı kullanabilirsiniz.'
            message = f"{', '.join(row.refs)} • {details}"
            need(skip_unavailable, message)
            alerts.append(message)
        elif not row.approved and not getattr(row, 'imported_ipn', ''):
            ready.append(row)
    if not ready:
        return added, alerts, None
    rows = ready
    reused, repaired = [], []
    backup = None
    root = asset_root(S.base)
    need(not root.is_symlink() and local(root,S.base),'Katalog kaynak yolu geçersiz.')
    revision = S.db.stat().st_mtime_ns
    with tempfile.TemporaryDirectory(prefix='KPM_symbols_') as wd:
        workspace = Path(wd)
        stage = workspace / 'assets'
        published = []
        before = {}
        sources = None
        with closing(sqlite3.connect(S.db,timeout=10)) as c:
            c.execute('BEGIN IMMEDIATE')
            try:
                need(S.db.stat().st_mtime_ns == revision, 'Katalog başka bir işlemde değişti. Tekrar inceleyin.')
                snap = registry_snapshot(S.db)
                index = ReuseIndex(S, root, dict(snap.libs), dict(snap.parts))
                for j,r in enumerate(rows):
                    log('Veritabanına aktarılıyor • '+str(j+1)+' / '+str(len(rows))+' • '+r.refs[0])
                    plan = index.plan(r, copy_globals=copy_globals)
                    reviewed = approved.get(r.key)
                    review_key = (plan.mode, plan.ipn, plan.repair_fields, plan.conflicts)
                    if plan.mode == 'blocked' or (plan.requires_review and reviewed != review_key):
                        reason = plan.reason or 'Onay gerekli • ' + (' / '.join(plan.conflicts) or plan.ipn)
                        message = f"{', '.join(r.refs)} • {reason}"
                        need(skip_unavailable, message)
                        alerts.append(message)
                        continue
                    if plan.mode == 'reuse':
                        reused.append((r, plan.ipn))
                        continue
                    if sources is None:
                        log('Değişiklikler hazırlanıyor…')
                        copy_assets(root, stage)
                        before = {path.relative_to(stage): digest(path.read_bytes()) for path in asset_files(stage)}
                        index = ReuseIndex(S, stage, dict(snap.libs), dict(snap.parts))
                        plan = index.plan(r, copy_globals=copy_globals)
                        need(plan.mode in ('new', 'repair') and (plan.mode, plan.ipn, plan.repair_fields, plan.conflicts) == review_key,
                             'Kütüphane dosyaları değişti. Aktarımı yeniden inceleyin.')
                        sources = prepare_symbols(S, rows, workspace)
                        backup = HOME/'backups'/stamp()
                        backup.mkdir(parents=True)
                        with closing(sqlite3.connect(S.db)) as old_db, closing(sqlite3.connect(backup/'parts.sqlite')) as saved:
                            old_db.backup(saved)
                        put(backup/'source.txt',str(S.db))
                        c.execute('CREATE TABLE IF NOT EXISTS kpm_manufacturers(id TEXT PRIMARY KEY,manufacturer TEXT NOT NULL)')
                        c.execute('CREATE TRIGGER IF NOT EXISTS kpm_remove_maker AFTER DELETE ON resistors BEGIN DELETE FROM kpm_manufacturers WHERE id=OLD.id; END')
                    ipn = store_part(S, c, r, sources[r.key], plan, index, alerts, stage)
                    (repaired if plan.mode == 'repair' else added).append((r, ipn))
                for p in stage.rglob('*'):
                    if not p.is_file():continue
                    rel=p.relative_to(stage);old=backup/'assets'/rel;dest=root/rel
                    previous = before.get(rel)
                    if previous and digest(p.read_bytes()) == previous:
                        continue
                    need((previous and dest.is_file() and not dest.is_symlink() and digest(dest.read_bytes()) == previous)
                         or (not previous and not dest.exists() and not dest.is_symlink()),
                         'Katalog dosyası başka bir işlemde değişti • '+str(dest))
                    if previous:
                        old.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(dest, old)
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    temp=dest.with_name('.'+uuid4().hex+'.tmp')
                    try:
                        shutil.copyfile(p,temp);temp.replace(dest);published.append((dest,old,p))
                    finally:temp.unlink(missing_ok=True)
                if backup:
                    manifest = {"updated": [str(dest.relative_to(root)) for dest, old, _ in published if old.exists()],
                                "created": [str(dest.relative_to(root)) for dest, old, _ in published if not old.exists()]}
                    put(backup/'files.json', json.dumps(manifest, ensure_ascii=False, indent=2))
                c.commit()
            except Exception:
                c.rollback()
                for dest,old,new in reversed(published):
                    if dest.is_file() and dest.read_bytes()==new.read_bytes():
                        if old.exists():shutil.copyfile(old,dest)
                        else:dest.unlink()
                raise
    if result is not None:
        result.update(reused=reused, repaired=repaired)
    if not (added or repaired or reused):
        return added, alerts, backup
    for row, ipn in added + repaired + reused:
        row.imported_ipn = ipn
    if added or repaired:
        message = refresh_portable(S.db, normalize=False)
        if message:
            alerts.append(message)
    S.reload()
    for row, ipn in added + repaired + reused:
        differences = S.diff(row, ipn)
        if not differences:
            S.remember(row, ipn)
        else:
            alerts.append(ipn + ' • Proje eşleşmesi inceleme bekliyor • ' + ' / '.join(differences))
    S.reload()
    return added, alerts, backup
