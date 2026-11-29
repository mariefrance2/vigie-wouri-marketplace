
import re
import os
from pathlib import Path
from datetime import datetime
from dotenv import load_dotenv
from collections import Counter


# =====================================================
# 1. COMPILATION DE LA REGEX (UNE SEULE FOIS)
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
    """
    Analyse une ligne de log Apache.

    Retourne un dictionnaire contenant les informations
    extraites, ou None si la ligne est invalide.
    """

    match = PATTERN.match(ligne.strip())

    if not match:
        return None

    donnees = match.groupdict()

    try:
        date_convertie = datetime.strptime(
            donnees["date"],
            "%d/%b/%Y:%H:%M:%S %z"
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
        "user_agent": donnees["user_agent"]
    }


# =====================================================
# 3. ANALYSE DU FICHIER COMPLET
# =====================================================

def analyser_fichier(chemin_fichier):

    lignes_lues = 0
    lignes_rejetees = 0

    # On conserve les dictionnaires acceptés
    donnees_logs = []

    with open(chemin_fichier, "r", encoding="utf-8") as fichier:

        for ligne in fichier:

            lignes_lues += 1

            resultat = parse_ligne(ligne)

            if resultat is not None:
                donnees_logs.append(resultat)
            else:
                lignes_rejetees += 1

    lignes_acceptees = len(donnees_logs)

    # Affichage du bilan
    print("\n===== BILAN DE L'ANALYSE DES LOGS =====")
    print(f"Nombre de lignes lues      : {lignes_lues}")
    print(f"Nombre de lignes acceptées : {lignes_acceptees}")
    print(f"Nombre de lignes rejetées  : {lignes_rejetees}")

    # La fonction retourne les données pour la suite
    return donnees_logs

#compteur de visiteur:

def compter_visiteurs(donnees):
    """
    Compte les visiteurs selon le couple (IP, User-Agent).

    Retourne un Counter contenant les couples
    (ip, user_agent) et leur nombre d'occurrences.
    """

    visiteurs = Counter()

    for ligne in donnees:
        cle = (ligne["ip"], ligne["user_agent"])
        visiteurs[cle] += 1

    return visiteurs



# =====================================================
# 4. POINT D'ENTRÉE DU PROGRAMME
# =====================================================

def main():

    load_dotenv()

    BASE_DIR = Path(__file__).resolve().parent

    chemin_env = os.getenv("LOG_FILE")

    if not chemin_env:
        raise ValueError(
            "La variable LOG_FILE est absente du fichier .env"
        )

    chemin_fichier = Path(chemin_env)

    if not chemin_fichier.is_absolute():
        chemin_fichier = BASE_DIR / chemin_fichier

    donnees = analyser_fichier(chemin_fichier)

    print(f"\nNombre de dictionnaires récupérés : {len(donnees)}")

  # Comptabilisation des visiteurs
    visiteurs = compter_visiteurs(donnees)

    print("\n===== VISITEURS DISTINCTS =====")
    print(f"Nombre de visiteurs distincts : {len(visiteurs)}")

    print("\n===== TOP 10 DES VISITEURS =====")

    for (ip, user_agent), nombre in visiteurs.most_common(10):
        print(f"{nombre}  {ip}  {user_agent}")


if __name__ == "__main__":
    main()
