"""Tests sans réseau pour telechargeur_async.py (pytest).

Ce qui est RÉEL : init_db.initialiser_base (vrai schéma), exif_outils (non simulé),
asyncio.sleep (non simulé : les délais sont réduits par constantes, pas supprimés).
Ce qui est simulé : le serveur HTTP (httpx2.MockTransport) et le collecteur, via un
faux qui imite la vraie interface (config = dictionnaire, durée en millisecondes).
"""
import asyncio
import hashlib
import io
import sqlite3
import time

import httpx2
import pytest
from PIL import Image

import telechargeur_async as t
from collecteur_http import AccesInterditRobotsError
from init_db import initialiser_base


def run(coro):
    return asyncio.run(coro)


def jpeg(gps=False):
    tampon = io.BytesIO()
    img = Image.new("RGB", (32, 32), "red")
    if gps:
        exif = Image.Exif()
        exif[0x8825] = {1: "N", 2: (4.0, 3.0, 0.0), 3: "E", 4: (9.0, 42.0, 0.0)}  # 4,05 N
        img.save(tampon, "JPEG", exif=exif)
    else:
        img.save(tampon, "JPEG")
    return tampon.getvalue()


IMG = {"Content-Type": "image/jpeg"}


class FauxCollecteur:
    """Imite CollecteurResponsable : obtenir_config_async(url) -> dict,
    enregistrer_requete(source, url, statut, octets, duree_ms)."""

    def __init__(self, crawl_delay=0.0, simultane=2, interdits=()):
        self.config = {"user_agent": "test-agent", "crawl_delay": crawl_delay,
                       "semaphore": asyncio.Semaphore(simultane)}
        self.interdits = set(interdits)
        self.journal = []
        self.reponses_get = []

    def obtenir_config_async(self, url):
        if url in self.interdits:
            raise AccesInterditRobotsError(url)
        return self.config

    def enregistrer_requete(self, source, url, statut, octets, duree_ms):
        self.journal.append((source, url, statut, octets, duree_ms))

    def get(self, url, params=None):
        class Rep:
            def __init__(self, d): self._d = d
            def json(self): return self._d
        self.reponses_get.append(dict(params))
        return Rep(self._suite.pop(0))


@pytest.fixture(autouse=True)
def delais_courts(monkeypatch):
    monkeypatch.setattr(t, "DELAI_BASE", 0.01)
    monkeypatch.setattr(t, "DELAI_MAX", 0.05)
    monkeypatch.setattr(t, "ATTENTE_DEFAUT", 0.2)


@pytest.fixture
def base(tmp_path):
    chemin = tmp_path / "vigie.db"
    initialiser_base(str(chemin))  # le VRAI schéma
    conn = sqlite3.connect(chemin)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("INSERT INTO annonces (id, titre, partenaire, prix_saisi, url, date_collecte) "
                 "VALUES ('A1', 'Livre', 'p', 1000, 'https://x/A1', '2026-11-30')")
    conn.commit()
    yield conn
    conn.close()


def ajouter_photo(conn, url, etag=None, chemin_local=None):
    cur = conn.execute("INSERT INTO photos (annonce, url, etag, chemin_local) VALUES ('A1', ?, ?, ?)",
                       (url, etag, chemin_local))
    conn.commit()
    return cur.lastrowid


# ------------------------------------------------------------------ pièce 1
def test_flux_trois_morceaux(tmp_path):
    dest = tmp_path / "a.bin"
    sha, n = run(t.ecrire_par_blocs([b"abc", b"def", b"ghi"], dest, 100))
    assert n == 9 and dest.read_bytes() == b"abcdefghi"
    assert sha == hashlib.sha256(b"abcdefghi").hexdigest()
    assert not list(tmp_path.glob("*.part"))


def test_flux_trop_gros(tmp_path):
    dest = tmp_path / "a.bin"
    with pytest.raises(t.TailleMaximaleDepasseeError):
        run(t.ecrire_par_blocs([b"x" * 6, b"x" * 6], dest, 10))
    assert not dest.exists() and not list(tmp_path.glob("*.part"))


