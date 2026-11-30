import asyncio
import hashlib
import os
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import imagehash
from dotenv import load_dotenv
from PIL import ExifTags, Image

from collecteur_http import AccesInterditRobotsError, CollecteurResponsable

load_dotenv()


def _convertir_dms_en_degres(dms, ref: str) -> Optional[float]:
    try:
        degres = float(dms)
        minutes = float(dms) / 60.0
        secondes = float(dms) / 3600.0
        val = degres + minutes + secondes
        if ref in ("S", "W"):
            val = -val
        return round(val, 6)
    except Exception:
        return None


def extraire_metadonnees_image(chemin_fichier: Path) -> Dict[str, Any]:
    """Calcule SHA-256, phash et extrait les metadonnees EXIF (appareil, date, GPS, jeton)."""
    h = hashlib.sha256()
    with chemin_fichier.open("rb") as f:
        for bloc in iter(lambda: f.read(65536), b""):
            h.update(bloc)
    sha256_hex = h.hexdigest()

    infos: Dict[str, Any] = {
        "sha256": sha256_hex,
        "phash": None,
        "appareil": None,
        "date": None,
        "gps_lat": None,
        "gps_lon": None,
        "jeton_exif": None,
    }

    try:
        with Image.open(chemin_fichier) as img:
            infos["phash"] = str(imagehash.phash(img))
            exif_raw = img.getexif()
            if exif_raw:
                tags = {ExifTags.TAGS.get(k, str(k)): v for k, v in exif_raw.items()}
                marque = str(tags.get("Make", "")).strip()
                modele = str(tags.get("Model", "")).strip()
                if marque or modele:
                    infos["appareil"] = f"{marque} {modele}".strip()
                infos["date"] = str(tags.get("DateTimeOriginal") or tags.get("DateTime") or "") or None

                # Recherche d'un jeton de controle dans UserComment / ImageDescription / Software
                for champ_texte in ("UserComment", "ImageDescription", "Software", "Artist"):
                    val_txt = str(tags.get(champ_texte, ""))
                    m = re.search(r"(?:JETON|CTRL|WOURI)[-_: ]*([A-Za-z0-9_-]{6,})", val_txt, re.I)
                    if m:
                        infos["jeton_exif"] = m.group(0).strip()
                        break

                gps_ifd = exif_raw.get_ifd(0x8825)
                if gps_ifd:
                    gps_tags = {ExifTags.GPSTAGS.get(k, str(k)): v for k, v in gps_ifd.items()}
                    if "GPSLatitude" in gps_tags and "GPSLatitudeRef" in gps_tags:
                        infos["gps_lat"] = _convertir_dms_en_degres(
                            gps_tags["GPSLatitude"], gps_tags["GPSLatitudeRef"]
                        )
                    if "GPSLongitude" in gps_tags and "GPSLongitudeRef" in gps_tags:
                        infos["gps_lon"] = _convertir_dms_en_degres(
                            gps_tags["GPSLongitude"], gps_tags["GPSLongitudeRef"]
                        )
    except Exception:
        pass

    return infos


