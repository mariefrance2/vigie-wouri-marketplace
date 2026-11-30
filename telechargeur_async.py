"""telechargeur_async.py : téléchargeur d'images asynchrone.

Flux A : photos des annonces (table photos)  -> photos + controles
Flux B : miniatures Wikimedia Commons        -> wikimedia_images

Pièces : 1 écriture par blocs, 2 filtre de réponse, 3 phash + EXIF, 4 base,
5 téléchargement d'une image, 6 orchestration, 7 Commons.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import html
import inspect
import logging
import os
import random
import re
import sqlite3
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx2
import imagehash
from PIL import Image, UnidentifiedImageError

from collecteur_http import AccesInterditRobotsError, CollecteurResponsable
from exif_outils import extraire_exif, normaliser_jeton

log = logging.getLogger(__name__)

TAILLE_MAX_DEFAUT = 10 * 1024 * 1024  # 10 Mo
NB_ESSAIS_MAX = 4  # 1 essai + 3 reprises
DELAI_BASE = 2.0  # reprise après erreur réseau : 2 s, 4 s, 8 s (+ gigue)
DELAI_MAX = 60.0
ATTENTE_DEFAUT = 5.0  # 429/503 SANS Retry-After (le sujet : 5 s)
RETRY_AFTER_MAX = 120.0  # au-delà : on abandonne cette image pour cette exécution
STATUTS_TEMPORAIRES = {429, 502, 503, 504}

URL_API_COMMONS = "https://commons.wikimedia.org/w/api.php"
# À vérifier sur Commons (noms exacts des catégories)
CATEGORIES_COMMONS = ["Category:Douala", "Category:Yaoundé", "Category:Bafoussam"]

EXTENSIONS = {
    "image/jpeg": ".jpg", "image/jpg": ".jpg", "image/png": ".png",
    "image/webp": ".webp", "image/gif": ".gif", "image/tiff": ".tif",
}


# ============================================================ erreurs / résultat
class TailleMaximaleDepasseeError(Exception):
    """Le flux dépasse la taille maximale autorisée."""


class ImageRefuseeError(Exception):
    """Le fichier n'est pas une image valide."""


class _ErreurTemporaire(Exception):
    """Erreur à retenter. `attente` : délai imposé par le serveur (Retry-After)."""

    def __init__(self, message: str, attente: float | None = None):
        super().__init__(message)
        self.attente = attente


@dataclass
class Resultat:
    statut: str  # "telechargee" | "304" | "presente" | "refusee" | "erreur"
    url: str
    octets: int = 0
    chemin: Path | None = None
    etag: str | None = None
    sha256: str | None = None
    analyse: dict | None = None
    raison: str = ""
    tentatives: int = 1


# ================================================== pièce 1 : écrire un flux
async def _iterer(morceaux):
    """Accepte un itérable synchrone OU asynchrone d'octets."""
    if hasattr(morceaux, "__aiter__"):
        async for m in morceaux:
            yield m
    else:
        for m in morceaux:
            yield m


async def ecrire_par_blocs(morceaux, destination, taille_max):
    """Écrit le flux sur disque, renvoie (sha256_hex, nb_octets).

    - jamais le fichier entier en mémoire ;
    - écriture dans `<destination>.part` puis renommage atomique ;
    - taille dépassée ou exception : fichier partiel supprimé.
    """
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporaire = destination.with_name(destination.name + ".part")
    empreinte = hashlib.sha256()
    total = 0
    try:
        with open(temporaire, "wb") as f:
            async for morceau in _iterer(morceaux):
                total += len(morceau)
                if total > taille_max:
                    raise TailleMaximaleDepasseeError(f"plus de {taille_max} octets reçus")
                f.write(morceau)
                empreinte.update(morceau)
        os.replace(temporaire, destination)
    except BaseException:  # y compris CancelledError : on ne laisse pas de .part
        temporaire.unlink(missing_ok=True)
        raise
    return empreinte.hexdigest(), total


