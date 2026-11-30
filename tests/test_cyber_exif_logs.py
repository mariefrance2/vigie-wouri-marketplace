from pathlib import Path

import pytest

from cyber_exif_logs import (
    analyser_fichier,
    compter_signes,
    est_robot,
    identifier_robots,
    parse_ligne,
    regrouper_requetes_par_visiteur,
    statistiques_visiteur,
)

ECHANTILLON = Path(__file__).parent / "fixtures" / "acces_echantillon.log"

IP_ROBOT = "154.72.58.170"
IP_FORT_DEBIT = "41.202.178.96"
IP_BINGBOT = "157.55.39.12"


def requete(chemin, user_agent="Mozilla/5.0"):
    """Fabrique une requête (dictionnaire) à partir d'une ligne de journal."""
    ligne = (
        '1.2.3.4 - - [14/Nov/2026:10:00:00 +0100] '
        f'"GET {chemin} HTTP/1.1" 200 100 "-" "{user_agent}"'
    )
    resultat = parse_ligne(ligne)
    assert resultat is not None
    return resultat


# -----------------------------------------------------
# Règle de détection sur des statistiques écrites à la main
# -----------------------------------------------------

@pytest.mark.parametrize(
    ("nom", "stats", "attendu"),
    [
        (
            "robot",
            {
                "nombre_requetes": 400,
                "part_images": 0.87,
                "nombre_urls_interdites": 152,
                "nombre_urls_interdites_distinctes": 152,
                "debit_max_par_minute": 230,
            },
            True,
        ),
        (
            "humain ordinaire",
            {
                "nombre_requetes": 35,
                "part_images": 0.18,
                "nombre_urls_interdites": 0,
                "nombre_urls_interdites_distinctes": 0,
                "debit_max_par_minute": 12,
            },
            False,
        ),
        (
            "fort débit sans URL interdite (profil du 41)",
            {
                "nombre_requetes": 168,
                "part_images": 0.1964,
                "nombre_urls_interdites": 0,
                "nombre_urls_interdites_distinctes": 0,
                "debit_max_par_minute": 108,
            },
            False,
        ),
        (
            "bot poli (profil Bingbot)",
            {
                "nombre_requetes": 31,
                "part_images": 0.0,
                "nombre_urls_interdites": 0,
                "nombre_urls_interdites_distinctes": 0,
                "debit_max_par_minute": 1,
            },
            False,
        ),
    ],
)
def test_est_robot_ne_signale_que_le_robot(nom, stats, attendu):
    assert est_robot(stats) is attendu


def test_un_seul_signe_ne_suffit_pas():
    stats = {
        "part_images": 0.10,
        "nombre_urls_interdites": 0,
        "debit_max_par_minute": 500,
    }
    assert compter_signes(stats) == 1
    assert est_robot(stats) is False


def test_deux_signes_suffisent():
    stats = {
        "part_images": 0.90,
        "nombre_urls_interdites": 3,
        "debit_max_par_minute": 5,
    }
    assert compter_signes(stats) == 2
    assert est_robot(stats) is True


# -----------------------------------------------------
# Statistiques d'un visiteur
# -----------------------------------------------------

def test_recherche_avec_parametres_est_interdite():
    stats = statistiques_visiteur([requete("/recherche?q=roman")])
    assert stats["nombre_urls_interdites"] == 1


def test_images_originaux_est_interdit():
    stats = statistiques_visiteur([requete("/images/originaux/x.jpg")])
    assert stats["nombre_urls_interdites"] == 1


def test_page_normale_nest_pas_interdite():
    stats = statistiques_visiteur([
        requete("/annonce/la-saison-des-anciens-a0001"),
        requete("/images/a/p1-800.jpg"),
    ])
    assert stats["nombre_urls_interdites"] == 0


def test_gptbot_tout_est_interdit():
    stats = statistiques_visiteur([
        requete("/annonce/la-saison-des-anciens-a0001", "Mozilla/5.0 GPTBot/1.0"),
    ])
    assert stats["nombre_urls_interdites"] == 1


def test_part_images_par_extension():
    stats = statistiques_visiteur([
        requete("/annonce/a"),
        requete("/images/a/p1-800.jpg"),
    ])
    assert stats["part_images"] == 0.5


# -----------------------------------------------------
# Détection sur un journal enregistré (sans le site)
# -----------------------------------------------------

def test_journal_echantillon_un_seul_robot_aucun_humain():
    donnees = analyser_fichier(ECHANTILLON)
    groupes = regrouper_requetes_par_visiteur(donnees)

    robots = identifier_robots(groupes)

    assert [r["ip"] for r in robots] == [IP_ROBOT]


def test_journal_echantillon_visiteur_fort_debit_non_signale():
    donnees = analyser_fichier(ECHANTILLON)
    groupes = regrouper_requetes_par_visiteur(donnees)

    (cle, requetes), = [
        (c, r) for c, r in groupes.items() if c[0] == IP_FORT_DEBIT
    ]
    stats = statistiques_visiteur(requetes)

    assert stats["debit_max_par_minute"] > 50
    assert compter_signes(stats) == 1
    assert not est_robot(stats)


def test_journal_echantillon_bingbot_non_signale():
    donnees = analyser_fichier(ECHANTILLON)
    groupes = regrouper_requetes_par_visiteur(donnees)

    (cle, requetes), = [
        (c, r) for c, r in groupes.items() if c[0] == IP_BINGBOT
    ]
    assert not est_robot(statistiques_visiteur(requetes))


# -----------------------------------------------------
# Lecture d'une ligne
# -----------------------------------------------------

def test_parse_ligne_valide():
    ligne = (
        '154.72.58.170 - - [29/Nov/2026:10:15:32 +0100] '
        '"GET /catalogue/ HTTP/1.1" 200 1234 '
        '"-" "Mozilla/5.0 (compatible; ExampleBot/1.0)"'
    )

    resultat = parse_ligne(ligne)

    assert resultat is not None
    assert resultat["ip"] == "154.72.58.170"
    assert resultat["methode"] == "GET"
    assert resultat["chemin"] == "/catalogue/"
    assert resultat["statut"] == 200
    assert resultat["octets"] == 1234
    assert resultat["date"].year == 2026
    assert resultat["date"].month == 11
    assert resultat["date"].day == 29
    assert resultat["date"].hour == 10
    assert resultat["date"].minute == 15
    assert resultat["date"].second == 32
    assert resultat["date"].utcoffset().total_seconds() == 3600


def test_parse_ligne_octets_tiret():
    ligne = (
        '1.2.3.4 - - [14/Nov/2026:10:00:00 +0100] '
        '"GET /x HTTP/1.1" 304 - "-" "Mozilla/5.0"'
    )
    resultat = parse_ligne(ligne)
    assert resultat is not None
    assert resultat["octets"] is None


def test_parse_ligne_cassee():
    assert parse_ligne("ceci n_est pas une ligne Apache valide") is None