class TelechargeurMediaAsync:
    """Mission 4 : telechargement async des photos Wouri + collecte Wikimedia Commons."""

    VILLES_CIBLES = ["Douala", "Yaoundé", "Bafoussam"]
    LICENCES_AUTORISEES = ("cc0", "cc-by", "cc by", "public domain", "pd")
    TAILLE_MAX_OCTETS = 10 * 1024 * 1024

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or os.getenv("DB_PATH", "donnees/vigie.db")
        self.dossier_images = Path(os.getenv("DOSSIER_IMAGES", "donnees/images"))
        self.dossier_wiki = Path("donnees/wikimedia")
        self.dossier_images.mkdir(parents=True, exist_ok=True)
        self.dossier_wiki.mkdir(parents=True, exist_ok=True)
        self.collecteur = CollecteurResponsable(db_path=self.db_path)

    async def _telecharger_une_photo(
        self, client: httpx.AsyncClient, photo_id: int, annonce_id: str, url: str, etag_actuel: Optional[str]
    ) -> str:
        try:
            cfg = self.collecteur.obtenir_config_async(url)
        except AccesInterditRobotsError:
            return "interdit_robots"

        headers = {"User-Agent": cfg["user_agent"]}
        if etag_actuel:
            headers["If-None-Match"] = etag_actuel

        async with cfg["semaphore"]:
            await asyncio.sleep(cfg["crawl_delay"])
            debut = time.perf_counter()
            try:
                async with client.stream("GET", url, headers=headers, timeout=20.0) as rep:
                    duree_ms = (time.perf_counter() - debut) * 1000
                    if rep.status_code == 304:
                        self.collecteur.enregistrer_requete("wouri", url, 304, 0, duree_ms)
                        return "304_cache"
                    if rep.status_code != 200:
                        self.collecteur.enregistrer_requete("wouri", url, rep.status_code, 0, duree_ms)
                        return f"http_{rep.status_code}"

                    ctype = rep.headers.get("content-type", "").lower()
                    if not ctype.startswith("image/"):
                        return "mime_invalide"

                    ext = ".png" if "png" in ctype else ".webp" if "webp" in ctype else ".jpg"
                    chemin_dest = self.dossier_images / f"{annonce_id}_{photo_id}{ext}"
                    total_octets = 0
                    with chemin_dest.open("wb") as f:
                        async for bloc in rep.aiter_bytes(chunk_size=16384):
                            total_octets += len(bloc)
                            if total_octets > self.TAILLE_MAX_OCTETS:
                                f.close()
                                chemin_dest.unlink(missing_ok=True)
                                return "trop_volumineux"
                            f.write(bloc)

                    self.collecteur.enregistrer_requete("wouri", url, 200, total_octets, duree_ms)
                    meta = extraire_metadonnees_image(chemin_dest)
                    jour = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                    with sqlite3.connect(self.db_path) as conn:
                        conn.execute(
                            "UPDATE photos SET chemin_local=?, etag=?, sha256=?, phash=?, exif_appareil=?, exif_date=?, exif_gps_lat=?, exif_gps_lon=?, jeton_exif=? WHERE id=?",
                            (str(chemin_dest), rep.headers.get("etag"), meta["sha256"], meta["phash"], meta["appareil"], meta["date"], meta["gps_lat"], meta["gps_lon"], meta["jeton_exif"], photo_id),
                        )
                        if meta["jeton_exif"]:
                            conn.execute("INSERT OR IGNORE INTO controles (chemin, jeton, jour, source) VALUES (?, ?, ?, 'exif')", (url, meta["jeton_exif"], jour))
                    return "telecharge"
            except Exception:
                return "erreur_reseau"

    async def telecharger_photos_wouri(self, limite: Optional[int] = None) -> Dict[str, int]:
        with sqlite3.connect(self.db_path) as conn:
            sql = "SELECT id, annonce, url, etag FROM photos WHERE url NOT LIKE '%/images/originaux/%' ORDER BY annonce, largeur DESC"
            if limite:
                sql += f" LIMIT {int(limite)}"
            lignes = conn.execute(sql).fetchall()

        stats = {"telecharge": 0, "304_cache": 0, "autre": 0}
        async with httpx.AsyncClient(follow_redirects=True) as client:
            taches = [self._telecharger_une_photo(client, pid, ann, u, etag) for pid, ann, u, etag in lignes]
            for r in await asyncio.gather(*taches):
                stats[r if r in stats else "autre"] += 1
        return stats

    async def collecter_wikimedia_villes(self) -> int:
        api_url = "https://commons." + "wikimedia.org/w/api.php"
        jour = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        nb_ajoutes = 0
        async with httpx.AsyncClient(headers={"User-Agent": "VigieWouriBot/1.0 (https://github.com/mariefrance2/vigie-wouri-marketplace; contact@keyce.cm) httpx/0.28"}, follow_redirects=True) as client:
            for ville in self.VILLES_CIBLES:
                params = {"action": "query", "generator": "search", "gsrsearch": f"filetype:bitmap {ville} Cameroon", "gsrnamespace": 6, "gsrlimit": 5, "prop": "imageinfo", "iiprop": "url|size|sha1|extmetadata", "iiurlwidth": 800, "format": "json", "formatversion": "2"}
                debut = time.perf_counter()
                try:
                    rep = await client.get(api_url, params=params, timeout=30.0)
                except Exception as exc:
                    print(f"[WARN] Reseau indisponible pour Wikimedia ({ville}) : {exc}")
                    continue
                self.collecteur.enregistrer_requete("wikimedia", str(rep.url), rep.status_code, len(rep.content), (time.perf_counter() - debut) * 1000)
                if rep.status_code != 200:
                    continue
                try:
                    data_json = rep.json()
                except Exception as exc:
                    print(f"[WARN] Reponse Wikimedia non JSON pour {ville} (status={rep.status_code}) : {exc}")
                    continue
                for page_data in data_json.get("query", {}).get("pages", []):
                    ii_list = page_data.get("imageinfo", [])
                    if not ii_list:
                        continue
                    ii = ii_list[0]
                    extmeta = ii.get("extmetadata", {})
                    licence = extmeta.get("LicenseShortName", {}).get("value", "").strip()
                    if not any(ok in licence.lower() for ok in self.LICENCES_AUTORISEES):
                        continue
                    auteur = re.sub(r"<[^>]+>", "", extmeta.get("Artist", {}).get("value", "Auteur inconnu")).strip()
                    titre_fichier = page_data.get("title", f"File:{ville}.jpg")
                    url_thumb = ii.get("thumburl") or ii.get("url")
                    d_img = time.perf_counter()
                    try:
                        rep_img = await client.get(url_thumb, timeout=45.0)
                    except Exception as exc_img:
                        print(f"[WARN] Timeout miniature {ville}, essai suivant : {exc_img}")
                        continue
                    self.collecteur.enregistrer_requete("wikimedia", url_thumb, rep_img.status_code, len(rep_img.content), (time.perf_counter() - d_img) * 1000)
                    if rep_img.status_code != 200:
                        continue
                    nom_propre = re.sub(r"[^A-Za-z0-9_.-]", "_", titre_fichier.replace("File:", ""))
                    chemin_local = self.dossier_wiki / f"{ville.lower()}_{nom_propre}"
                    chemin_local.write_bytes(rep_img.content)
                    mention = f"{titre_fichier} - {auteur} ({licence}) via Wikimedia Commons"
                    with sqlite3.connect(self.db_path) as conn:
                        conn.execute(
                            "INSERT INTO wikimedia_images (ville, titre_fichier, url_miniature, url_description, chemin_local, sha1_distant, sha256_local, auteur, licence, mention_credit, date_collecte) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(titre_fichier) DO UPDATE SET chemin_local=excluded.chemin_local, licence=excluded.licence, mention_credit=excluded.mention_credit",
                            (ville, titre_fichier, url_thumb, ii.get("descriptionurl", ""), str(chemin_local), ii.get("sha1", ""), hashlib.sha256(rep_img.content).hexdigest(), auteur, licence, mention, jour),
                        )
                    nb_ajoutes += 1
                    break
        return nb_ajoutes


def executer_tout(limite_photos: Optional[int] = None) -> str:
    t = TelechargeurMediaAsync()
    bilan_photos = asyncio.run(t.telecharger_photos_wouri(limite=limite_photos))
    nb_wiki = asyncio.run(t.collecter_wikimedia_villes())
    return f"Photos Wouri: {bilan_photos} | Images Wikimedia: {nb_wiki}"


if __name__ == "__main__":
    import sys
    lim = int(sys.argv[1]) if len(sys.argv) > 1 else None
    print(executer_tout(limite_photos=lim))







