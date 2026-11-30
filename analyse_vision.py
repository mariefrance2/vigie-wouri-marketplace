"""Lecture du prix affichÃ© sur une capture avec Tesseract (Membre 4, Mission 5).

Trois prÃ©traitements sont comparÃ©s :
  recadrage       : on repÃ¨re le bandeau jaune PROMO, on le dÃ©coupe et on l'agrandit x3
  agrandissement  : image entiÃ¨re en niveaux de gris, agrandie x2
  binarisation    : image entiÃ¨re en noir et blanc (seuil d'Otsu)

RÃ¨gle de lecture du prix affichÃ© :
  1. s'il y a un bandeau PROMO, le prix affichÃ© est celui du bandeau ;
  2. sinon c'est le prix Ã©crit sur la fiche (Â« Prix : 2 000 FCFA Â»).

Essai sur des images :  python analyse_vision.py donnees/tests_ocr
(si donnees/tests_ocr/attendu.csv existe, avec les colonnes fichier;prix_affiche_reel,
 le script calcule aussi le taux de prix correctement lus par prétraitement)

Traitement complet (appelé par main.py via executer_tout()) :  python analyse_vision.py --tout
  1. évalue les 3 prétraitements sur donnees/reference.csv (taux + matrice de confusion),
  2. garde le meilleur et l'applique à toutes les captures de la base,
  3. écrit la table verifications et la section Membre 4 de resultats.md.
"""
import csv, re, shutil, sqlite3, sys
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import pytesseract

if not shutil.which("tesseract"):          # Windows : chemin d'installation par dÃ©faut
    pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

CONFIG = "--psm 6"                          # bloc de texte uniforme


# ---------- 1. PrÃ©traitements -------------------------------------------------

