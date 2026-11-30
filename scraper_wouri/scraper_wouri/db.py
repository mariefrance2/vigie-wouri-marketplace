"""Accès à la base SQLite commune (vigie.db) pour le projet Scrapy (Mission 2).

Les tables sont créées avec IF NOT EXISTS, avec exactement le schéma du groupe :
le projet fonctionne donc même si init_db.py n'a pas encore été lancé.
"""
import os
import sqlite3
from pathlib import Path

# Racine du dépôt : db.py est dans <racine>/scraper_wouri/scraper_wouri/db.py
RACINE = Path(__file__).resolve().parents[2]

SCHEMA = """
CREATE TABLE IF NOT EXISTS requetes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    url TEXT NOT NULL,
    statut INTEGER NOT NULL,
    octets INTEGER DEFAULT 0,
    duree_ms REAL NOT NULL,
    date TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS annonces (
    id TEXT PRIMARY KEY,
    titre TEXT NOT NULL,
    isbn TEXT,
    partenaire TEXT NOT NULL,
    prix_saisi INTEGER NOT NULL,
    etat TEXT,
    description TEXT,
    url TEXT NOT NULL,
    date_collecte TEXT NOT NULL,
    active INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS partenaires (
    slug TEXT PRIMARY KEY,
    nom TEXT NOT NULL,
    ville TEXT,
    url TEXT NOT NULL,
    date_collecte TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    annonce TEXT NOT NULL,
    url TEXT NOT NULL,
    largeur INTEGER DEFAULT 0,
    chemin_local TEXT,
    etag TEXT,
    sha256 TEXT,
    phash TEXT,
    exif_appareil TEXT,
    exif_date TEXT,
    exif_gps_lat REAL,
    exif_gps_lon REAL,
    jeton_exif TEXT,
    UNIQUE(annonce, url),
    FOREIGN KEY (annonce) REFERENCES annonces(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS controles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chemin TEXT NOT NULL,
    jeton TEXT NOT NULL,
    jour TEXT NOT NULL,
    source TEXT NOT NULL,
    UNIQUE(chemin, jour, source)
);
"""


def chemin_base() -> str:
    """Chemin de la base : variable DB_PATH du .env (donnees/vigie.db), relatif à la racine du dépôt."""
    chemin = Path(os.getenv("DB_PATH", "donnees/vigie.db"))
    return str(chemin if chemin.is_absolute() else RACINE / chemin)


def connexion(chemin: str | None = None) -> sqlite3.Connection:
    """Ouvre la base (clés étrangères actives) et s'assure que les tables existent."""
    chemin = chemin or chemin_base()
    Path(chemin).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(chemin, timeout=30)
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    return con
