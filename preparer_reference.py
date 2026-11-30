"""Prépare donnees/reference.csv (Membre 4).

Avant de lancer, dans le terminal PowerShell :
    $env:WOURI_CONTACT = "ton-courriel"        # adresse de contact mise dans le User-Agent

Étape 1 : python preparer_reference.py
    Parcourt le site par HTTP (poliment : 1 requête par seconde, User-Agent VigieWouri,
    robots.txt respecté) et écrit donnees/reference_brouillon.csv avec une quarantaine
    d'annonces. Le script remplit annonce_id, url et prix_saisi.
    TOI, tu remplis à la main, en regardant la photo : prix_affiche_reel et bandeau_promo.

Étape 2 : python preparer_reference.py --finaliser
    Lit le brouillon, calcule statut_attendu (conforme / ecart_prix) pour les lignes
    complétées et écrit donnees/reference.csv.
"""
import csv, json, os, re, sys, time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urljoin
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser

BASE = os.environ.get("WOURI_BASE", "http://127.0.0.1:8000")
GROUPE = os.environ.get("WOURI_GROUPE", "G06")              # code de ton groupe
CONTACT = os.environ.get("WOURI_CONTACT", "contact-a-renseigner")
USER_AGENT = f"VigieWouri/1.0 (+{GROUPE}; {CONTACT})"
DELAI = 1.1                                     # Crawl-delay du site = 1 seconde
NB_ECHANTILLON = 40
COLONNES = ["annonce_id", "url", "prix_saisi", "prix_affiche_reel", "bandeau_promo", "statut_attendu"]
BROUILLON = Path("donnees/reference_brouillon.csv")
FINAL = Path("donnees/reference.csv")

_dernier = 0.0
_robots = RobotFileParser()


def get(url, verifier=True):
    """Télécharge une page en respectant le délai, robots.txt et les erreurs 429."""
    global _dernier
    if verifier and not _robots.can_fetch(USER_AGENT, url):
        raise PermissionError(f"Interdit par robots.txt : {url}")
    for _ in range(5):
        attente = DELAI - (time.time() - _dernier)
        if attente > 0:
            time.sleep(attente)
        _dernier = time.time()
        try:
            with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=20) as r:
                return r.read().decode("utf-8")
        except HTTPError as e:
            if e.code == 429:
                time.sleep(float(e.headers.get("Retry-After", 5)))
                continue
            raise
    raise RuntimeError(f"Trop de 429 pour {url}")


def lister_fiches():
    """Parcourt les pages /annonces/?page=N et renvoie [(id, url_fiche)]."""
    fiches, page = [], 1
    while True:
        html = get(f"{BASE}/annonces/?page={page}")
        for m in re.finditer(r'<li class="carte" data-id="([^"]+)">.*?href="(/annonce/[^"]+)"', html, re.S):
            fiches.append((m.group(1), urljoin(BASE, m.group(2))))
        if 'rel="next"' not in html:
            return fiches
        page += 1


def lire_fiche(url):
    """Renvoie (prix_saisi, a_un_canvas_promo) depuis le JSON-LD de la fiche."""
    html = get(url)
    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    prix = int(json.loads(m.group(1))["offers"]["price"])
    return prix, 'class="bandeau"' in html


def choisir(lignes):
    """Toutes les annonces à bandeau canvas (max 10) + des annonces réparties sur tout le catalogue."""
    promos = [l for l in lignes if l["bandeau_promo"] == "1"][:10]
    autres = [l for l in lignes if l not in promos]
    pas = max(1, len(autres) // (NB_ECHANTILLON - len(promos)))
    choix = promos + autres[::pas][: NB_ECHANTILLON - len(promos)]
    return sorted(choix, key=lambda l: l["annonce_id"])


def preparer():
    _robots.parse(get(f"{BASE}/robots.txt", verifier=False).splitlines())
    fiches = lister_fiches()
    print(f"{len(fiches)} annonces trouvées. Lecture des fiches (≈ {int(len(fiches) * DELAI)} s)…")
    lignes = []
    for i, (aid, url) in enumerate(fiches, 1):
        prix, canvas = lire_fiche(url)
        lignes.append({"annonce_id": aid, "url": url, "prix_saisi": prix, "prix_affiche_reel": "",
                       "bandeau_promo": "1" if canvas else "", "statut_attendu": ""})
        if i % 20 == 0:
            print(f"  {i}/{len(fiches)}")
    choix = choisir(lignes)
    BROUILLON.parent.mkdir(exist_ok=True)
    with open(BROUILLON, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, COLONNES, delimiter=";")
        w.writeheader()
        w.writerows(choix)
    print(f"Brouillon écrit : {BROUILLON} ({len(choix)} lignes).")
    print("À toi : ouvre chaque URL, regarde la photo et remplis prix_affiche_reel et bandeau_promo (0 ou 1).")


def finaliser():
    with open(BROUILLON, newline="", encoding="utf-8") as f:
        lignes = list(csv.DictReader(f, delimiter=";"))
    pretes = []
    for l in lignes:
        if not l["prix_affiche_reel"].strip():
            continue
        l["bandeau_promo"] = l["bandeau_promo"].strip() or "0"
        l["statut_attendu"] = "conforme" if int(l["prix_affiche_reel"]) == int(l["prix_saisi"]) else "ecart_prix"
        pretes.append(l)
    with open(FINAL, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, COLONNES, delimiter=";")
        w.writeheader()
        w.writerows(pretes)
    ecarts = sum(1 for l in pretes if l["statut_attendu"] == "ecart_prix")
    print(f"{FINAL} écrit : {len(pretes)} annonces complétées ({ecarts} avec écart de prix).")
    if len(pretes) < 32:
        print(f"Attention : il en faut au moins 32, il t'en reste {32 - len(pretes)}.")


if __name__ == "__main__":
    finaliser() if "--finaliser" in sys.argv else preparer()
