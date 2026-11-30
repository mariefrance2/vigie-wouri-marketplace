"""Outils EXIF : lecture des métadonnées d'une image (appareil, date, GPS, jeton).

Module partagé par cyber_exif_logs.py (audit des photos à risque) et par
telechargeur_async.py (enregistrement des métadonnées en base).
"""

import logging
import sys

from PIL import ExifTags, Image

logger = logging.getLogger(__name__)

# Balises dans lesquelles le jeton EXIF peut se trouver.
# le jeton est dans ImageDescription, au format controle=<16 caractères hexadécimaux> (vérifié sur 3 images).
BALISES_JETON = (
    "ImageDescription",
    "UserComment",
    "Artist",
    "Copyright",
    "XPComment",
)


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
# 4. OUTIL D'EXPLORATION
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


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage : python exif_outils.py chemin_image.jpg")
        sys.exit(1)

    afficher_exif(sys.argv[1])
    print("\n=== RÉSULTAT DE L'EXTRACTION ===")
    for cle, valeur in extraire_exif(sys.argv[1]).items():
        print(f"{cle} : {valeur!r}")