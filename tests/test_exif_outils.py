import pytest
from PIL import Image, PngImagePlugin

from exif_outils import (
    auditer_dossier,
    contient_metadonnees,
    convertir_gps,
    decoder_valeur,
    ecrire_csv,
    extraire_exif,
    normaliser_jeton,
    resumer_audit,
    supprimer_exif,
    variante_du_fichier,
)


# -----------------------------------------------------
# Conversion GPS (valeurs calculées à la main)
# -----------------------------------------------------

def test_convertir_gps_nord():
    # 4° 3' 0" = 4 + 3/60 = 4,05
    assert convertir_gps((4, 3, 0), "N") == pytest.approx(4.05)


def test_convertir_gps_secondes():
    # 9° 42' 36" = 9 + 42/60 + 36/3600 = 9,71
    assert convertir_gps((9, 42, 36), "E") == pytest.approx(9.71)


@pytest.mark.parametrize("reference", ["S", "W"])
def test_convertir_gps_sud_ouest_negatifs(reference):
    assert convertir_gps((4, 3, 0), reference) == pytest.approx(-4.05)


def test_convertir_gps_reference_invalide():
    with pytest.raises(ValueError):
        convertir_gps((4, 3, 0), "X")


# -----------------------------------------------------
# Décodage des valeurs
# -----------------------------------------------------

def test_decoder_user_comment_ascii():
    assert decoder_valeur("UserComment", b"ASCII\x00\x00\x00ABC123") == "ABC123"


def test_decoder_retire_les_caracteres_nuls():
    assert decoder_valeur("Make", "TECNO\x00\x00") == "TECNO"


# -----------------------------------------------------
# Extraction sur des images fabriquées
# -----------------------------------------------------

def test_extraire_exif_complet(fabrique_image_exif):
    chemin = fabrique_image_exif(jeton="JETON-G03-2026")

    infos = extraire_exif(chemin)

    assert infos["appareil"] == "TECNO CL8"
    assert infos["date"] == "2026:11:03 14:22:10"
    assert infos["latitude"] == pytest.approx(4.05)
    assert infos["longitude"] == pytest.approx(9.7)
    assert infos["jeton"] == "JETON-G03-2026"
    assert infos["gps_present"] is True
    assert infos["gps_lisible"] is True


def test_extraire_exif_sans_gps(fabrique_image_exif):
    chemin = fabrique_image_exif(gps=None)

    infos = extraire_exif(chemin)

    assert infos["gps_present"] is False
    assert infos["latitude"] is None
    assert infos["appareil"] == "TECNO CL8"


def test_extraire_exif_image_sans_aucun_exif(fabrique_image_exif):
    chemin = fabrique_image_exif(appareil=None, date=None, gps=None)

    infos = extraire_exif(chemin)

    assert infos["appareil"] == ""
    assert infos["gps_present"] is False


def test_gps_illisible_nest_pas_classe_sans_gps(fabrique_image_exif):
    # Référence "X" invalide : le GPS existe mais ne peut pas être converti.
    chemin = fabrique_image_exif(gps=((4, 3, 0), "X", (9, 42, 0), "E"))

    infos = extraire_exif(chemin)

    assert infos["gps_present"] is True
    assert infos["gps_lisible"] is False
    assert infos["latitude"] is None


def test_fichier_qui_nest_pas_une_image(tmp_path):
    faux = tmp_path / "faux.jpg"
    faux.write_text("ceci n'est pas une image")

    with pytest.raises(OSError):
        extraire_exif(faux)


# -----------------------------------------------------
# Suppression des métadonnées
# -----------------------------------------------------

def test_supprimer_exif_retire_toutes_les_metadonnees(fabrique_image_exif, tmp_path):
    entree = fabrique_image_exif(jeton="JETON-SECRET-0001")
    sortie = tmp_path / "propre.jpg"

    # Préconditions : sans elles, le test passerait même si le script ne faisait rien.
    avant = extraire_exif(entree)
    assert avant["gps_present"] is True
    assert avant["appareil"] == "TECNO CL8"
    assert avant["jeton"] == "JETON-SECRET-0001"
    assert b"JETON-SECRET-0001" in entree.read_bytes()
    assert contient_metadonnees(entree) is True

    supprimer_exif(entree, sortie)

    apres = extraire_exif(sortie)
    assert apres["gps_present"] is False
    assert apres["latitude"] is None
    assert apres["appareil"] == ""
    assert apres["date"] == ""
    assert apres["jeton"] == ""
    assert contient_metadonnees(sortie) is False
    # Le jeton n'apparaît nulle part dans les octets du fichier.
    assert b"JETON-SECRET-0001" not in sortie.read_bytes()


def test_supprimer_exif_image_toujours_lisible_et_meme_taille(fabrique_image_exif, tmp_path):
    entree = fabrique_image_exif(taille=(40, 20))
    sortie = tmp_path / "propre.jpg"

    supprimer_exif(entree, sortie)

    with Image.open(sortie) as image:
        image.load()
        assert image.size == (40, 20)
        assert image.format == "JPEG"


def test_supprimer_exif_applique_l_orientation(fabrique_image_exif, tmp_path):
    # Orientation 6 : l'image doit s'afficher tournée, donc largeur et hauteur échangées.
    entree = fabrique_image_exif(taille=(40, 20), orientation=6)
    sortie = tmp_path / "propre.jpg"

    supprimer_exif(entree, sortie)

    with Image.open(sortie) as image:
        assert image.size == (20, 40)