def test_flux_interrompu(tmp_path):
    async def flux():
        yield b"debut"
        raise RuntimeError("coupure")

    dest = tmp_path / "a.bin"
    with pytest.raises(RuntimeError):
        run(t.ecrire_par_blocs(flux(), dest, 100))
    assert not dest.exists() and not list(tmp_path.glob("*.part"))


# ------------------------------------------------------------------ pièce 2
@pytest.mark.parametrize("en_tetes,attendu", [
    ({"Content-Type": "image/jpeg", "Content-Length": "100"}, True),
    ({"content-type": "image/png; charset=binary"}, True),  # sans Content-Length
    ({"Content-Type": "text/html"}, False),
    ({}, False),
    ({"Content-Type": "image/jpeg", "Content-Length": "999"}, False),
    ({"Content-Type": "image/jpeg", "Content-Length": "abc"}, False),
])
def test_reponse_acceptable(en_tetes, attendu):
    assert t.reponse_acceptable(en_tetes, 500)[0] is attendu


# ------------------------------------------------------------------ pièce 3 (vrai exif_outils)
def test_analyser_image_gps_reel(tmp_path):
    p = tmp_path / "a.jpg"
    p.write_bytes(jpeg(gps=True))
    r = t.analyser_image(p)
    assert len(r["phash"]) == 16
    assert r["exif_gps_lat"] == pytest.approx(4.05, abs=0.01)  # pas None !
    assert r["exif_gps_lon"] == pytest.approx(9.7, abs=0.01)


def test_analyser_image_sans_exif_jeton_none(tmp_path):
    p = tmp_path / "a.jpg"
    p.write_bytes(jpeg())
    r = t.analyser_image(p)
    assert r["jeton_exif"] is None  # jamais "" 


def test_analyser_faux_jpeg(tmp_path):
    p = tmp_path / "a.jpg"
    p.write_text("pas une image")
    with pytest.raises(t.ImageRefuseeError):
        t.analyser_image(p)


# ------------------------------------------------------------------ pièce 4 (vrai schéma)
def analyse(jeton="j"):
    return {"phash": "f" * 16, "exif_appareil": "Cam", "exif_date": None,
            "exif_gps_lat": 4.05, "exif_gps_lon": 9.7, "jeton_exif": jeton}


def test_enregistrer_photo_idempotent(base):
    pid = ajouter_photo(base, "https://x/a.jpg")
    for _ in range(2):  # 2e exécution le même jour : ni doublon ni erreur
        t.enregistrer_photo(base, pid, "https://x/a.jpg", "/tmp/a.jpg", "etag1", "sha", analyse(), jour="2026-11-30")
    assert base.execute("SELECT COUNT(*) FROM controles").fetchone()[0] == 1
    assert base.execute("SELECT phash, etag, exif_gps_lat FROM photos WHERE id=?", (pid,)).fetchone() \
        == ("f" * 16, "etag1", 4.05)
    # controles.chemin = URL de l'image, pas le fichier local
    assert base.execute("SELECT chemin FROM controles").fetchone()[0] == "https://x/a.jpg"


def test_jeton_vide_pas_dans_controles(base):
    pid = ajouter_photo(base, "https://x/a.jpg")
    t.enregistrer_photo(base, pid, "https://x/a.jpg", "/tmp/a.jpg", None, "sha", analyse(jeton=None))
    assert base.execute("SELECT COUNT(*) FROM controles").fetchone()[0] == 0


# ------------------------------------------------------------------ pièce 5
async def appeler(handler, tmp_path, collecteur=None, etag=None, taille_max=1_000_000):
    collecteur = collecteur or FauxCollecteur()
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as c:
        res = await t.telecharger_image(c, collecteur, "https://exemple.cm/a.jpg", etag,
                                        dossier=tmp_path, taille_max=taille_max)
    return res, collecteur


