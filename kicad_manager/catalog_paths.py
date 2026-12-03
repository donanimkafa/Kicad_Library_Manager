"""KiCad Manager — catalog paths."""

from contextlib import closing
from pathlib import Path
import re
import sqlite3

from .storage_layout import asset_root
from .catalog_data import catalog_id
from .common import HOME, kid, need
from .library_tables import env_for


def catalog_key(db):
    with closing(sqlite3.connect(db)) as c,c:key=catalog_id(c)
    need(re.fullmatch('[a-zA-Z0-9_]+',key),'Geçersiz katalog kimliği.')
    return key


def rootvar(key):return 'KPY_LIB_'+key.upper()


def cfgvar(key):return 'KPY_CFG_'+key.upper()


def varref(key):return '$'+'{'+key+'}'


def liburi(key,suffix):return varref(rootvar(key))+'/'+str(suffix).replace('\\','/').lstrip('/')


def adapter(key):return HOME/'connections'/key


def portable_env(db):
    env,cfg=env_for(db.parent,kid())
    with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True)) as c:
        result=c.execute('SELECT id FROM catalog_identity WHERE singleton=1').fetchone()
    if not result:
        return env,cfg
    key=result[0]
    env.update({rootvar(key):str(db.parent),cfgvar(key):str(adapter(key)),'KPY_MODELS_'+key:str(asset_root(db.parent)/'models')})
    return env,cfg


def installed(db):
    with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True)) as c:
        row=c.execute('SELECT id FROM catalog_identity WHERE singleton=1').fetchone()
    if not row:return False
    key=row[0];env,_=env_for(db.parent,kid())
    return (bool(env.get(rootvar(key))) and Path(env[rootvar(key)]).resolve()==db.parent.resolve()
            and (adapter(key)/'ParcaKatalogu.kicad_dbl').is_file())