def test_supprimer_exif_meme_chemin_en_entree_et_en_sortie(fabrique_image_exif):
    chemin = fabrique_image_exif(jeton="JETON-SECRET-0002")

    supprimer_exif(chemin, chemin)

    assert extraire_exif(chemin)["gps_present"] is False
    assert b"JETON-SECRET-0002" not in chemin.read_bytes()
    assert not chemin.with_name(chemin.name + ".tmp").exists()


def test_supprimer_exif_png_texte(tmp_path):
    entree = tmp_path / "texte.png"
    infos = PngImagePlugin.PngInfo()
    infos.add_text("Comment", "JETON-PNG-SECRET")
    Image.new("RGB", (16, 16), "white").save(entree, pnginfo=infos)
    assert b"JETON-PNG-SECRET" in entree.read_bytes()

    sortie = tmp_path / "propre.png"
    supprimer_exif(entree, sortie)

    assert b"JETON-PNG-SECRET" not in sortie.read_bytes()
    assert contient_metadonnees(sortie) is False


def test_supprimer_exif_refuse_une_image_animee(tmp_path):
    animee = tmp_path / "anim.gif"
    # Deux images de couleurs différentes (deux images identiques seraient fusionnées).
    premiere = Image.new("RGB", (8, 8), "red")
    seconde = Image.new("RGB", (8, 8), "blue")
    premiere.save(animee, save_all=True, append_images=[seconde])
    with Image.open(animee) as verification:
        assert verification.n_frames == 2

    with pytest.raises(ValueError):
        supprimer_exif(animee, tmp_path / "sortie.gif")


def test_supprimer_exif_fichier_qui_nest_pas_une_image(tmp_path):
    faux = tmp_path / "faux.jpg"
    faux.write_text("ceci n'est pas une image")

    with pytest.raises(OSError):
        supprimer_exif(faux, tmp_path / "sortie.jpg")


# -----------------------------------------------------
# Audit d'un dossier
# -----------------------------------------------------

@pytest.mark.parametrize(
    ("nom", "attendu"),
    [
        ("p123-400.jpg", "400"),
        ("a0031_1200.jpeg", "1200"),
        ("original.jpg", "inconnue"),
    ],
)
def test_variante_du_fichier(nom, attendu):
    assert variante_du_fichier(nom) == attendu


def test_audit_dossier(fabrique_image_exif, tmp_path):
    # Trois images dans tmp_path : deux avec GPS (400 et 1200), une sans (800).
    fabrique_image_exif(nom="a_400.jpg", jeton="J1")
    fabrique_image_exif(nom="a_800.jpg", gps=None, jeton="J2")
    fabrique_image_exif(nom="a_1200.jpg", jeton="J3")
    (tmp_path / "faux_400.jpg").write_text("pas une image")
    (tmp_path / "notes.txt").write_text("ignoré")

    lignes = auditer_dossier(tmp_path)

    assert [ligne["fichier"] for ligne in lignes] == [
        "a_1200.jpg", "a_400.jpg", "a_800.jpg", "faux_400.jpg",
    ]

    resume = resumer_audit(lignes)
    assert resume["400"]["fichiers"] == 2
    assert resume["400"]["gps"] == 1
    assert resume["400"]["illisibles"] == 1
    assert resume["800"]["gps"] == 0
    assert resume["800"]["jeton"] == 1
    assert resume["1200"]["gps"] == 1


def test_audit_ecrit_un_csv(fabrique_image_exif, tmp_path):
    fabrique_image_exif(nom="a_400.jpg")
    sortie = tmp_path / "audit.csv"

    ecrire_csv(auditer_dossier(tmp_path), sortie)

    contenu = sortie.read_text(encoding="utf-8")
    assert contenu.startswith("fichier;variante;gps_present")
    assert "a_400.jpg" in contenu


# -----------------------------------------------------
# Normalisation du jeton
# -----------------------------------------------------

@pytest.mark.parametrize(
    ("brut", "attendu"),
    [
        ("controle=b6ecec70a1b6378b", "b6ecec70a1b6378b"),   # cas réel de l'EXIF
        ("b6ecec70a1b6378b", "b6ecec70a1b6378b"),            # déjà normalisé (HTML)
        ("  controle=b6ecec70a1b6378b \n", "b6ecec70a1b6378b"),
        ("CONTROLE=b6ecec70a1b6378b", "b6ecec70a1b6378b"),
        ("", ""),
        (None, ""),
    ],
)
def test_normaliser_jeton(brut, attendu):
    assert normaliser_jeton(brut) == attendu


def test_normaliser_jeton_ne_touche_pas_au_milieu_du_texte():
    # Seul un préfixe est retiré, pas une occurrence au milieu.
    assert normaliser_jeton("abccontrole=def") == "abccontrole=def"


def test_jeton_exif_et_jeton_html_deviennent_comparables(fabrique_image_exif):
    jeton_html = "f3a6384d6c8f5abb"   # format lu dans <meta name="wouri-controle">
    chemin = fabrique_image_exif(jeton=f"controle={jeton_html}")

    jeton_exif = extraire_exif(chemin)["jeton"]

    assert jeton_exif == f"controle={jeton_html}"      # valeur brute de l'EXIF
    assert normaliser_jeton(jeton_exif) == jeton_html  # valeur enregistrée en base