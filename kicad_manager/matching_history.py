"""KiCad Manager — matching history."""

import sqlite3

from .common import HOME


def history():
    HOME.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(HOME/'projects.sqlite')
    db.executescript("""
    CREATE TABLE IF NOT EXISTS decisions(cat TEXT,k TEXT,ipn TEXT,PRIMARY KEY(cat,k));
    CREATE TABLE IF NOT EXISTS usage(cat TEXT,project TEXT,refs TEXT,ipn TEXT,k TEXT,stamp TEXT,PRIMARY KEY(cat,project,k));
    CREATE TABLE IF NOT EXISTS runs(cat TEXT,project TEXT,output TEXT,stamp TEXT);
    """)
    return db