def test_200_image_et_journal_en_ms(tmp_path):
    def h(req):
        assert req.headers["user-agent"] == "test-agent"
        return httpx2.Response(200, content=jpeg(), headers={**IMG, "ETag": '"v1"'})
    r, col = run(appeler(h, tmp_path))
    assert r.statut == "telechargee" and r.etag == '"v1"' and r.analyse["phash"]
    source, url, statut, octets, duree_ms = col.journal[0]
    assert source == "exemple.cm" and statut == 200 and octets == r.octets and duree_ms < 5000


def test_304(tmp_path):
    def h(req):
        assert req.headers["if-none-match"] == '"v1"'
        return httpx2.Response(304)
    assert run(appeler(h, tmp_path, etag='"v1"'))[0].statut == "304"


def test_robots_interdit(tmp_path):
    col = FauxCollecteur(interdits={"https://exemple.cm/a.jpg"})
    r, _ = run(appeler(lambda req: pytest.fail("aucune requête attendue"), tmp_path, col))
    assert r.statut == "refusee" and "robots" in r.raison


def test_429_respecte_retry_after(tmp_path):
    instants = []

    def h(req):
        instants.append(time.monotonic())
        if len(instants) == 1:
            return httpx2.Response(429, headers={"Retry-After": "0.3"})
        return httpx2.Response(200, content=jpeg(), headers=IMG)
    r, _ = run(appeler(h, tmp_path))
    assert r.statut == "telechargee" and r.tentatives == 2
    assert instants[1] - instants[0] >= 0.29  # exactement la valeur donnée, pas relevée


def test_429_sans_retry_after_attend_le_defaut(tmp_path):
    instants = []

    def h(req):
        instants.append(time.monotonic())
        if len(instants) == 1:
            return httpx2.Response(429)
        return httpx2.Response(200, content=jpeg(), headers=IMG)
    run(appeler(h, tmp_path))
    assert instants[1] - instants[0] >= 0.19  # ATTENTE_DEFAUT (réduite à 0,2 s pour le test)


def test_retry_after_trop_long_abandon(tmp_path, monkeypatch):
    monkeypatch.setattr(t, "RETRY_AFTER_MAX", 1.0)
    appels = []

    def h(req):
        appels.append(1)
        return httpx2.Response(429, headers={"Retry-After": "600"})
    r, _ = run(appeler(h, tmp_path))
    assert r.statut == "erreur" and "Retry-After" in r.raison and len(appels) == 1


def test_503_permanent_abandon(tmp_path):
    r, _ = run(appeler(lambda req: httpx2.Response(502), tmp_path))
    assert r.statut == "erreur" and r.tentatives == t.NB_ESSAIS_MAX


def test_404_definitif(tmp_path):
    r, col = run(appeler(lambda req: httpx2.Response(404), tmp_path))
    assert r.statut == "erreur" and r.tentatives == 1 and len(col.journal) == 1


def test_timeout_est_temporaire(tmp_path):
    appels = []

    def h(req):
        appels.append(1)
        if len(appels) == 1:
            raise httpx2.ConnectTimeout("lent", request=req)
        return httpx2.Response(200, content=jpeg(), headers=IMG)
    assert run(appeler(h, tmp_path))[0].statut == "telechargee"


def test_type_non_image(tmp_path):
    r, _ = run(appeler(lambda req: httpx2.Response(200, content=b"<html>", headers={"Content-Type": "text/html"}), tmp_path))
    assert r.statut == "refusee"


def test_faux_jpeg_refuse_et_supprime(tmp_path):
    r, _ = run(appeler(lambda req: httpx2.Response(200, content=b"du texte", headers=IMG), tmp_path))
    assert r.statut == "refusee" and not list(tmp_path.glob("*.jpg"))


def test_reponse_trop_grosse(tmp_path):
    r, _ = run(appeler(lambda req: httpx2.Response(200, content=jpeg(), headers=IMG), tmp_path, taille_max=10))
    assert r.statut == "refusee"


