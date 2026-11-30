"""Tests hors-ligne de la Mission 2 : aucune requête vers le site, uniquement des pages enregistrées
dans tests/fixtures_scrapy/ (liste, fiche, API des photos, page partenaire)."""
import json
import sqlite3
import sys
from pathlib import Path

import pytest
import scrapy
from pydantic import ValidationError
from scrapy.exceptions import DropItem
from scrapy.http import HtmlResponse, TextResponse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scraper_wouri"))

from scraper_wouri.items import AnnonceModel                       # noqa: E402
from scraper_wouri.middlewares import PolitesseMiddleware          # noqa: E402
from scraper_wouri.pipelines import SqlitePipeline, ValidationPipeline  # noqa: E402
from scraper_wouri.spiders.annonces import AnnoncesSpider, parse_srcset  # noqa: E402

FIX = Path(__file__).parent / "fixtures_scrapy"
BASE = "http://127.0.0.1:8000"


def page(nom, url):
    return HtmlResponse(url=BASE + url, body=(FIX / nom).read_bytes(), encoding="utf-8")


@pytest.fixture
def spider():
    s = AnnoncesSpider()
    s.crawler = type("C", (), {"stats": type("S", (), {"inc_value": lambda self, *a, **k: None})()})()
    return s


@pytest.fixture
def annonce_brute(spider):
    """La fiche A0001 passée dans parse_annonce, avec la réponse de l'API des photos."""
    sortie = list(spider.parse_annonce(page("annonce_a0001.html", "/annonce/la-pirogue-de-foumban-a0001")))
    requete = next(x for x in sortie if isinstance(x, scrapy.Request))
    api = TextResponse(url=requete.url, body=(FIX / "api_photos_a0001.json").read_bytes(), encoding="utf-8")
    elements = list(spider.parse_api_photos(api, **requete.cb_kwargs))
    return next(x for x in elements if x["_type"] == "annonce"), sortie, elements


# ---------------------------------------------------------------- parsing
def test_srcset_donne_url_et_largeur():
    assert parse_srcset("/a-400.jpg 400w, /a-800.jpg 800w") == [("/a-400.jpg", 400), ("/a-800.jpg", 800)]


def test_srcset_absent_garde_src_avec_largeur_zero():
    assert parse_srcset(None, "/a.jpg") == [("/a.jpg", 0)]


def test_liste_suit_les_fiches_et_la_page_suivante(spider):
    sortie = list(spider.parse_liste(page("liste_page1.html", "/annonces/")))
    urls = [r.url for r in sortie if isinstance(r, scrapy.Request)]
    assert len([u for u in urls if "/annonce/" in u]) == 12
    assert any(u.endswith("/annonces/?page=2") for u in urls)


def test_derniere_page_sans_page_suivante(spider):
    sortie = list(spider.parse_liste(page("liste_derniere.html", "/annonces/?page=13")))
    assert not any(isinstance(r, scrapy.Request) and "page=" in r.url for r in sortie)


def test_la_liste_produit_un_jeton_de_controle(spider):
    sortie = list(spider.parse_liste(page("liste_page1.html", "/annonces/")))
    jetons = [x for x in sortie if isinstance(x, dict) and x["_type"] == "controle"]
    assert len(jetons) == 1 and jetons[0]["source"] == "html" and jetons[0]["chemin"] == "/annonces/"


def test_fiche_extrait_les_champs(annonce_brute):
    a, _, _ = annonce_brute
    assert (a["id"], a["titre"], a["prix_saisi"], a["partenaire"]) == (
        "A0001", "La pirogue de Foumban", 15000, "la-case-aux-livres")
    assert a["isbn"] == "9782916843353" and a["etat"] == "usé"


def test_fiche_appelle_l_api_des_photos(annonce_brute):
    _, sortie, _ = annonce_brute
    requetes = [x for x in sortie if isinstance(x, scrapy.Request)]
    assert len(requetes) == 1 and requetes[0].url.endswith("/api/annonces/A0001/photos")


def test_toutes_les_photos_toutes_les_tailles(annonce_brute):
    a, _, _ = annonce_brute
    # photo principale (HTML) + 2 autres (API), 3 largeurs chacune
    assert len(a["photos"]) == 9
    assert {p["largeur"] for p in a["photos"]} == {400, 800, 1200}
    assert all(p["url"].startswith(BASE) for p in a["photos"])


def test_jeton_de_l_api_est_enregistre(annonce_brute):
    _, _, elements = annonce_brute
    jetons = [x for x in elements if x["_type"] == "controle"]
    assert len(jetons) == 1 and jetons[0]["source"] == "api"


def test_page_partenaire(spider):
    sortie = list(spider.parse_partenaire(page("partenaire_case.html", "/partenaire/la-case-aux-livres")))
    p = next(x for x in sortie if x["_type"] == "partenaire")
    assert (p["slug"], p["nom"], p["ville"]) == ("la-case-aux-livres", "La Case aux Livres", "Bafoussam")


def test_liste_des_partenaires(spider):
    sortie = list(spider.parse_partenaires(page("partenaires.html", "/partenaires/")))
    assert len([r for r in sortie if isinstance(r, scrapy.Request)]) >= 5


