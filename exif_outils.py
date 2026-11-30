"""Outils EXIF : lecture des métadonnées d'une image (appareil, date, GPS, jeton).

Module partagé par cyber_exif_logs.py (audit des photos à risque) et par
telechargeur_async.py (enregistrement des métadonnées en base).
"""

import argparse
import csv
import logging
import os
import re
from collections import defaultdict
from pathlib import Path

from PIL import ExifTags, Image, ImageOps

logger = logging.getLogger(__name__)

# Balises dans lesquelles le jeton EXIF peut se trouver.
# Constaté sur 3 vraies images : il est dans ImageDescription, au format
# "controle=<16 caractères hexadécimaux>" (différent pour chaque image).
BALISES_JETON = (
    "ImageDescription",
    "UserComment",
    "Artist",
    "Copyright",
    "XPComment",
)


EXTENSIONS_IMAGES = (".jpg", ".jpeg", ".png", ".webp")

# Largeur de variante dans un nom de fichier : p123-400.jpg ou a0031_400.jpg
MOTIF_VARIANTE = re.compile(r"[-_](\d{3,4})\.[A-Za-z]+$")


# =====================================================
# 1. CONVERSION DES COORDONNÉES GPS
# =====================================================

def convertir_gps(coordonnees, reference):
    """Convertit (degrés, minutes, secondes) + N/S/E/W en degrés décimaux."""
    if reference not in ("N", "S", "E", "W"):
        raise ValueError(f"Référence GPS invalide : {reference!r}")
    if len(coordonnees) != 3:
        raise ValueError(f"Coordonnées GPS invalides : {coordonnees!r}")

    degres, minutes, secondes = (float(valeur) for valeur in coordonnees)
    resultat = degres + minutes / 60 + secondes / 3600

    if reference in ("S", "W"):
        resultat = -resultat

    return resultat


# =====================================================
# 2. LECTURE DES BALISES
# =====================================================

def decoder_valeur(nom, valeur):
    """Transforme une valeur EXIF en texte lisible (gère les octets)."""
    if isinstance(valeur, bytes):
        if nom.startswith("XP"):                 # XPComment... : UTF-16
            texte = valeur.decode("utf-16-le", errors="replace")
        elif valeur.startswith(b"ASCII\x00\x00\x00"):  # UserComment
            texte = valeur[8:].decode("ascii", errors="replace")
        elif valeur.startswith(b"UNICODE\x00"):
            texte = valeur[8:].decode("utf-16", errors="replace")
        else:
            texte = valeur.decode("utf-8", errors="replace")
    else:
        texte = str(valeur)

    return texte.replace("\x00", "").strip()


PREFIXE_JETON = "controle="


def normaliser_jeton(texte):
    """Retire le préfixe 'controle=' d'un jeton lu dans l'EXIF.

    Dans le HTML, le jeton est seulement les 16 caractères hexadécimaux ;
    dans l'EXIF, il est écrit 'controle=<16 caractères>'. Pour que les
    trois sources (html, exif, visuel) soient comparables dans la table
    controles, on n'enregistre que la partie après le préfixe.
    """
    texte = (texte or "").strip()

    if texte.lower().startswith(PREFIXE_JETON):
        texte = texte[len(PREFIXE_JETON):]

    return texte.strip()


def lire_balises(exif):
    """Fusionne la section principale et la section Exif en {nom: valeur}."""
    balises = {
        ExifTags.TAGS.get(identifiant, identifiant): valeur
        for identifiant, valeur in exif.items()
    }

    for identifiant, valeur in exif.get_ifd(ExifTags.IFD.Exif).items():
        balises[ExifTags.TAGS.get(identifiant, identifiant)] = valeur

    return balises


def lire_gps(exif):
    """Renvoie {nom: valeur} de la section GPS (dictionnaire vide si absente)."""
    return {
        ExifTags.GPSTAGS.get(identifiant, identifiant): valeur
        for identifiant, valeur in exif.get_ifd(ExifTags.IFD.GPSInfo).items()
    }


# =====================================================
# 3. EXTRACTION POUR LA BASE
# =====================================================

