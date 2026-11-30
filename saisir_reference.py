"""Aide à remplir donnees/reference_brouillon.csv, annonce par annonce.

Lancer : python saisir_reference.py

Pour chaque annonce non remplie, le script ouvre la fiche dans ton navigateur.
Tu regardes la PHOTO, puis tu réponds dans le terminal :
  - un nombre (ex. 6500)  -> le prix lu dans le bandeau PROMO de la photo
  - Entrée (rien)         -> pas de bandeau : le prix affiché est le prix saisi
  - s                     -> sauter cette annonce (illisible, page en erreur...)
  - q                     -> quitter (ton travail est sauvegardé, tu reprends plus tard)

Quand tu as fini : python preparer_reference.py --finaliser
"""
import csv, webbrowser
from pathlib import Path

BROUILLON = Path("donnees/reference_brouillon.csv")


def charger():
    with open(BROUILLON, newline="", encoding="utf-8") as f:
        lecteur = csv.DictReader(f, delimiter=";")
        return lecteur.fieldnames, list(lecteur)


def sauver(colonnes, lignes):
    with open(BROUILLON, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, colonnes, delimiter=";")
        w.writeheader()
        w.writerows(lignes)


def main():
    colonnes, lignes = charger()
    a_faire = [l for l in lignes if not l["prix_affiche_reel"].strip()]
    print(f"{len(lignes) - len(a_faire)} déjà remplies, {len(a_faire)} à faire.\n")
    for i, l in enumerate(a_faire, 1):
        print(f"--- Annonce {l['annonce_id']}  ({i}/{len(a_faire)}) ---")
        print(f"Prix écrit dans la fiche (prix saisi) : {l['prix_saisi']}")
        if l["bandeau_promo"] == "1":
            print("(le site signale un bandeau promo sur cette annonce)")
        webbrowser.open(l["url"])
        while True:
            rep = input("Prix du bandeau (Entrée = pas de bandeau, s = sauter, q = quitter) : ").strip().lower()
            if rep in ("", "s", "q") or rep.replace(" ", "").isdigit():
                break
            print("Réponse non comprise : écris des chiffres seulement (ex. 6500).")
        if rep == "q":
            break
        if rep == "s":
            continue
        if rep == "":
            l["prix_affiche_reel"], l["bandeau_promo"] = l["prix_saisi"], "0"
        else:
            l["prix_affiche_reel"], l["bandeau_promo"] = rep.replace(" ", ""), "1"
        sauver(colonnes, lignes)          # sauvegarde après chaque réponse
        print("  enregistré.\n")
    sauver(colonnes, lignes)
    fait = sum(1 for l in lignes if l["prix_affiche_reel"].strip())
    print(f"\n{fait}/{len(lignes)} annonces remplies. Suite : python preparer_reference.py --finaliser")


if __name__ == "__main__":
    main()