# ---------------------------------------------------------------- validation Pydantic
def test_annonce_valide_passe_le_modele(annonce_brute):
    a, _, _ = annonce_brute
    brut = {k: v for k, v in a.items() if k != "_type"}
    assert AnnonceModel.model_validate(brut).prix_saisi == 15000


def test_annonce_invalide_est_rejetee_sans_planter(spider, tmp_path):
    sortie = list(spider.parse_annonce(page("annonce_invalide.html", "/annonce/x-a0001")))
    requete = next(x for x in sortie if isinstance(x, scrapy.Request))
    api = TextResponse(url=requete.url, body=b'{"photos": []}', encoding="utf-8")
    annonce = next(x for x in spider.parse_api_photos(api, **requete.cb_kwargs) if x["_type"] == "annonce")
    stats = type("S", (), {"inc_value": lambda self, *a, **k: None})()
    pipe = ValidationPipeline(stats, str(tmp_path / "rejets.jsonl"))
    with pytest.raises(DropItem):
        pipe.process_item(annonce)
    ligne = json.loads((tmp_path / "rejets.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert ligne["type"] == "annonce" and len(ligne["erreurs"]) == 2     # prix et ISBN


@pytest.mark.parametrize("champ,valeur", [("prix_saisi", 0), ("etat", "cassé"), ("id", "X1"), ("isbn", "abc")])
def test_modele_refuse_les_valeurs_incorrectes(champ, valeur):
    base = {"id": "A0001", "titre": "T", "partenaire": "p", "prix_saisi": 100, "url": BASE + "/annonce/t"}
    with pytest.raises(ValidationError):
        AnnonceModel.model_validate({**base, champ: valeur})


# ---------------------------------------------------------------- SQLite sans doublons
def lancer_pipeline(chemin, annonce):
    stats = type("S", (), {"inc_value": lambda self, *a, **k: None})()
    valide = ValidationPipeline(stats, None)
    sql = SqlitePipeline(chemin)
    sql.open_spider()
    sql.process_item(valide.process_item(dict(annonce)))
    sql.close_spider()


def test_deux_executions_le_meme_jour_sans_doublon(annonce_brute, tmp_path):
    a, _, elements = annonce_brute
    base = str(tmp_path / "vigie.db")
    for _ in range(2):
        lancer_pipeline(base, a)
        stats = type("S", (), {"inc_value": lambda self, *a, **k: None})()
        sql = SqlitePipeline(base)
        sql.open_spider()
        for c in (x for x in elements if x["_type"] == "controle"):
            sql.process_item(ValidationPipeline(stats, None).process_item(dict(c)))
        sql.close_spider()
    con = sqlite3.connect(base)
    assert con.execute("SELECT COUNT(*) FROM annonces").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM photos").fetchone()[0] == 9
    assert con.execute("SELECT COUNT(*) FROM controles").fetchone()[0] == 1


def test_la_reecriture_conserve_les_champs_remplis_par_les_autres(annonce_brute, tmp_path):
    """Le téléchargeur (Mission 4) remplit sha256 : un nouveau crawl ne doit pas l'effacer."""
    a, _, _ = annonce_brute
    base = str(tmp_path / "vigie.db")
    lancer_pipeline(base, a)
    con = sqlite3.connect(base)
    con.execute("UPDATE photos SET sha256 = 'abc'")
    con.commit()
    lancer_pipeline(base, a)
    assert con.execute("SELECT COUNT(*) FROM photos WHERE sha256 = 'abc'").fetchone()[0] == 9


def test_annonce_absente_du_site_devient_inactive(annonce_brute, tmp_path):
    a, _, _ = annonce_brute
    base = str(tmp_path / "vigie.db")
    lancer_pipeline(base, a)
    autre = {**a, "id": "A0002", "url": BASE + "/annonce/autre", "photos": []}
    lancer_pipeline(base, autre)             # A0001 n'est plus vue dans ce crawl
    con = sqlite3.connect(base)
    assert dict(con.execute("SELECT id, active FROM annonces").fetchall()) == {"A0001": 0, "A0002": 1}


# ---------------------------------------------------------------- politesse 429
def reponse_429(retry_after=None):
    entetes = {"Retry-After": retry_after} if retry_after else {}
    return HtmlResponse(url=BASE + "/annonces/", status=429, headers=entetes, body=b"", encoding="utf-8")


def test_429_attend_retry_after_puis_reessaie(monkeypatch):
    pauses = []
    monkeypatch.setattr("scraper_wouri.middlewares.time.sleep", pauses.append)
    mw = PolitesseMiddleware()
    resultat = mw.process_response(scrapy.Request(BASE + "/annonces/"), reponse_429("2"))
    assert pauses == [2.0] and isinstance(resultat, scrapy.Request) and resultat.dont_filter


def test_429_sans_retry_after_attend_au_moins_cinq_secondes(monkeypatch):
    pauses = []
    monkeypatch.setattr("scraper_wouri.middlewares.time.sleep", pauses.append)
    PolitesseMiddleware().process_response(scrapy.Request(BASE + "/annonces/"), reponse_429())
    assert pauses == [5.0]


def test_abandon_apres_trois_essais(monkeypatch):
    monkeypatch.setattr("scraper_wouri.middlewares.time.sleep", lambda s: None)
    requete = scrapy.Request(BASE + "/annonces/", meta={"politesse_essais": 3})
    assert PolitesseMiddleware().process_response(requete, reponse_429("1")).status == 429