# ========================================== pièce 2 : accepter la réponse ?
def reponse_acceptable(en_tetes, taille_max):
    """Contrôle AVANT écriture. Renvoie (True, "") ou (False, raison).

    Content-Length absent : on accepte ; c'est ecrire_par_blocs qui
    contrôle la taille réelle pendant la réception.
    """
    h = {str(k).lower(): str(v) for k, v in dict(en_tetes).items()}
    type_mime = h.get("content-type", "").split(";")[0].strip().lower()
    if not type_mime.startswith("image/"):
        return False, f"Content-Type non image : {type_mime or 'absent'}"
    longueur = h.get("content-length")
    if longueur is not None:
        try:
            if int(longueur) > taille_max:
                return False, f"Content-Length {longueur} > {taille_max}"
        except ValueError:
            return False, f"Content-Length invalide : {longueur!r}"
    return True, ""


def verifier_image(chemin):
    """APRÈS écriture : Pillow confirme que c'est bien une image."""
    try:
        with Image.open(chemin) as img:
            img.verify()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError,
            Image.DecompressionBombError) as e:
        raise ImageRefuseeError(f"fichier non lisible comme image : {e}") from e


# ============================================== pièce 3 : phash + EXIF
def analyser_image(chemin):
    """Dictionnaire prêt pour la base (colonnes de photos).

    phash : imagehash.phash renvoie un ImageHash ; str() donne 16 caractères
    hexadécimaux (64 bits), stockés tels quels dans la colonne texte.
    EXIF : extraire_exif renvoie latitude / longitude / jeton (le jeton vaut ""
    s'il est absent : on stocke alors NULL, jamais une chaîne vide).
    """
    verifier_image(chemin)
    with Image.open(chemin) as img:  # verify() rend l'image inutilisable : on rouvre
        empreinte = str(imagehash.phash(img))
    exif = extraire_exif(chemin) or {}
    jeton_brut = exif.get("jeton") or ""
    jeton = normaliser_jeton(jeton_brut) if jeton_brut else ""
    return {
        "phash": empreinte,
        "exif_appareil": exif.get("appareil"),
        "exif_date": exif.get("date"),
        "exif_gps_lat": exif.get("latitude"),
        "exif_gps_lon": exif.get("longitude"),
        "jeton_exif": jeton or None,
    }


# ======================================================== pièce 4 : la base
def lire_photos_a_traiter(conn):
    """Photos à (re)vérifier."""
    cur = conn.execute(
        "SELECT id, annonce, url, etag, chemin_local FROM photos WHERE url IS NOT NULL"
    )
    colonnes = [c[0] for c in cur.description]
    return [dict(zip(colonnes, ligne)) for ligne in cur.fetchall()]


def etag_utilisable(photo):
    """If-None-Match seulement si le fichier est encore sur le disque :
    sinon un 304 nous laisserait sans image (fichier purgé)."""
    chemin = photo.get("chemin_local")
    if photo.get("etag") and chemin and Path(chemin).exists():
        return photo["etag"]
    return None


def enregistrer_photo(conn, photo_id, url, chemin_local, etag, sha256, analyse, jour=None):
    """Met à jour photos et écrit le jeton EXIF dans controles (sans doublon)."""
    jour = jour or date.today().isoformat()  # YYYY-MM-DD
    conn.execute(
        """UPDATE photos SET chemin_local=?, etag=?, sha256=?, phash=?,
               exif_appareil=?, exif_date=?, exif_gps_lat=?, exif_gps_lon=?,
               jeton_exif=? WHERE id=?""",
        (str(chemin_local), etag, sha256, analyse["phash"],
         analyse["exif_appareil"], analyse["exif_date"],
         analyse["exif_gps_lat"], analyse["exif_gps_lon"],
         analyse["jeton_exif"], photo_id),
    )
    if analyse["jeton_exif"]:  # controles.jeton est NOT NULL : pas de jeton vide
        # UNIQUE(chemin, jour, source) : la 2e exécution du jour met à jour, sans doublon
        conn.execute(
            """INSERT INTO controles (chemin, jeton, jour, source)
               VALUES (?, ?, ?, 'exif')
               ON CONFLICT(chemin, jour, source) DO UPDATE SET jeton=excluded.jeton""",
            (url, analyse["jeton_exif"], jour),
        )
    conn.commit()


