import os
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv


# =====================================================
# CONSTANTES DE CONFIGURATION DE LA DETECTION
# =====================================================

SEUIL_PART_IMAGES = 0.50
SEUIL_URLS_INTERDITES = 0
SEUIL_DEBIT_PAR_MINUTE = 50
MINIMUM_SIGNES_ROBOT = 2

# Règles du robots.txt du site (à recopier depuis http://127.0.0.1:8000/robots.txt)
CHEMINS_INTERDITS = ("/recherche", "/images/originaux/")
USER_AGENTS_INTERDITS = ("gptbot", "ccbot")  # tout le site leur est interdit

# Ressources statiques exclues du calcul approximatif des pages.
# Les journaux Apache ne donnent pas directement le type MIME demandé.
EXTENSIONS_RESSOURCES_STATIQUES = (
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico", ".bmp",
    ".css", ".js", ".map", ".woff", ".woff2", ".ttf", ".eot"
)


# =====================================================
# 1. COMPILATION DE LA REGEX
# =====================================================

PATTERN = re.compile(
    r'(?P<ip>\S+) '
    r'\S+ \S+ '
    r'\[(?P<date>[^\]]+)\] '
    r'"(?P<methode>\S+) (?P<chemin>\S+) \S+" '
    r'(?P<statut>\d{3}) '
    r'(?P<octets>\S+) '
    r'"(?P<referer>(?:\\.|[^"\\])*)" '
    r'"(?P<user_agent>(?:\\.|[^"\\])*)"'
)


# =====================================================
# 2. ANALYSE D'UNE LIGNE
# =====================================================

def parse_ligne(ligne):
    """Analyse une ligne Apache et renvoie un dictionnaire ou None."""
    match = PATTERN.match(ligne.strip())

    if not match:
        return None

    donnees = match.groupdict()

    try:
        date_convertie = datetime.strptime(
            donnees["date"], "%d/%b/%Y:%H:%M:%S %z"
        )
    except ValueError:
        return None

    try:
        octets = int(donnees["octets"])
    except ValueError:
        octets = None

    return {
        "ip": donnees["ip"],
        "date": date_convertie,
        "methode": donnees["methode"],
        "chemin": donnees["chemin"],
        "statut": int(donnees["statut"]),
        "octets": octets,
        "referer": donnees["referer"],
        "user_agent": donnees["user_agent"],
    }


# =====================================================
# 3. LECTURE ET REGROUPEMENT DES LOGS
# =====================================================

def analyser_fichier(chemin_fichier):
    donnees_logs = []
    lignes_rejetees = 0

    with open(chemin_fichier, "r", encoding="utf-8") as fichier:
        for ligne in fichier:
            resultat = parse_ligne(ligne)
            if resultat is not None:
                donnees_logs.append(resultat)
            else:
                lignes_rejetees += 1

    print(
        f"Journal lu : {len(donnees_logs)} lignes acceptées, "
        f"{lignes_rejetees} lignes rejetées."
    )
    return donnees_logs


def compter_visiteurs(donnees):
    """Compte les couples (IP, User-Agent)."""
    return Counter(
        (ligne["ip"], ligne["user_agent"]) for ligne in donnees
    )


def regrouper_requetes_par_visiteur(donnees):
    """Associe à chaque couple (IP, User-Agent) sa liste de requêtes."""
    visiteurs = defaultdict(list)
    for requete in donnees:
        cle = (requete["ip"], requete["user_agent"])
        visiteurs[cle].append(requete)
    return visiteurs


# =====================================================
# 4. STATISTIQUES D'UN VISITEUR
# =====================================================

def statistiques_visiteur(requetes):
    nombre_requetes = len(requetes)

    extensions_images = (
        ".jpg", ".jpeg", ".png", ".gif",
        ".webp", ".svg", ".ico", ".bmp"
    )

    nombre_images = 0
    for requete in requetes:
        chemin = requete["chemin"].split("?", 1)[0].lower()
        if chemin.endswith(extensions_images):
            nombre_images += 1

    part_images = nombre_images / nombre_requetes if nombre_requetes else 0

    nombre_interdites = 0
    chemins_interdits_distincts = set()

    for requete in requetes:
        chemin = requete["chemin"].split("?", 1)[0]
        user_agent = requete["user_agent"].lower()

        # Selon les règles de robots.txt appliquées dans ce projet.
        if any(nom in user_agent for nom in USER_AGENTS_INTERDITS):
            est_interdit = True
        else:
            est_interdit = chemin.startswith(CHEMINS_INTERDITS)

        if est_interdit:
            nombre_interdites += 1
            chemins_interdits_distincts.add(chemin)

    compteur_minutes = Counter()
    for requete in requetes:
        minute = requete["date"].replace(second=0, microsecond=0)
        compteur_minutes[minute] += 1

    debit_max = max(compteur_minutes.values()) if compteur_minutes else 0

    return {
        "nombre_requetes": nombre_requetes,
        "part_images": part_images,
        "nombre_urls_interdites": nombre_interdites,
        "nombre_urls_interdites_distinctes": len(chemins_interdits_distincts),
        "debit_max_par_minute": debit_max,
    }


