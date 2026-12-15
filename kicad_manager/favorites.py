"""User-local favorites. The same IPN in different libraries is independent."""
from contextlib import closing
import os
import sqlite3

from .common import HOME


class Favorites:
    def __init__(self, path=None):
        self.path = path or HOME / "favorites.sqlite"
        self.keys = set()
        self.reload()

    @staticmethod
    def key(database, ipn):
        return os.path.normcase(os.path.abspath(database)), ipn

    def reload(self):
        if not self.path.exists():
            self.keys.clear()
            return
        with closing(sqlite3.connect(self.path)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='favorites'").fetchone():
                self.keys = set(db.execute("SELECT library, ipn FROM favorites"))
            else:
                self.keys.clear()

    def update(self, keys, add):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS favorites (library TEXT, ipn TEXT, PRIMARY KEY(library, ipn))")
            db.executemany("INSERT OR IGNORE INTO favorites VALUES (?, ?)" if add else
                           "DELETE FROM favorites WHERE library=? AND ipn=?", keys)
        self.reload()
