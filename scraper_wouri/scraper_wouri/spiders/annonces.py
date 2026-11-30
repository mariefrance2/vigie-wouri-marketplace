"""Spider de la Mission 2 : parcourt la place de marché Wouri.

Chemin suivi :
  /annonces/?page=N  ->  chaque fiche /annonce/<slug>  ->  /api/annonces/<id>/photos
  /partenaires/      ->  chaque page /partenaire/<slug>

Le spider ne fait que lire et produire des dictionnaires ; la validation et
l'écriture en base sont faites par les pipelines (pipelines.py).
"""
import json
import os
import re
from datetime import date
from urllib.parse import urlparse

import scrapy

RE_SRCSET = re.compile(r"(\S+)\s+(\d+)w")
BASE_URL = os.getenv("WOURI_BASE_URL", "http://127.0.0.1:8000")


def parse_srcset(srcset, src=None):
    """'/a-400.jpg 400w, /a-800.jpg 800w' -> [('/a-400.jpg', 400), ('/a-800.jpg', 800)].

    Sans srcset, on garde l'attribut src avec une largeur 0 (inconnue).
    """
    if srcset:
        trouves = [(u, int(w)) for u, w in RE_SRCSET.findall(srcset)]
        if trouves:
            return trouves
    return [(src, 0)] if src else []


def chemin_de(url):
    """http://host/annonces/?page=2 -> /annonces/?page=2 (le jeton dépend de ce chemin)."""
    p = urlparse(url)
    return p.path + (f"?{p.query}" if p.query else "")


def nombre(texte):
    """'Prix : 15 000 FCFA' -> 15000 (None si aucun chiffre)."""
    chiffres = re.sub(r"\D", "", texte or "")
    return int(chiffres) if chiffres else None


class AnnoncesSpider(scrapy.Spider):
    name = "annonces"
    allowed_domains = ["127.0.0.1", "localhost"]

    async def start(self):
        yield scrapy.Request(f"{BASE_URL}/annonces/", callback=self.parse_liste)
        yield scrapy.Request(f"{BASE_URL}/partenaires/", callback=self.parse_partenaires)

    # ------------------------------------------------------------ jeton de contrôle
    def jeton_html(self, response):
        """Le site met un <meta name="wouri-controle"> sur chaque page HTML."""
        jeton = response.css('meta[name="wouri-controle"]::attr(content)').get()
        if jeton:
            yield {"_type": "controle", "chemin": chemin_de(response.url), "jeton": jeton,
                   "jour": date.today().isoformat(), "source": "html"}

    # ------------------------------------------------------------ pages de liste
    def parse_liste(self, response):
        yield from self.jeton_html(response)
        for href in response.css("li.carte h2 a::attr(href)").getall():
            yield response.follow(href, callback=self.parse_annonce)
        suivante = response.css("a[rel=next]::attr(href)").get()
        if suivante:
            yield response.follow(suivante, callback=self.parse_liste)

    # ------------------------------------------------------------ fiche d'une annonce
    def lire_jsonld(self, response):
        brut = response.css('script[type="application/ld+json"]::text').get()
        try:
            return json.loads(brut) if brut else {}
        except ValueError:
            self.logger.warning("JSON-LD illisible : %s", response.url)
            return {}

    def parse_annonce(self, response):
        yield from self.jeton_html(response)
        ld = self.lire_jsonld(response)
        offre = ld.get("offers") or {}

        id_annonce = response.css("article.annonce::attr(data-id)").get() or ld.get("sku")
        prix_html = nombre(response.css("p.prix::text").get())
        prix_ld = offre.get("price")
        prix = prix_ld if prix_ld is not None else prix_html
        if prix_ld is not None and prix_html is not None and prix_ld != prix_html:
            self.logger.warning("%s : prix JSON-LD (%s) != prix HTML (%s)", id_annonce, prix_ld, prix_html)
            self.crawler.stats.inc_value("annonces/prix_jsonld_different_html")

        lien_vendeur = response.css("p.vendeur a::attr(href)").get() or ""
        etat_html = (response.css("p.etat::text").get() or "").replace("État :", "").strip()
        isbn_html = response.xpath('//table[@class="details"]//th[normalize-space()="ISBN"]/following-sibling::td/text()').get()

        annonce = {
            "_type": "annonce",
            "id": id_annonce,
            "titre": ld.get("name") or response.css("h1::text").get(),
            "isbn": ld.get("isbn") or isbn_html,
            "partenaire": lien_vendeur.rstrip("/").rsplit("/", 1)[-1] or None,
            "prix_saisi": prix,
            "etat": offre.get("itemCondition") or etat_html or None,
            "description": (response.css("p.description::text").get() or "").strip() or None,
            "url": response.url,
        }
        photos = parse_srcset(response.css("img.photo-principale::attr(srcset)").get(),
                              response.css("img.photo-principale::attr(src)").get())
        photos = [{"url": response.urljoin(u), "largeur": w} for u, w in photos]

        if not id_annonce:      # impossible d'appeler l'API : on laisse le pipeline rejeter
            annonce["photos"] = photos
            yield annonce
            return
        # Les autres photos sont chargées par JavaScript : on rejoue la requête de l'API.
        yield scrapy.Request(response.urljoin(f"/api/annonces/{id_annonce}/photos"),
                             callback=self.parse_api_photos, errback=self.erreur_api_photos,
                             cb_kwargs={"annonce": annonce, "photos": photos})

    # ------------------------------------------------------------ API des photos
    def parse_api_photos(self, response, annonce, photos):
        try:
            donnees = json.loads(response.text)
        except ValueError:
            self.logger.warning("Réponse API illisible : %s", response.url)
            donnees = {}
        for p in donnees.get("photos", []):
            for u, w in parse_srcset(p.get("srcset"), p.get("src")):
                photos.append({"url": response.urljoin(u), "largeur": w})
        annonce["photos"] = list({(p["url"]): p for p in photos}.values())   # sans doublons
        yield annonce
        if donnees.get("controle"):
            yield {"_type": "controle", "chemin": chemin_de(response.url), "jeton": donnees["controle"],
                   "jour": date.today().isoformat(), "source": "api"}

    def erreur_api_photos(self, failure):
        """Si l'API échoue, on garde l'annonce avec les photos déjà connues."""
        kw = failure.request.cb_kwargs
        self.logger.warning("API photos en échec pour %s : %s", kw["annonce"].get("id"), failure.value)
        annonce = kw["annonce"]
        annonce["photos"] = kw["photos"]
        yield annonce

    # ------------------------------------------------------------ partenaires
    def parse_partenaires(self, response):
        yield from self.jeton_html(response)
        for href in response.css("ul.partenaires a::attr(href)").getall():
            yield response.follow(href, callback=self.parse_partenaire)

    def parse_partenaire(self, response):
        yield from self.jeton_html(response)
        adresse = response.css("p.adresse::text").get() or ""
        yield {
            "_type": "partenaire",
            "slug": urlparse(response.url).path.rstrip("/").rsplit("/", 1)[-1],
            "nom": (response.css("section.partenaire h1::text").get() or "").strip(),
            "ville": adresse.rsplit(",", 1)[-1].strip() or None,
            "url": response.url,
        }