def trouver_bandeau(image):
    """Renvoie l'image recadrÃ©e sur le bandeau jaune PROMO, ou None s'il n'y en a pas."""
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    masque = cv2.inRange(hsv, (18, 120, 150), (35, 255, 255))             # jaune vif
    masque = cv2.morphologyEx(masque, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    contours, _ = cv2.findContours(masque, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    plus_grand = max(contours, key=cv2.contourArea)
    if cv2.contourArea(plus_grand) < 3000:                                 # trop petit : pas un bandeau
        return None
    x, y, l, h = cv2.boundingRect(plus_grand)
    return image[y:y + h, x:x + l]


def gris_agrandi(image, facteur):
    gris = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return cv2.resize(gris, None, fx=facteur, fy=facteur, interpolation=cv2.INTER_CUBIC)


def pretraiter_recadrage(image):
    bandeau = trouver_bandeau(image)
    return gris_agrandi(bandeau, 3) if bandeau is not None else gris_agrandi(image, 2)


def pretraiter_agrandissement(image):
    return gris_agrandi(image, 2)


def pretraiter_binarisation(image):
    gris = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    _, noir_blanc = cv2.threshold(gris, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return noir_blanc


PRETRAITEMENTS = {
    "recadrage": pretraiter_recadrage,
    "agrandissement": pretraiter_agrandissement,
    "binarisation": pretraiter_binarisation,
}


# ---------- 2. Extraction du prix dans le texte lu ---------------------------

def en_entier(texte_nombre):
    """'10 500' -> 10500 ; '7,500' -> 7500 ; renvoie None si aucun chiffre."""
    chiffres = re.sub(r"\D", "", texte_nombre)
    return int(chiffres) if chiffres else None


def extraire_prix(texte):
    # 1) prix du bandeau : le nombre qui suit le mot PROMO, jusqu'Ã  FCFA
    m = re.search(r"PROMO\D{0,4}?([\d][\d\s.,]*)\s*F?CFA", texte, re.I | re.S)
    if m:
        return en_entier(m.group(1))
    # 2) sinon le prix de la fiche : Â« Prix : 2 000 FCFA Â» (ou Â« Price Â» si la page est traduite)
    m = re.search(r"(?:Prix|Price)\s*:?\s*([\d][\d\s.,]*)\s*F?CFA", texte, re.I)
    return en_entier(m.group(1)) if m else None


def lire_prix(chemin, methode):
    image = cv2.imread(str(chemin))
    if image is None:
        raise FileNotFoundError(chemin)
    texte = pytesseract.image_to_string(PRETRAITEMENTS[methode](image), config=CONFIG)
    return extraire_prix(texte)


# ---------- 3. Essai sur un dossier d'images ----------------------------------

def attendus(dossier):
    fichier = dossier / "attendu.csv"
    if not fichier.exists():
        return {}
    with open(fichier, newline="", encoding="utf-8") as f:
        return {l["fichier"]: int(l["prix_affiche_reel"]) for l in csv.DictReader(f, delimiter=";")}


def main(dossier):
    dossier = Path(dossier)
    images = sorted(p for p in dossier.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg"))
    vrais = attendus(dossier)
    bons = {m: 0 for m in PRETRAITEMENTS}
    print(f"{'image':<12}{'attendu':>9}" + "".join(f"{m:>16}" for m in PRETRAITEMENTS))
    for p in images:
        lus = {m: lire_prix(p, m) for m in PRETRAITEMENTS}
        att = vrais.get(p.name)
        for m, v in lus.items():
            bons[m] += int(att is not None and v == att)
        print(f"{p.name:<12}{str(att):>9}" + "".join(f"{str(v):>16}" for v in lus.values()))
    if vrais:
        print("\nTaux de prix correctement lus :")
        for m, n in bons.items():
            print(f"  {m:<16}{n}/{len(vrais)} = {100 * n / len(vrais):.0f} %")


# ---------- 4. Traitement complet : base de données, évaluation, verifications ----

BASE = Path("donnees/vigie.db")
REFERENCE = Path("donnees/reference.csv")
RESULTATS = Path("resultats.md")
DEBUT, FIN = "<!-- MEMBRE4:DEBUT -->", "<!-- MEMBRE4:FIN -->"


def captures_du_jour(conn):
    """Dernière capture de chaque annonce : {ID_EN_MAJUSCULES: (id, chemin, prix_saisi)}."""
    lignes = conn.execute("""SELECT a.id, c.chemin, a.prix_saisi FROM captures c
                             JOIN annonces a ON a.id = c.annonce
                             WHERE c.date = (SELECT MAX(date) FROM captures WHERE annonce = c.annonce)""").fetchall()
    return {i.upper(): (i, ch, prix) for i, ch, prix in lignes}


def lire_reference():
    with open(REFERENCE, newline="", encoding="utf-8") as f:
        return [l for l in csv.DictReader(f, delimiter=";") if l["prix_affiche_reel"].strip()]


def matrice(resultats):
    """Positif = annonce suspecte (écart de prix). Une lecture impossible est signalée comme suspecte."""
    vp = fp = fn = vn = 0
    for prix_lu, saisi, suspect_reel in resultats:
        suspect_predit = prix_lu is None or prix_lu != saisi
        if suspect_predit and suspect_reel: vp += 1
        elif suspect_predit and not suspect_reel: fp += 1
        elif not suspect_predit and suspect_reel: fn += 1
        else: vn += 1
    precision = vp / (vp + fp) if vp + fp else 0.0
    rappel = vp / (vp + fn) if vp + fn else 0.0
    return {"vp": vp, "fp": fp, "fn": fn, "vn": vn, "precision": precision, "rappel": rappel}


def evaluer_methodes(captures):
    """Pour chaque prétraitement : taux de prix correctement lus et matrice sur reference.csv."""
    ref = [l for l in lire_reference() if l["annonce_id"].upper() in captures]
    sortie = {}
    for methode in PRETRAITEMENTS:
        bons, resultats = 0, []
        for l in ref:
            _, chemin, _ = captures[l["annonce_id"].upper()]
            lu = lire_prix(chemin, methode)
            bons += int(lu == int(l["prix_affiche_reel"]))
            resultats.append((lu, int(l["prix_saisi"]), l["statut_attendu"] == "ecart_prix"))
        sortie[methode] = {"bons": bons, "total": len(ref), "taux": bons / len(ref) if ref else 0.0,
                           "matrice": matrice(resultats)}
    return sortie


def ecrire_resultats(evaluation, meilleure, nb_traitees, stats):
    lignes = [DEBUT, "## Membre 4 - OCR Tesseract : taux de lecture et détection des écarts de prix", "",
              f"Échantillon de référence : {evaluation[meilleure]['total']} annonces relevées à la main (donnees/reference.csv).", "",
              "| Prétraitement | Prix correctement lus | Taux |", "|---|---|---|"]
    for m, e in evaluation.items():
        etoile = " (retenu)" if m == meilleure else ""
        lignes.append(f"| {m}{etoile} | {e['bons']}/{e['total']} | {100 * e['taux']:.0f} % |")
    mx = evaluation[meilleure]["matrice"]
    lignes += ["", f"Matrice de confusion du prétraitement retenu ({meilleure}). Positif = annonce suspecte (écart de prix) :", "",
               "| | Prédit suspecte | Prédit conforme |", "|---|---|---|",
               f"| **Réellement suspecte** | {mx['vp']} (VP) | {mx['fn']} (FN) |",
               f"| **Réellement conforme** | {mx['fp']} (FP) | {mx['vn']} (VN) |", "",
               f"Précision = {100 * mx['precision']:.0f} %, rappel = {100 * mx['rappel']:.0f} %.",
               "Une capture dont le prix n'a pas pu être lu est comptée comme suspecte (contrôle humain).", "",
               f"Application à toutes les captures : {nb_traitees} annonces vérifiées "
               f"({stats['conforme']} conformes, {stats['ecart_prix']} avec écart de prix, {stats['erreur_lecture']} illisibles).", FIN]
    bloc = "\n".join(lignes)
    texte = RESULTATS.read_text(encoding="utf-8") if RESULTATS.exists() else ""
    if DEBUT in texte and FIN in texte:                      # on remplace seulement notre section
        avant, reste = texte.split(DEBUT, 1)
        apres = reste.split(FIN, 1)[1]
        texte = avant + bloc + apres
    else:
        texte = texte.rstrip() + ("\n\n" if texte.strip() else "") + bloc + "\n"
    RESULTATS.write_text(texte, encoding="utf-8")


def executer_tout():
    """Appelée par main.py : évaluation, choix du meilleur prétraitement, table verifications."""
    if not BASE.exists():
        return f"Base introuvable : {BASE}"
    conn = sqlite3.connect(BASE)
    conn.execute("PRAGMA foreign_keys = ON")
    captures = captures_du_jour(conn)
    if not captures:
        return "Aucune capture en base : rien à analyser"
    evaluation = evaluer_methodes(captures) if REFERENCE.exists() else {}
    if evaluation and evaluation["recadrage"]["total"]:
        meilleure = max(evaluation, key=lambda m: evaluation[m]["taux"])    # en cas d'égalité : le 1er
    else:
        meilleure = "recadrage"
    maintenant = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    stats = {"conforme": 0, "ecart_prix": 0, "erreur_lecture": 0}
    for aid, chemin, saisi in captures.values():
        try:
            lu = lire_prix(chemin, meilleure)
        except FileNotFoundError:
            lu = None
        if lu is None:
            statut, ecart, detail = "erreur_lecture", None, f"prix illisible ({meilleure})"
        else:
            ecart = lu - saisi
            statut = "conforme" if ecart == 0 else "ecart_prix"
            detail = f"lu {lu}, saisi {saisi} ({meilleure})"
        stats[statut] += 1
        conn.execute("""INSERT INTO verifications(annonce, prix_saisi, prix_lu, ecart, statut, details, date_verification)
                        VALUES(?,?,?,?,?,?,?)
                        ON CONFLICT(annonce) DO UPDATE SET prix_saisi=excluded.prix_saisi, prix_lu=excluded.prix_lu,
                        ecart=excluded.ecart, statut=excluded.statut, details=excluded.details,
                        date_verification=excluded.date_verification""",
                     (aid, saisi, lu, ecart, statut, detail, maintenant))
    conn.commit()
    conn.close()
    if evaluation:
        ecrire_resultats(evaluation, meilleure, len(captures), stats)
    return {"methode_retenue": meilleure, "annonces_verifiees": len(captures), **stats}


if __name__ == "__main__":
    if "--tout" in sys.argv:
        print(executer_tout())
    else:
        main(sys.argv[1] if len(sys.argv) > 1 else "donnees/tests_ocr")
