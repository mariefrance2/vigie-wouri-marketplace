"""Pipelines de la Mission 2.

1. ValidationPipeline : valide chaque dictionnaire avec Pydantic ; un rejet est journalisé
   (fichier JSONL + log) et abandonné avec DropItem, sans interrompre le crawl.
2. SqlitePipeline : écrit en base avec des « upserts » (INSERT ... ON CONFLICT DO UPDATE).
   Deux exécutions le même jour ne créent donc aucun doublon.
"""
import json
import logging
from datetime import date, datetime

from pydantic import ValidationError
from scrapy.exceptions import DropItem

from .db import connexion
from .items import MODELES

logger = logging.getLogger(__name__)


class ValidationPipeline:
    def __init__(self, stats, chemin_rejets):
        self.stats = stats
        self.chemin_rejets = chemin_rejets

    @classmethod
    def from_crawler(cls, crawler):
        return cls(crawler.stats, crawler.settings.get("REJETS_PATH"))

    def process_item(self, item):
        brut = dict(item)
        type_item = brut.pop("_type")
        try:
            obj = MODELES[type_item].model_validate(brut)
        except ValidationError as e:
            erreurs = [f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()]
            self._journaliser(type_item, brut, erreurs)
            self.stats.inc_value(f"validation/rejets_{type_item}")
            raise DropItem(f"{type_item} rejeté : {erreurs}")
        self.stats.inc_value(f"validation/valides_{type_item}")
        donnees = obj.model_dump()
        donnees["_type"] = type_item
        return donnees

    def _journaliser(self, type_item, brut, erreurs):
        logger.warning("Rejet %s %s : %s", type_item, brut.get("id") or brut.get("slug") or "", erreurs)
        if not self.chemin_rejets:
            return
        import os
        os.makedirs(os.path.dirname(self.chemin_rejets), exist_ok=True)
        ligne = {"date": datetime.now().isoformat(timespec="seconds"), "type": type_item,
                 "erreurs": erreurs, "donnees": brut}
        with open(self.chemin_rejets, "a", encoding="utf-8") as f:
            f.write(json.dumps(ligne, ensure_ascii=False, default=str) + "\n")


SQL_ANNONCE = """
INSERT INTO annonces (id, titre, isbn, partenaire, prix_saisi, etat, description, url, date_collecte, active)
VALUES (:id, :titre, :isbn, :partenaire, :prix_saisi, :etat, :description, :url, :date_collecte, 1)
ON CONFLICT(id) DO UPDATE SET
    titre=excluded.titre, isbn=excluded.isbn, partenaire=excluded.partenaire,
    prix_saisi=excluded.prix_saisi, etat=excluded.etat, description=excluded.description,
    url=excluded.url, date_collecte=excluded.date_collecte, active=1
"""
SQL_PHOTO = """
INSERT INTO photos (annonce, url, largeur) VALUES (?, ?, ?)
ON CONFLICT(annonce, url) DO UPDATE SET largeur=excluded.largeur
"""
SQL_PARTENAIRE = """
INSERT INTO partenaires (slug, nom, ville, url, date_collecte)
VALUES (:slug, :nom, :ville, :url, :date_collecte)
ON CONFLICT(slug) DO UPDATE SET
    nom=excluded.nom, ville=excluded.ville, url=excluded.url, date_collecte=excluded.date_collecte
"""
SQL_CONTROLE = """
INSERT INTO controles (chemin, jeton, jour, source) VALUES (:chemin, :jeton, :jour, :source)
ON CONFLICT(chemin, jour, source) DO UPDATE SET jeton=excluded.jeton
"""


class SqlitePipeline:
    def __init__(self, chemin_base=None):
        self.chemin_base = chemin_base
        self.con = None
        self.vues = set()      # identifiants d'annonces vus pendant ce crawl

    @classmethod
    def from_crawler(cls, crawler):
        return cls(crawler.settings.get("VIGIE_DB"))

    def open_spider(self):
        self.con = connexion(self.chemin_base)

    def process_item(self, item):
        jour = date.today().isoformat()
        type_item = item["_type"]
        if type_item == "annonce":
            self.con.execute(SQL_ANNONCE, {**item, "date_collecte": jour})
            for p in item["photos"]:
                self.con.execute(SQL_PHOTO, (item["id"], p["url"], p["largeur"]))
            self.vues.add(item["id"])
        elif type_item == "partenaire":
            self.con.execute(SQL_PARTENAIRE, {**item, "date_collecte": jour})
        elif type_item == "controle":
            self.con.execute(SQL_CONTROLE, item)
        self.con.commit()
        return item

    def close_spider(self):
        """Annonces absentes du site = retirées (active = 0), utile pour la purge du volet ASI.

        On ne le fait que si le crawl a vu au moins une annonce, pour qu'une panne
        du site ne marque pas tout le catalogue comme retiré.
        """
        if self.vues:
            self.con.execute("UPDATE annonces SET active = 0")
            self.con.executemany("UPDATE annonces SET active = 1 WHERE id = ?", [(i,) for i in self.vues])
            self.con.commit()
        self.con.close()
