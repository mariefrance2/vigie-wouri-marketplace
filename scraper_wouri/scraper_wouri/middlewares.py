"""Middlewares de téléchargement : politesse (429/503) et journal des requêtes.

Ordre d'exécution de process_response : numéro le plus ÉLEVÉ en premier.
  JournalRequetesMiddleware (580) voit donc la réponse avant PolitesseMiddleware (560),
  qui voit elle-même la réponse avant le RetryMiddleware de Scrapy (550).
"""
import logging
import time
from datetime import datetime

from .db import connexion

logger = logging.getLogger(__name__)


class JournalRequetesMiddleware:
    """Enregistre chaque requête dans la table requetes(source, url, statut, octets, duree_ms, date)."""

    def __init__(self, chemin_base=None, source="wouri"):
        self.con = connexion(chemin_base)
        self.source = source

    @classmethod
    def from_crawler(cls, crawler):
        return cls(crawler.settings.get("VIGIE_DB"))

    def _ecrire(self, url, statut, octets, duree_ms):
        self.con.execute(
            "INSERT INTO requetes (source, url, statut, octets, duree_ms, date) VALUES (?,?,?,?,?,?)",
            (self.source, url, statut, octets, duree_ms, datetime.now().isoformat(timespec="seconds")))
        self.con.commit()

    def process_response(self, request, response):
        duree = request.meta.get("download_latency", 0) * 1000
        self._ecrire(request.url, response.status, len(response.body), round(duree, 1))
        return response

    def process_exception(self, request, exception):
        self._ecrire(request.url, 0, 0, 0)       # statut 0 = pas de réponse (erreur réseau)
        return None


class PolitesseMiddleware:
    """Réponse 429 ou 503 : on attend le délai Retry-After (5 s au minimum s'il est absent), puis on réessaie.

    Simplification assumée : time.sleep() bloque tout le crawl, ce qui est acceptable ici
    (un seul site, une requête à la fois). Le module commun (collecteur_http.py) fait la
    même chose de façon asynchrone.
    """

    def __init__(self, essais_max=3, attente_defaut=5.0):
        self.essais_max = essais_max
        self.attente_defaut = attente_defaut

    @classmethod
    def from_crawler(cls, crawler):
        return cls(crawler.settings.getint("POLITESSE_ESSAIS_MAX", 3),
                   crawler.settings.getfloat("POLITESSE_ATTENTE_DEFAUT", 5.0))

    def attente(self, response):
        brut = response.headers.get("Retry-After")
        if brut:
            try:
                return max(float(brut.decode()), 0.0)
            except ValueError:
                pass
        return self.attente_defaut

    def process_response(self, request, response):
        if response.status not in (429, 503):
            return response
        essais = request.meta.get("politesse_essais", 0)
        if essais >= self.essais_max:
            logger.error("Abandon après %d essais : %s", essais, request.url)
            return response
        pause = self.attente(response)
        logger.info("%s sur %s : pause de %.1f s", response.status, request.url, pause)
        time.sleep(pause)
        nouvelle = request.replace(dont_filter=True)
        nouvelle.meta["politesse_essais"] = essais + 1
        return nouvelle
