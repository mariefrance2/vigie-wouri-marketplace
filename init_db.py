import os
import sqlite3
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

DB_PATH = os.getenv("DB_PATH", "donnees/vigie.db")

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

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

CREATE TABLE IF NOT EXISTS captures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    annonce TEXT NOT NULL,
    chemin TEXT NOT NULL,
    chemin_miniature TEXT,
    sha256 TEXT NOT NULL,
    date TEXT NOT NULL,
    url TEXT NOT NULL,
    navigateur TEXT NOT NULL,
    UNIQUE(annonce, date),
    FOREIGN KEY (annonce) REFERENCES annonces(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS stats_partenaire (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL UNIQUE,
    donnees_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS wikimedia_images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ville TEXT NOT NULL,
    titre_fichier TEXT NOT NULL UNIQUE,
    url_miniature TEXT NOT NULL,
    url_description TEXT NOT NULL,
    chemin_local TEXT,
    sha1_distant TEXT,
    sha256_local TEXT,
    auteur TEXT,
    licence TEXT NOT NULL,
    mention_credit TEXT NOT NULL,
    date_collecte TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS verifications (
    annonce TEXT PRIMARY KEY,
    prix_saisi INTEGER NOT NULL,
    prix_lu INTEGER,
    ecart INTEGER,
    statut TEXT NOT NULL,
    details TEXT,
    date_verification TEXT NOT NULL,
    FOREIGN KEY (annonce) REFERENCES annonces(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS analyses_vlm (
    annonce TEXT PRIMARY KEY,
    modele TEXT NOT NULL,
    titre_lu TEXT,
    prix_affiche INTEGER,
    bandeau_promo INTEGER,
    presence_personne INTEGER,
    temps_ms REAL,
    valide INTEGER NOT NULL,
    reponse_brute TEXT,
    FOREIGN KEY (annonce) REFERENCES annonces(id) ON DELETE CASCADE
);
"""


def initialiser_base(chemin_db: str = DB_PATH) -> None:
    Path(chemin_db).parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(chemin_db) as conn:
        conn.executescript(SCHEMA_SQL)
    print(f"Base SQLite initialisee avec succes : {chemin_db}")


if __name__ == "__main__":
    initialiser_base()