def debit_pages_max_par_minute(requetes):
    """
    Estimation du débit de pages par minute.

    On compte ici les chemins sans extension de ressource statique.
    C'est une approximation : le format du journal ne contient pas le
    Content-Type de la réponse, donc il ne permet pas d'identifier avec
    certitude toutes les pages HTML.
    """
    compteur_minutes = Counter()

    for requete in requetes:
        chemin = requete["chemin"].split("?", 1)[0].lower()

        if not chemin.endswith(EXTENSIONS_RESSOURCES_STATIQUES):
            minute = requete["date"].replace(second=0, microsecond=0)
            compteur_minutes[minute] += 1

    return max(compteur_minutes.values()) if compteur_minutes else 0


# =====================================================
# 5. DETECTION DES ROBOTS
# =====================================================

def compter_signes(stats):
    """Nombre de signes suspects cochés par un visiteur (de 0 à 3)."""
    signes = 0

    if stats["part_images"] > SEUIL_PART_IMAGES:
        signes += 1

    if stats["nombre_urls_interdites"] > SEUIL_URLS_INTERDITES:
        signes += 1

    if stats["debit_max_par_minute"] > SEUIL_DEBIT_PAR_MINUTE:
        signes += 1

    return signes


def est_robot(stats, minimum_signes=MINIMUM_SIGNES_ROBOT):
    return compter_signes(stats) >= minimum_signes


def identifier_robots(visiteurs_groupes):
    """Retourne les visiteurs qui satisfont le nombre minimal de signes."""
    robots = []

    for (ip, user_agent), requetes in visiteurs_groupes.items():
        stats = statistiques_visiteur(requetes)
        if est_robot(stats):
            robots.append({
                "ip": ip,
                "user_agent": user_agent,
                **stats,
            })

    return robots


# =====================================================
# 6. RAPPORT FINAL
# =====================================================

def afficher_rapport(donnees):
    visiteurs_groupes = regrouper_requetes_par_visiteur(donnees)
    robots = identifier_robots(visiteurs_groupes)

    print("\n========== RAPPORT DE DETECTION ==========")
    print(f"Visiteurs distincts : {len(visiteurs_groupes)}")
    print(
        "Seuils : "
        f"images > {SEUIL_PART_IMAGES:.0%}, "
        f"URLs interdites > {SEUIL_URLS_INTERDITES}, "
        f"débit > {SEUIL_DEBIT_PAR_MINUTE}/min, "
        f"signes requis = {MINIMUM_SIGNES_ROBOT}"
    )

    if not robots:
        print("\nAucun visiteur ne satisfait les critères de détection.")
    else:
        for robot in robots:
            print("\nRobot identifié")
            print(f"IP                         : {robot['ip']}")
            print(f"User-Agent                 : {robot['user_agent']}")
            print(f"Nombre de requêtes         : {robot['nombre_requetes']}")
            print(f"Part d'images              : {robot['part_images']:.2%}")
            print(
                "URLs interdites distinctes : "
                f"{robot['nombre_urls_interdites_distinctes']}"
            )
            print(
                "Nombre d'URLs interdites  : "
                f"{robot['nombre_urls_interdites']}"
            )
            print(
                "Débit maximal (requêtes/min) : "
                f"{robot['debit_max_par_minute']}"
            )

    # Visiteurs à surveiller : au moins 1 signe, mais pas signalés comme robots.
    a_surveiller = []
    for (ip, user_agent), requetes in visiteurs_groupes.items():
        stats = statistiques_visiteur(requetes)
        signes = compter_signes(stats)
        if 1 <= signes < MINIMUM_SIGNES_ROBOT:
            a_surveiller.append((ip, user_agent, signes, stats, requetes))

    if a_surveiller:
        print("\n----- Visiteurs à surveiller (non signalés) -----")
        for ip, user_agent, signes, stats, requetes in a_surveiller:
            print(f"\nIP                           : {ip}")
            print(f"User-Agent                   : {user_agent}")
            print(f"Signes cochés                : {signes}")
            print(f"Nombre de requêtes           : {stats['nombre_requetes']}")
            print(f"Part d'images                : {stats['part_images']:.2%}")
            print(
                "Débit max (requêtes/min)     : "
                f"{stats['debit_max_par_minute']}"
            )
            print(
                "Débit max estimé (pages/min) : "
                f"{debit_pages_max_par_minute(requetes)}"
            )
        print(
            "\nNote : le débit de pages est une estimation (URLs sans "
            "extension de ressource statique), pas fondée sur le Content-Type."
        )

    return robots


# =====================================================
# 7. POINT D'ENTREE
# =====================================================

def main():
    load_dotenv()

    base_dir = Path(__file__).resolve().parent
    chemin_env = os.getenv("LOG_FILE")

    if not chemin_env:
        raise ValueError("La variable LOG_FILE est absente du fichier .env")

    chemin_fichier = Path(chemin_env)
    if not chemin_fichier.is_absolute():
        chemin_fichier = base_dir / chemin_fichier

    donnees = analyser_fichier(chemin_fichier)
    afficher_rapport(donnees)


if __name__ == "__main__":
    main()