def extraire_exif(chemin):
    """Extrait appareil, date, position GPS et jeton d'une image.

    Retourne un dictionnaire :
      - appareil, date, jeton : textes (vides si absents) ;
      - latitude, longitude : degrés décimaux ou None ;
      - gps_present : une section GPS existe dans l'image ;
      - gps_lisible : la section GPS a pu être convertie en coordonnées.

    Une photo dont le GPS est présent mais illisible n'est PAS classée "sans
    GPS" : gps_present vaut True et gps_lisible False, avec un avertissement.

    Lève l'exception de Pillow (OSError / UnidentifiedImageError) si le
    fichier n'est pas une image : c'est à l'appelant de la traiter.
    """
    resultat = {
        "appareil": "",
        "date": "",
        "latitude": None,
        "longitude": None,
        "jeton": "",
        "gps_present": False,
        "gps_lisible": False,
    }

    with Image.open(chemin) as image:
        exif = image.getexif()

        balises = lire_balises(exif)

        marque = decoder_valeur("Make", balises.get("Make", ""))
        modele = decoder_valeur("Model", balises.get("Model", ""))
        resultat["appareil"] = f"{marque} {modele}".strip()

        for nom in ("DateTimeOriginal", "DateTimeDigitized", "DateTime"):
            if balises.get(nom):
                resultat["date"] = decoder_valeur(nom, balises[nom])
                break

        for nom in BALISES_JETON:
            if balises.get(nom):
                texte = decoder_valeur(nom, balises[nom])
                if texte:
                    resultat["jeton"] = texte
                    break

        gps = lire_gps(exif)
        if gps:
            resultat["gps_present"] = True
            try:
                resultat["latitude"] = convertir_gps(
                    gps["GPSLatitude"], gps["GPSLatitudeRef"]
                )
                resultat["longitude"] = convertir_gps(
                    gps["GPSLongitude"], gps["GPSLongitudeRef"]
                )
                resultat["gps_lisible"] = True
            except (KeyError, TypeError, ValueError) as erreur:
                logger.warning(
                    "GPS présent mais illisible dans %s : %r", chemin, erreur
                )

    return resultat


# =====================================================
# 4. SUPPRESSION DES MÉTADONNÉES
# =====================================================

def contient_metadonnees(chemin):
    """Indique si une image contient encore des métadonnées (EXIF, XMP,
    commentaire JPEG, texte PNG)."""
    with Image.open(chemin) as image:
        if len(image.getexif()) > 0:
            return True
        if any(cle in image.info for cle in ("exif", "xmp", "comment")):
            return True
        if getattr(image, "text", None):  # blocs texte des PNG
            return True
    return False


def supprimer_exif(chemin_entree, chemin_sortie, qualite_jpeg=95):
    """Reconstruit une image à partir de ses seuls pixels.

    Aucune métadonnée (EXIF, GPS, XMP, commentaires, blocs texte) n'est
    recopiée. L'orientation EXIF est appliquée aux pixels avant la
    suppression, pour que la photo ne s'affiche pas de travers.

    - Les images animées sont refusées (ValueError) plutôt que réduites
      silencieusement à leur première image.
    - Le fichier est écrit sous un nom temporaire puis renommé : une erreur
      ne laisse pas de fichier à moitié écrit, et l'entrée et la sortie
      peuvent être le même chemin.
    - Après écriture, le fichier est relu pour vérifier qu'il ne contient
      plus de métadonnées.

    Retourne le chemin du fichier nettoyé.
    """
    chemin_sortie = Path(chemin_sortie)

    with Image.open(chemin_entree) as source:
        format_image = source.format  # à lire AVANT toute transformation
        if format_image is None:
            raise ValueError("Format d'image non reconnu.")

        if getattr(source, "n_frames", 1) > 1:
            raise ValueError("Image animée non prise en charge.")

        # Applique la rotation demandée par la balise Orientation.
        image = ImageOps.exif_transpose(source)

        # Les images indexées sont converties pour conserver leur
        # apparence sans recopier leur palette.
        if image.mode == "P":
            mode = "RGBA" if "transparency" in image.info else "RGB"
            image = image.convert(mode)

        # JPEG ne prend pas en charge tous les modes de Pillow.
        if format_image == "JPEG" and image.mode not in ("RGB", "L", "CMYK"):
            image = image.convert("RGB")

        taille = image.size
        mode = image.mode
        pixels = image.tobytes()

    image_propre = Image.frombytes(mode, taille, pixels)

    options = {"format": format_image}
    if format_image == "JPEG":
        options["quality"] = qualite_jpeg

    temporaire = chemin_sortie.with_name(chemin_sortie.name + ".tmp")
    try:
        image_propre.save(temporaire, **options)
        image_propre.close()

        if contient_metadonnees(temporaire):
            raise RuntimeError(
                f"Des métadonnées subsistent dans {chemin_sortie}"
            )

        os.replace(temporaire, chemin_sortie)
    finally:
        if temporaire.exists():
            temporaire.unlink()

    logger.info("Image nettoyée : %s", chemin_sortie)
    return chemin_sortie


# =====================================================
# 5. AUDIT D'UN DOSSIER D'IMAGES
# =====================================================

def variante_du_fichier(nom):
    """Largeur de la variante lue dans le nom du fichier, ou 'inconnue'."""
    correspondance = MOTIF_VARIANTE.search(nom)
    return correspondance.group(1) if correspondance else "inconnue"


def auditer_dossier(dossier):
    """Extrait l'EXIF de toutes les images d'un dossier.

    Retourne une liste de dictionnaires (une ligne par fichier). Une image
    illisible n'arrête pas l'audit : sa ligne porte un champ 'erreur'.
    """
    lignes = []

    for chemin in sorted(Path(dossier).iterdir()):
        if chemin.suffix.lower() not in EXTENSIONS_IMAGES:
            continue

        ligne = {
            "fichier": chemin.name,
            "variante": variante_du_fichier(chemin.name),
            "erreur": "",
        }

        try:
            ligne.update(extraire_exif(chemin))
        except OSError as erreur:  # image illisible ou fichier corrompu
            ligne["erreur"] = str(erreur)

        lignes.append(ligne)

    return lignes


