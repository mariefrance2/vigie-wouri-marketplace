import pytest
from PIL import ExifTags, Image


@pytest.fixture
def fabrique_image_exif(tmp_path):
    """Fabrique une petite image JPEG avec des métadonnées choisies.

    Utilisation : chemin = fabrique_image_exif(gps=(lat, ref, lon, ref), ...)
    Les images sont créées dans un dossier temporaire, jamais dans le dépôt.
    """

    def fabriquer(
        nom="photo.jpg",
        appareil=("TECNO", "CL8"),
        date="2026:11:03 14:22:10",
        jeton=None,
        gps=((4, 3, 0), "N", (9, 42, 0), "E"),
        taille=(32, 24),
        orientation=None,
    ):
        exif = Image.Exif()

        if orientation:
            exif[0x0112] = orientation   # Orientation (6 = à tourner de 90°)

        if appareil:
            exif[0x010F] = appareil[0]   # Make
            exif[0x0110] = appareil[1]   # Model

        ifd_exif = exif.get_ifd(ExifTags.IFD.Exif)
        if date:
            ifd_exif[0x9003] = date      # DateTimeOriginal
        if jeton:
            ifd_exif[0x9286] = b"ASCII\x00\x00\x00" + jeton.encode()  # UserComment

        if gps:
            ifd_gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
            lat, lat_ref, lon, lon_ref = gps
            ifd_gps[1] = lat_ref
            ifd_gps[2] = tuple(float(v) for v in lat)
            ifd_gps[3] = lon_ref
            ifd_gps[4] = tuple(float(v) for v in lon)

        chemin = tmp_path / nom
        Image.new("RGB", taille, "white").save(chemin, exif=exif)
        return chemin

    return fabriquer
