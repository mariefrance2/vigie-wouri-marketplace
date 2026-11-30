"""Modèles Pydantic de la Mission 2 : ce qui sort du spider doit passer par ces modèles.

Le spider produit des dictionnaires « bruts ». Le pipeline de validation les confronte
à ces modèles : un dictionnaire invalide est rejeté (journalisé), il ne plante pas le crawl.
"""
import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

ETATS = {"neuf", "bon état", "usé"}


class PhotoModel(BaseModel):
    """Une variante de photo d'une annonce (une URL et sa largeur en pixels)."""
    url: str = Field(min_length=1)
    largeur: int = Field(ge=0)

    @field_validator("url")
    @classmethod
    def url_image(cls, v: str) -> str:
        if "/images/" not in v:
            raise ValueError("l'URL ne pointe pas vers /images/")
        return v


class AnnonceModel(BaseModel):
    """Une annonce complète, avec toutes ses photos (toutes tailles confondues)."""
    id: str = Field(pattern=r"^A\d{4,}$")
    titre: str = Field(min_length=1)
    isbn: str | None = None
    partenaire: str = Field(min_length=1)          # slug du partenaire
    prix_saisi: int = Field(gt=0)
    etat: str | None = None
    description: str | None = None
    url: str = Field(min_length=1)
    photos: list[PhotoModel] = Field(default_factory=list)

    @field_validator("isbn")
    @classmethod
    def isbn_valide(cls, v):
        if v is None or v == "":
            return None
        propre = re.sub(r"[\s-]", "", v)
        if not re.fullmatch(r"\d{13}|\d{9}[\dXx]", propre):
            raise ValueError(f"ISBN invalide : {v!r}")
        return propre

    @field_validator("etat")
    @classmethod
    def etat_connu(cls, v):
        if v is None or v == "":
            return None
        v = v.strip().lower()
        if v not in ETATS:
            raise ValueError(f"état inconnu : {v!r}")
        return v


class PartenaireModel(BaseModel):
    slug: str = Field(pattern=r"^[a-z0-9-]+$")
    nom: str = Field(min_length=1)
    ville: str | None = None
    url: str = Field(min_length=1)


class ControleModel(BaseModel):
    """Un jeton de contrôle rencontré (ici dans le HTML ou dans la réponse de l'API)."""
    chemin: str = Field(min_length=1)
    jeton: str = Field(pattern=r"^[0-9A-Fa-f]{6,64}$")
    jour: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    source: Literal["html", "exif", "visuel", "api"]


MODELES = {
    "annonce": AnnonceModel,
    "partenaire": PartenaireModel,
    "controle": ControleModel,
}