# ================================================= pièce 5 : le cœur
class PausesParSource:
    """Politesse partagée par toutes les tâches d'une même source.

    - crawl-delay : on mémorise l'heure du dernier départ par source ; un verrou
      garantit UNE requête par délai, même avec plusieurs tâches en parallèle ;
    - 429/503 : `suspendre` met la source entière en pause, pas seulement la
      tâche qui a reçu l'erreur.
    """

    def __init__(self):
        self._verrous: dict[str, asyncio.Lock] = {}
        self._dernier: dict[str, float] = {}
        self._pas_avant: dict[str, float] = {}

    async def attendre_son_tour(self, source, delai):
        verrou = self._verrous.setdefault(source, asyncio.Lock())
        async with verrou:
            cible = max(self._dernier.get(source, 0.0) + (delai or 0),
                        self._pas_avant.get(source, 0.0))
            attente = cible - time.monotonic()
            if attente > 0:
                await asyncio.sleep(attente)
            self._dernier[source] = time.monotonic()

    def suspendre(self, source, secondes):
        fin = time.monotonic() + secondes
        self._pas_avant[source] = max(self._pas_avant.get(source, 0.0), fin)


def _lire_retry_after(valeur):
    """Retry-After : secondes ou date HTTP. None si absent/illisible."""
    if not valeur:
        return None
    try:
        return max(0.0, float(valeur))
    except ValueError:
        pass
    try:
        cible = parsedate_to_datetime(valeur)
        if cible.tzinfo is None:
            cible = cible.replace(tzinfo=timezone.utc)
        return max(0.0, (cible - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        return None


def _delai_croissant(essai):
    return min(DELAI_MAX, DELAI_BASE * 2 ** (essai - 1)) + random.uniform(0, DELAI_BASE / 2)


async def _obtenir_config(collecteur, url):
    """collecteur.obtenir_config_async(url) : dictionnaire (user_agent, crawl_delay,
    semaphore). Gère les deux cas : méthode synchrone (lancée dans un thread, car
    elle peut lire robots.txt) ou coroutine."""
    methode = collecteur.obtenir_config_async
    if inspect.iscoroutinefunction(methode):
        return await methode(url)
    config = await asyncio.to_thread(methode, url)
    return await config if inspect.isawaitable(config) else config


def _journaliser(collecteur, source, url, statut, octets, duree_ms):
    try:
        collecteur.enregistrer_requete(source, url, statut, octets, duree_ms)
    except Exception:  # le journal ne doit jamais faire échouer un téléchargement
        log.exception("enregistrer_requete a échoué pour %s", url)


async def _une_tentative(client, collecteur, config, source, pauses, url, etag, dossier, taille_max):
    en_tetes = {}
    if config.get("user_agent"):
        en_tetes["User-Agent"] = config["user_agent"]
    if etag:
        en_tetes["If-None-Match"] = etag

    statut, octets, debut = 0, 0, None
    try:
        async with (config.get("semaphore") or contextlib.nullcontext()):
            # APRÈS avoir obtenu une place : sinon des tâches déjà « autorisées »
            # attendent le sémaphore puis partent ensemble, sans respecter le délai.
            await pauses.attendre_son_tour(source, config.get("crawl_delay"))
            debut = time.monotonic()
            try:
                async with client.stream("GET", url, headers=en_tetes) as rep:
                    statut = rep.status_code
                    if statut == 304:
                        return Resultat("304", url, etag=etag)
                    if statut in (429, 503):
                        ra = _lire_retry_after(rep.headers.get("retry-after"))
                        attente = ra if ra is not None else ATTENTE_DEFAUT
                        if attente > RETRY_AFTER_MAX:
                            return Resultat("erreur", url, raison=(
                                f"Retry-After trop long ({attente:.0f} s) : "
                                "abandon pour cette exécution"))
                        raise _ErreurTemporaire(f"HTTP {statut}", attente)
                    if statut in STATUTS_TEMPORAIRES:  # 502, 504
                        raise _ErreurTemporaire(f"HTTP {statut}")
                    if statut != 200:  # 403, 404, autres : définitif
                        return Resultat("erreur", url, raison=f"définitif : HTTP {statut}")

                    ok, raison = reponse_acceptable(rep.headers, taille_max)
                    if not ok:
                        return Resultat("refusee", url, raison=raison)

                    type_mime = rep.headers.get("content-type", "").split(";")[0].strip().lower()
                    nom = hashlib.sha1(url.encode()).hexdigest()[:20] + EXTENSIONS.get(type_mime, ".img")
                    destination = Path(dossier) / nom
                    try:
                        sha256, octets = await ecrire_par_blocs(
                            rep.aiter_bytes(), destination, taille_max)
                    except TailleMaximaleDepasseeError as e:
                        return Resultat("refusee", url, raison=str(e))
                    return Resultat(
                        "telechargee", url, octets=octets, chemin=destination,
                        etag=rep.headers.get("etag"), sha256=sha256)
            except (httpx2.TransportError, asyncio.TimeoutError) as e:
                # délai dépassé, connexion refusée/coupée, protocole : temporaire
                raise _ErreurTemporaire(f"{type(e).__name__}: {e}") from e
    finally:
        if debut is not None:  # annulée avant l'envoi : rien à journaliser
            _journaliser(collecteur, source, url, statut, octets,
                         (time.monotonic() - debut) * 1000)


async def telecharger_image(client, collecteur, url, etag, *, dossier,
                            taille_max=TAILLE_MAX_DEFAUT, nb_essais=NB_ESSAIS_MAX, pauses=None):
    """Télécharge une image. Ne lève jamais pour une erreur « normale » :
    renvoie un Resultat (statut telechargee / 304 / refusee / erreur).

    Temporaire (on retente, 4 essais max) :
        délai dépassé, connexion coupée, 502, 504 -> délai 2, 4, 8 s (+ gigue) ;
        429, 503 -> on attend exactement Retry-After (5 s s'il est absent) et
        toute la source est mise en pause ; si Retry-After dépasse 120 s,
        on abandonne cette image pour cette exécution.
    Définitif (on journalise et on passe) :
        403, 404 et autres statuts, type non image, trop gros, fichier illisible,
        interdit par robots.txt.
    """
    pauses = pauses or PausesParSource()
    try:
        config = await _obtenir_config(collecteur, url)
    except AccesInterditRobotsError as e:
        return Resultat("refusee", url, raison=f"interdit par robots.txt : {e}")
    source = config.get("source") or urlparse(url).netloc

    resultat = None
    for essai in range(1, nb_essais + 1):
        try:
            resultat = await _une_tentative(
                client, collecteur, config, source, pauses, url, etag, dossier, taille_max)
            resultat.tentatives = essai
            break
        except _ErreurTemporaire as e:
            if essai == nb_essais:
                return Resultat("erreur", url, tentatives=essai,
                                raison=f"abandon après {essai} essais : {e}")
            if e.attente is not None:
                pauses.suspendre(source, e.attente)  # la prochaine tentative attendra son tour
                log.warning("%s : %s, source en pause %.1f s", url, e, e.attente)
            else:
                attente = _delai_croissant(essai)
                log.warning("%s : %s, nouvel essai dans %.1f s", url, e, attente)
                await asyncio.sleep(attente)

    if resultat.statut == "telechargee":
        try:
            resultat.analyse = await asyncio.to_thread(analyser_image, resultat.chemin)
        except ImageRefuseeError as e:  # « image/jpeg » annoncé pour du texte
            resultat.chemin.unlink(missing_ok=True)
            return Resultat("refusee", url, raison=str(e), tentatives=resultat.tentatives)
    return resultat


# ============================================ pièce 6 : tout orchestrer
def _bilan(resultats):
    return {
        "total": len(resultats),
        "telechargees": sum(r.statut == "telechargee" for r in resultats),
        "nb_304": sum(r.statut == "304" for r in resultats),
        "deja_presentes": sum(r.statut == "presente" for r in resultats),
        "refusees": sum(r.statut == "refusee" for r in resultats),
        "erreurs": sum(r.statut == "erreur" for r in resultats),
        "octets": sum(r.octets for r in resultats),
    }


async def telecharger_toutes(conn, client, collecteur, dossier, taille_max=TAILLE_MAX_DEFAUT):
    """Flux A : toutes les photos en parallèle, une erreur n'arrête jamais les autres."""
    photos = lire_photos_a_traiter(conn)
    pauses = PausesParSource()

    async def traiter(photo):
        try:
            res = await telecharger_image(
                client, collecteur, photo["url"], etag_utilisable(photo),
                dossier=dossier, taille_max=taille_max, pauses=pauses)
            if res.statut == "telechargee":
                enregistrer_photo(conn, photo["id"], photo["url"], res.chemin, res.etag, res.sha256, res.analyse)
            return res
        except Exception as e:  # filet de sécurité : jamais d'exception vers gather
            log.exception("échec inattendu pour %s", photo["url"])
            return Resultat("erreur", photo["url"], raison=f"{type(e).__name__}: {e}")

    resultats = await asyncio.gather(*(traiter(p) for p in photos))
    return _bilan(resultats)


# ================================================== pièce 7 : Commons
_RE_PUBLIC = re.compile(r"^(public domain|cc0( 1\.0)?|cc[- ]zero|pd(-[a-z0-9-]+)?)$")
_RE_CC_BY = re.compile(r"^cc[- ]by([- ]sa)?[- ]\d(\.\d)?( [a-z]{2,3})?$")


def licence_autorisee(texte):
    """Règle stricte : domaine public, CC0, CC BY, CC BY-SA (avec version).

    On ne teste JAMAIS startswith("CC BY") : cela accepterait CC BY-NC et
    CC BY-ND. Ici « by » doit être suivi, au plus, de « -sa », puis de la
    version. GFDL, texte vide ou inconnu : refusé.
    """
    if not texte:
        return False
    t = re.sub(r"\s+", " ", texte.strip().lower())
    return bool(_RE_PUBLIC.match(t) or _RE_CC_BY.match(t))


def _nettoyer_html(valeur):
    if not valeur:
        return ""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", valeur))).strip()


def mention_de_credit(infos):
    """« Photo : <auteur> | <licence> | <page de description> »"""
    auteur = _nettoyer_html(infos.get("auteur")) or "Auteur inconnu"
    licence = infos.get("licence") or "licence inconnue"
    return f"Photo : {auteur} | {licence} | {infos.get('url_description', '')}".strip()


def _ville(categorie):
    return categorie.split(":", 1)[-1].strip()


def _extraire_infos(page, categorie):
    ii = (page.get("imageinfo") or [None])[0]
    if not ii:
        return None
    ext = ii.get("extmetadata") or {}

    def val(cle):
        return (ext.get(cle) or {}).get("value")

    infos = {
        "ville": _ville(categorie),
        "titre_fichier": page.get("title"),
        "url_miniature": ii.get("thumburl") or ii.get("url"),
        "url_description": ii.get("descriptionurl"),
        "sha1_distant": ii.get("sha1"),  # SHA-1 de l'ORIGINAL, pas de la miniature
        "licence": val("LicenseShortName"),
        "auteur": _nettoyer_html(val("Artist")) or None,
    }
    infos["mention_credit"] = mention_de_credit(infos)
    return infos


async def _lister_categorie(collecteur, categorie):
    """Tous les fichiers d'une catégorie, en suivant le bloc `continue`.
    Dédoublonnage par pageid : une page peut revenir dans plusieurs lots."""
    base = {
        "action": "query", "format": "json", "formatversion": "2",
        "generator": "categorymembers", "gcmtitle": categorie,
        "gcmtype": "file", "gcmlimit": "50",
        "prop": "imageinfo", "iiprop": "url|sha1|extmetadata",
        "iiurlwidth": "800",
    }
    params, pages, vus = dict(base), [], set()
    for _ in range(500):  # garde-fou contre une boucle infinie
        rep = await asyncio.to_thread(collecteur.get, URL_API_COMMONS, params=params)
        donnees = rep.json() if hasattr(rep, "json") else rep
        for page in (donnees.get("query") or {}).get("pages", []):
            cle = page.get("pageid", page.get("title"))
            if cle not in vus:
                vus.add(cle)
                pages.append(page)
        if "continue" not in donnees:
            break
        params = {**base, **donnees["continue"]}
    return pages


def _enregistrer_wikimedia(conn, infos, res):
    conn.execute(
        """INSERT INTO wikimedia_images
               (ville, titre_fichier, url_miniature, url_description, chemin_local,
                sha1_distant, sha256_local, auteur, licence, mention_credit, date_collecte)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(titre_fichier) DO UPDATE SET
               ville=excluded.ville, url_miniature=excluded.url_miniature,
               url_description=excluded.url_description, chemin_local=excluded.chemin_local,
               sha1_distant=excluded.sha1_distant, sha256_local=excluded.sha256_local,
               auteur=excluded.auteur, licence=excluded.licence,
               mention_credit=excluded.mention_credit, date_collecte=excluded.date_collecte""",
        (infos["ville"], infos["titre_fichier"], infos["url_miniature"],
         infos["url_description"], str(res.chemin), infos["sha1_distant"], res.sha256,
         infos["auteur"], infos["licence"], infos["mention_credit"],
         datetime.now(timezone.utc).isoformat(timespec="seconds")),
    )
    conn.commit()


async def collecter_commons(conn, client, collecteur, dossier,
                            categories=CATEGORIES_COMMONS, taille_max=TAILLE_MAX_DEFAUT):
    """Flux B. Deux phases SÉQUENTIELLES, donc jamais de JSON et de miniatures
    en même temps sur Commons (limite de 3 requêtes simultanées) :
      1. métadonnées JSON via collecteur.get (dans un thread) ;
      2. miniatures via telecharger_image.
    wikimedia_images n'a pas de colonne etag : pas de If-None-Match ici ; une
    miniature déjà en base ET présente sur le disque n'est pas retéléchargée."""
    a_telecharger, licences_refusees = [], 0
    for categorie in categories:
        for page in await _lister_categorie(collecteur, categorie):
            infos = _extraire_infos(page, categorie)
            if not infos or not infos["url_miniature"] or not infos["url_description"]:
                continue
            if not licence_autorisee(infos["licence"]):
                licences_refusees += 1
                log.info("licence refusée (%s) : %s", infos["licence"], infos["titre_fichier"])
                continue
            a_telecharger.append(infos)

    pauses = PausesParSource()

    async def traiter(infos):
        try:
            ligne = conn.execute(
                "SELECT chemin_local FROM wikimedia_images WHERE titre_fichier=?",
                (infos["titre_fichier"],)).fetchone()
            if ligne and ligne[0] and Path(ligne[0]).exists():
                return Resultat("presente", infos["url_miniature"])
            res = await telecharger_image(
                client, collecteur, infos["url_miniature"], None,
                dossier=dossier, taille_max=taille_max, pauses=pauses)
            if res.statut == "telechargee":
                _enregistrer_wikimedia(conn, infos, res)
            return res
        except Exception as e:
            log.exception("échec inattendu pour %s", infos["url_miniature"])
            return Resultat("erreur", infos["url_miniature"], raison=f"{type(e).__name__}: {e}")

    resultats = await asyncio.gather(*(traiter(i) for i in a_telecharger))
    bilan = _bilan(resultats)
    bilan["licences_refusees"] = licences_refusees
    return bilan

# ============================================================ point d'entrée
async def principal(dossier="donnees/images"):
    """Lance les flux A puis B avec la base et le collecteur du projet."""
    collecteur = CollecteurResponsable()
    # robots.txt lu une seule fois, AVANT de lancer les tâches en parallèle
    await asyncio.to_thread(collecteur.charger_robots_wouri)
    with contextlib.closing(sqlite3.connect(collecteur.db_path)) as conn:
        async with httpx2.AsyncClient(timeout=30) as client:
            a = await telecharger_toutes(conn, client, collecteur, Path(dossier) / "annonces")
            log.info("Flux A (photos) : %s", a)
            b = await collecter_commons(conn, client, collecteur, Path(dossier) / "commons")
            log.info("Flux B (Commons) : %s", b)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    asyncio.run(principal())