def test_crawl_delay_une_requete_par_delai(tmp_path):
    """4 images, 2 tâches autorisées en parallèle : les départs restent espacés du crawl-delay."""
    instants = []

    def h(req):
        instants.append(time.monotonic())
        return httpx2.Response(200, content=jpeg(), headers=IMG)

    async def go():
        col = FauxCollecteur(crawl_delay=0.1, simultane=2)
        pauses = t.PausesParSource()
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(h)) as c:
            await asyncio.gather(*(
                t.telecharger_image(c, col, f"https://exemple.cm/{i}.jpg", None,
                                    dossier=tmp_path, pauses=pauses) for i in range(4)))
    run(go())
    ecarts = [b - a for a, b in zip(sorted(instants), sorted(instants)[1:])]
    assert all(e >= 0.09 for e in ecarts), ecarts


def test_crawl_delay_avec_des_reponses_lentes(tmp_path):
    """Deux places du sémaphore libérées en même temps : pas de départ groupé."""
    departs = []

    async def lent(req):
        rang = len(departs)
        departs.append(time.monotonic())
        await asyncio.sleep({0: 1.0, 1: 0.8}.get(rang, 0.1))
        return httpx2.Response(200, content=jpeg(), headers=IMG)

    async def go():
        col = FauxCollecteur(crawl_delay=0.2, simultane=2)
        pauses = t.PausesParSource()
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(lent)) as c:
            await asyncio.gather(*(
                t.telecharger_image(c, col, f"https://exemple.cm/{i}.jpg", None,
                                    dossier=tmp_path, pauses=pauses) for i in range(6)))

    run(go())
    ecarts = [b - a for a, b in zip(departs, departs[1:])]
    assert len(departs) == 6 and min(ecarts) >= 0.18, ecarts


def test_429_met_toute_la_source_en_pause():
    async def go():
        p = t.PausesParSource()
        p.suspendre("exemple.cm", 0.25)
        debut = time.monotonic()
        await p.attendre_son_tour("exemple.cm", 0)
        return time.monotonic() - debut
    assert run(go()) >= 0.24


# ------------------------------------------------------------------ pièce 6
def test_orchestration_une_erreur_ne_bloque_pas(tmp_path, base):
    ajouter_photo(base, "https://x/ok.jpg")
    ajouter_photo(base, "https://x/404.jpg")

    def h(req):
        if "404" in str(req.url):
            return httpx2.Response(404)
        return httpx2.Response(200, content=jpeg(gps=True), headers={**IMG, "ETag": '"e"'})

    async def go():
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(h)) as c:
            return await t.telecharger_toutes(base, c, FauxCollecteur(), tmp_path)
    bilan = run(go())
    assert bilan["telechargees"] == 1 and bilan["erreurs"] == 1
    lat, sha = base.execute("SELECT exif_gps_lat, sha256 FROM photos WHERE url='https://x/ok.jpg'").fetchone()
    assert sha and lat == pytest.approx(4.05, abs=0.01)


def test_if_none_match_seulement_si_fichier_present(tmp_path, base):
    fichier = tmp_path / "existe.jpg"
    fichier.write_bytes(jpeg())
    ajouter_photo(base, "https://x/avec.jpg", etag='"v1"', chemin_local=str(fichier))
    ajouter_photo(base, "https://x/purgee.jpg", etag='"v2"', chemin_local=str(tmp_path / "disparu.jpg"))
    vus = {}

    def h(req):
        vus[req.url.path] = req.headers.get("if-none-match")
        return httpx2.Response(304) if req.headers.get("if-none-match") else \
            httpx2.Response(200, content=jpeg(), headers=IMG)

    async def go():
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(h)) as c:
            return await t.telecharger_toutes(base, c, FauxCollecteur(), tmp_path)
    bilan = run(go())
    assert vus["/avec.jpg"] == '"v1"' and vus["/purgee.jpg"] is None
    assert bilan["nb_304"] == 1 and bilan["telechargees"] == 1  # la purgée est bien re-téléchargée