def resumer_audit(lignes):
    """Compte, par variante, les fichiers avec GPS, GPS illisible, jeton."""
    resume = defaultdict(lambda: {
        "fichiers": 0,
        "gps": 0,
        "gps_illisible": 0,
        "jeton": 0,
        "illisibles": 0,
    })

    for ligne in lignes:
        ligne_resume = resume[ligne["variante"]]
        ligne_resume["fichiers"] += 1

        if ligne["erreur"]:
            ligne_resume["illisibles"] += 1
            continue

        if ligne["gps_present"]:
            ligne_resume["gps"] += 1
            if not ligne["gps_lisible"]:
                ligne_resume["gps_illisible"] += 1
        if ligne["jeton"]:
            ligne_resume["jeton"] += 1

    return dict(resume)


def afficher_audit(lignes):
    print(
        f"{'Fichier':<28}{'Var.':<9}{'GPS':<6}{'Latitude':<11}"
        f"{'Longitude':<11}{'Appareil':<20}{'Jeton':<8}"
    )
    print("-" * 93)

    for ligne in lignes:
        if ligne["erreur"]:
            print(f"{ligne['fichier']:<28}{ligne['variante']:<9}"
                  f"ILLISIBLE : {ligne['erreur']}")
            continue

        gps = "oui" if ligne["gps_present"] else "non"
        if ligne["gps_present"] and not ligne["gps_lisible"]:
            gps = "?"
        latitude = "" if ligne["latitude"] is None else f"{ligne['latitude']:.5f}"
        longitude = "" if ligne["longitude"] is None else f"{ligne['longitude']:.5f}"
        jeton = "oui" if ligne["jeton"] else "non"

        print(
            f"{ligne['fichier']:<28}{ligne['variante']:<9}{gps:<6}"
            f"{latitude:<11}{longitude:<11}{ligne['appareil']:<20}{jeton:<8}"
        )

    print("\n===== RÉSUMÉ PAR VARIANTE =====")
    print(f"{'Variante':<10}{'Fichiers':<10}{'Avec GPS':<10}"
          f"{'GPS illisible':<15}{'Avec jeton':<12}{'Illisibles':<10}")
    for variante, r in sorted(resumer_audit(lignes).items()):
        print(
            f"{variante:<10}{r['fichiers']:<10}{r['gps']:<10}"
            f"{r['gps_illisible']:<15}{r['jeton']:<12}{r['illisibles']:<10}"
        )


def ecrire_csv(lignes, chemin_csv):
    """Enregistre le tableau d'audit dans un fichier CSV (hors dépôt)."""
    colonnes = [
        "fichier", "variante", "gps_present", "gps_lisible", "latitude",
        "longitude", "appareil", "date", "jeton", "erreur",
    ]
    with open(chemin_csv, "w", newline="", encoding="utf-8") as fichier:
        ecrivain = csv.DictWriter(
            fichier, fieldnames=colonnes, extrasaction="ignore", delimiter=";"
        )
        ecrivain.writeheader()
        ecrivain.writerows(lignes)


# =====================================================
# 6. OUTIL D'EXPLORATION ET LIGNE DE COMMANDE
# =====================================================

def afficher_exif(chemin):
    """Affiche toutes les balises d'une image (à utiliser pour explorer)."""
    with Image.open(chemin) as image:
        exif = image.getexif()

        print("=== BALISES PRINCIPALES ===")
        for identifiant, valeur in exif.items():
            nom = ExifTags.TAGS.get(identifiant, identifiant)
            print(f"{nom} : {valeur!r}")

        print("\n=== SECTION EXIF ===")
        for identifiant, valeur in exif.get_ifd(ExifTags.IFD.Exif).items():
            nom = ExifTags.TAGS.get(identifiant, identifiant)
            print(f"{nom} : {valeur!r}")

        print("\n=== SECTION GPS ===")
        for nom, valeur in lire_gps(exif).items():
            print(f"{nom} : {valeur!r}")


def main():
    parseur = argparse.ArgumentParser(description="Outils EXIF")
    parseur.add_argument("chemin", help="image, ou dossier avec --audit")
    parseur.add_argument(
        "--audit", action="store_true",
        help="analyser toutes les images d'un dossier",
    )
    parseur.add_argument("--csv", help="enregistrer l'audit dans ce fichier CSV")
    arguments = parseur.parse_args()

    if arguments.audit:
        lignes = auditer_dossier(arguments.chemin)
        afficher_audit(lignes)
        if arguments.csv:
            ecrire_csv(lignes, arguments.csv)
            print(f"\nTableau enregistré dans {arguments.csv}")
    else:
        afficher_exif(arguments.chemin)
        print("\n=== RÉSULTAT DE L'EXTRACTION ===")
        for cle, valeur in extraire_exif(arguments.chemin).items():
            print(f"{cle} : {valeur!r}")


if __name__ == "__main__":
    main()