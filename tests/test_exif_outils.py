import pytest

from exif_outils import convertir_gps, decoder_valeur, extraire_exif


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