# ------------------------------------------------------------------ pièce 7
@pytest.mark.parametrize("texte,attendu", [
    ("CC BY-SA 4.0", True), ("CC BY 2.0", True), ("CC BY 4.0", True),
    ("CC0", True), ("CC0 1.0", True), ("Public domain", True), ("PD-old", True),
    ("CC BY-NC 2.0", False), ("CC BY-ND 4.0", False), ("CC BY-NC-SA 3.0", False),
    ("GFDL", False), ("", False), (None, False), ("Copyrighted free use", False),
])
def test_licence_autorisee(texte, attendu):
    assert t.licence_autorisee(texte) is attendu


def test_mention_de_credit():
    m = t.mention_de_credit({"auteur": "<a href='x'>Jean &amp; Paul</a>", "licence": "CC BY-SA 4.0",
                             "url_description": "https://commons.wikimedia.org/wiki/File:A.jpg"})
    assert m == "Photo : Jean & Paul | CC BY-SA 4.0 | https://commons.wikimedia.org/wiki/File:A.jpg"


def page(pageid, titre, licence, miniature):
    return {"pageid": pageid, "title": titre, "imageinfo": [{
        "thumburl": miniature, "thumbwidth": 800, "sha1": "abc",
        "descriptionurl": f"https://commons.wikimedia.org/wiki/{titre}",
        "extmetadata": {"LicenseShortName": {"value": licence},
                        "Artist": {"value": "<a>Awa</a>"}}}]}


def test_continuation_et_dedoublonnage_pageid():
    col = FauxCollecteur()
    col._suite = [
        {"query": {"pages": [page(1, "File:A.jpg", "CC0", "u1")]},
         "continue": {"gcmcontinue": "X", "continue": "gcmcontinue||"}},
        {"query": {"pages": [page(1, "File:A.jpg", "CC0", "u1"), page(2, "File:B.jpg", "CC0", "u2")]}},
    ]
    pages = run(t._lister_categorie(col, "Category:Douala"))
    assert [p["pageid"] for p in pages] == [1, 2]  # A.jpg n'est pas doublée
    assert col.reponses_get[1]["gcmcontinue"] == "X" and col.reponses_get[1]["iiurlwidth"] == "800"


def test_collecter_commons_vrai_schema(tmp_path, base):
    col = FauxCollecteur()
    col._suite = [{"query": {"pages": [
        page(1, "File:Bonne.jpg", "CC BY-SA 4.0", "https://upload.wikimedia.org/a.jpg"),
        page(2, "File:Interdite.jpg", "CC BY-NC 2.0", "https://upload.wikimedia.org/b.jpg"),
    ]}}]

    def h(req):
        return httpx2.Response(200, content=jpeg(), headers=IMG)

    async def go():
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(h)) as c:
            return await t.collecter_commons(base, c, col, tmp_path, categories=["Category:Douala"])
    bilan = run(go())
    assert bilan["telechargees"] == 1 and bilan["licences_refusees"] == 1
    ligne = base.execute("SELECT ville, titre_fichier, licence, mention_credit, sha1_distant, sha256_local, "
                         "date_collecte FROM wikimedia_images").fetchall()
    assert len(ligne) == 1
    ville, titre, licence, mention, sha1, sha256, date_c = ligne[0]
    assert (ville, titre, licence, sha1) == ("Douala", "File:Bonne.jpg", "CC BY-SA 4.0", "abc")
    assert "Awa" in mention and sha256 and date_c
    # 2e exécution : déjà présente, aucune erreur, aucun doublon
    col._suite = [{"query": {"pages": [page(1, "File:Bonne.jpg", "CC BY-SA 4.0", "https://upload.wikimedia.org/a.jpg")]}}]
    bilan2 = run(go())
    assert bilan2["deja_presentes"] == 1
    assert base.execute("SELECT COUNT(*) FROM wikimedia_images").fetchone()[0] == 1