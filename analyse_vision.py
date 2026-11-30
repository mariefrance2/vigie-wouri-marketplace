"""Lecture du prix affiché sur une capture avec Tesseract (Membre 4, Mission 5).

Trois prétraitements sont comparés :
  recadrage       : on repère le bandeau jaune PROMO, on le découpe et on l'agrandit x3
  agrandissement  : image entière en niveaux de gris, agrandie x2
  binarisation    : image entière en noir et blanc (seuil d'Otsu)

Règle de lecture du prix affiché :
  1. s'il y a un bandeau PROMO, le prix affiché est celui du bandeau ;
  2. sinon c'est le prix écrit sur la fiche (« Prix : 2 000 FCFA »).

Essai sur des images :  python analyse_vision.py donnees/tests_ocr
(si donnees/tests_ocr/attendu.csv existe, avec les colonnes fichier;prix_affiche_reel,
 le script calcule aussi le taux de prix correctement lus par prétraitement)
"""
import csv, re, shutil, sys
from pathlib import Path

import cv2
import numpy as np
import pytesseract

if not shutil.which("tesseract"):          # Windows : chemin d'installation par défaut
    pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

CONFIG = "--psm 6"                          # bloc de texte uniforme


# ---------- 1. Prétraitements -------------------------------------------------

def trouver_bandeau(image):
    """Renvoie l'image recadrée sur le bandeau jaune PROMO, ou None s'il n'y en a pas."""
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
    # 1) prix du bandeau : le nombre qui suit le mot PROMO, jusqu'à FCFA
    m = re.search(r"PROMO\D{0,4}?([\d][\d\s.,]*)\s*F?CFA", texte, re.I | re.S)
    if m:
        return en_entier(m.group(1))
    # 2) sinon le prix de la fiche : « Prix : 2 000 FCFA » (ou « Price » si la page est traduite)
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


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "donnees/tests_ocr")
