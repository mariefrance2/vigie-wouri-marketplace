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
<<<<<<< HEAD
 le script calcule aussi le taux de prix correctement lus par prétraitement)

Traitement complet (appelé par main.py via executer_tout()) :  python analyse_vision.py --tout
  1. évalue les 3 prétraitements sur donnees/reference.csv (taux + matrice de confusion),
  2. garde le meilleur et l'applique à toutes les captures de la base,
  3. écrit la table verifications et la section Membre 4 de resultats.md.
=======
 le script calcule aussi le taux de prix correctement lus par prÃ©traitement)
>>>>>>> origin/main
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


<<<<<<< HEAD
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
=======


def _distance_hamming_phash(h1: str, h2: str) -> int:
    try:
        return bin(int(h1, 16) ^ int(h2, 16)).count("1")
    except Exception:
        return 99


def evaluer_reference(dossier_captures: Path, chemin_ref: str = "donnees/reference.csv") -> str:
    """Section 1 Mission 5 : evalue les 3 pretraitements sur reference.csv (30+ annonces)."""
    p_ref = Path(chemin_ref)
    if not p_ref.exists():
        return "agrandissement"

    with p_ref.open(newline="", encoding="utf-8") as f:
        lignes_ref = list(csv.DictReader(f, delimiter=";"))

    scores = {m: 0 for m in PRETRAITEMENTS}
    total_evalues = 0
    for row in lignes_ref:
        ann_id = row["annonce_id"].strip().lower()
        attendu = int(row["prix_affiche_reel"])
        img_path = dossier_captures / f"{ann_id}.png"
        if not img_path.exists():
            continue
        total_evalues += 1
        for m in PRETRAITEMENTS:
            if lire_prix(img_path, m) == attendu:
                scores[m] += 1

    print("\n=====================================================================")
    print("MISSION 5 - RAPPORT D'AUDIT VISUEL & VERIFICATION DES PRIX")
    print("=====================================================================")
    if total_evalues > 0:
        print(f"\n[1. TAUX OCR SUR ECHANTILLON DE REFERENCE ({chemin_ref} : {total_evalues} annonces)]")
        for m, nb in scores.items():
            print(f"  - {m:<15} : {nb}/{total_evalues} prix corrects ({100.0 * nb / total_evalues:.1f} %)")
        meilleur = max(scores, key=scores.get)
        print(f"  => Methode retenue pour l'audit complet : {meilleur}")
        return meilleur
    return "agrandissement"


def verifier_catalogue_et_doublons(db_path: str = "donnees/vigie.db") -> str:
    """Sections 2, 3 et 4 Mission 5 : prix_saisi vs prix_lu, doublons phash et table verifications."""
    import sqlite3
    from datetime import datetime, timezone

    base_cap = Path("donnees/captures")
    sous_dossiers = sorted([d for d in base_cap.iterdir() if d.is_dir()]) if base_cap.exists() else []
    dossier_cap = sous_dossiers[-1] if sous_dossiers else Path("donnees/tests_ocr")

    meilleure_methode = evaluer_reference(dossier_cap)
    maintenant = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")

    with sqlite3.connect(db_path) as conn:
        photos_rows = conn.execute(
            "SELECT DISTINCT annonce, phash FROM photos WHERE phash IS NOT NULL AND phash != ''"
        ).fetchall()
        doublons_par_annonce = {}
        paires_doublons = []
        for i in range(len(photos_rows)):
            ann_a, hash_a = photos_rows[i]
            for j in range(i + 1, len(photos_rows)):
                ann_b, hash_b = photos_rows[j]
                dist = _distance_hamming_phash(hash_a, hash_b)
                if ann_a.lower() != ann_b.lower() and dist <= 6:
                    doublons_par_annonce.setdefault(ann_a.lower(), set()).add(ann_b.upper())
                    doublons_par_annonce.setdefault(ann_b.lower(), set()).add(ann_a.upper())
                    paire = tuple(sorted([ann_a.upper(), ann_b.upper()]))
                    if paire not in paires_doublons:
                        paires_doublons.append(paire)

        annonces = conn.execute("SELECT id, titre, prix_saisi FROM annonces ORDER BY id").fetchall()
        captures = dict(
            conn.execute(
                "SELECT LOWER(annonce), chemin FROM captures WHERE date = (SELECT MAX(date) FROM captures)"
            ).fetchall()
        )

        compteurs = {"conforme": 0, "ecart_prix": 0, "doublon_visuel": 0, "ecart_et_doublon": 0, "erreur_lecture": 0}
        anomalies_prix = []

        for ann_id, titre, prix_saisi in annonces:
            cle = ann_id.lower()
            chemin_png = captures.get(cle)
            if not chemin_png or not Path(chemin_png).exists():
                continue

            prix_lu = lire_prix(chemin_png, meilleure_methode)
            ecart = (prix_saisi - prix_lu) if prix_lu is not None else None
            dups = sorted(doublons_par_annonce.get(cle, []))

            if prix_lu is None:
                statut = "erreur_lecture"
                details = f"OCR illisible ({meilleure_methode})"
            elif ecart != 0 and dups:
                statut = "ecart_et_doublon"
                details = f"Ecart {ecart} FCFA (saisi={prix_saisi}, lu={prix_lu}) + Doublon avec {', '.join(dups)}"
                anomalies_prix.append((ann_id.upper(), titre, prix_saisi, prix_lu, ecart))
            elif ecart != 0:
                statut = "ecart_prix"
                details = f"Ecart {ecart} FCFA (saisi={prix_saisi}, lu={prix_lu})"
                anomalies_prix.append((ann_id.upper(), titre, prix_saisi, prix_lu, ecart))
            elif dups:
                statut = "doublon_visuel"
                details = f"Photo identique a : {', '.join(dups)}"
            else:
                statut = "conforme"
                details = f"Prix conforme ({prix_lu} FCFA)"

            compteurs[statut] += 1
            conn.execute(
                """
                INSERT INTO verifications (annonce, prix_saisi, prix_lu, ecart, statut, details, date_verification)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(annonce) DO UPDATE SET
                    prix_saisi = excluded.prix_saisi,
                    prix_lu = excluded.prix_lu,
                    ecart = excluded.ecart,
                    statut = excluded.statut,
                    details = excluded.details,
                    date_verification = excluded.date_verification
                """,
                (ann_id.upper(), prix_saisi, prix_lu, ecart, statut, details, maintenant),
            )

    print(f"\n[2. SYNTHESE ENREGISTREE DANS LA TABLE 'verifications']")
    for k, v in compteurs.items():
        print(f"  - {k:<18} : {v} annonces")

    print(f"\n[3. DETAIL DES ANOMALIES DE PRIX DETECTEES ({len(anomalies_prix)})]")
    for aid, tit, ps, pl, ec in anomalies_prix[:15]:
        print(f"  - {aid} ({tit[:28]:<28}) : saisi={ps:>6} FCFA | affiche={pl:>6} FCFA | ecart={ec:+d} FCFA")
    if len(anomalies_prix) > 15:
        print(f"  ... et {len(anomalies_prix) - 15} autres ecarts enregistres en base.")

    print(f"\n[4. DETAIL DES DOUBLONS VISUELS DETECTES PAR PHASH ({len(paires_doublons)} paires)]")
    for a1, a2 in paires_doublons:
        print(f"  - Paire similaire : {a1} <-> {a2}")

    return f"Methode={meilleure_methode} | {compteurs}"


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(sys.argv.pop(1))
    else:
        verifier_catalogue_et_doublons()


def calculer_matrice_confusion_iabd(
    dossier_captures: Path, chemin_ref: str = "donnees/reference.csv", methode: str = "agrandissement"
) -> dict:
    """Volet IABD : calcule VP, FP, VN, FN, Precision et Rappel sur l'echantillon de reference."""
    p_ref = Path(chemin_ref)
    if not p_ref.exists():
        return {}
    vp = fp = vn = fn = 0
    with p_ref.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter=";"):
            ann_id = row["annonce_id"].strip().lower()
            prix_saisi = int(row["prix_saisi"])
            est_anomalie_reelle = row["statut_attendu"].strip() != "conforme"
            img_path = dossier_captures / f"{ann_id}.png"
            if not img_path.exists():
                continue
            prix_lu = lire_prix(img_path, methode)
            est_anomalie_predite = (prix_lu is None) or (prix_lu != prix_saisi)
            if est_anomalie_reelle and est_anomalie_predite:
                vp += 1
            elif not est_anomalie_reelle and est_anomalie_predite:
                fp += 1
            elif not est_anomalie_reelle and not est_anomalie_predite:
                vn += 1
            else:
                fn += 1

    precision = round(100.0 * vp / (vp + fp), 1) if (vp + fp) > 0 else 0.0
    rappel = round(100.0 * vp / (vp + fn), 1) if (vp + fn) > 0 else 0.0
    print(f"\n[VOLET IABD - MATRICE DE CONFUSION ({methode})]")
    print(f"  VP={vp} | FP={fp} | VN={vn} | FN={fn} => Precision={precision}% | Rappel={rappel}%")
    return {"vp": vp, "fp": fp, "vn": vn, "fn": fn, "precision": precision, "rappel": rappel}
>>>>>>> origin/main
