import hashlib
import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from dotenv import load_dotenv
from playwright.sync_api import Page, sync_playwright

from collecteur_http import CollecteurResponsable

load_dotenv()


def calculer_sha256_fichier(chemin: Path) -> str:
    h = hashlib.sha256()
    with chemin.open("rb") as f:
        for bloc in iter(lambda: f.read(65536), b""):
            h.update(bloc)
    return h.hexdigest()


def parser_srcset(srcset_val: str, base_url: str) -> List[Tuple[str, int]]:
    resultats = []
    if not srcset_val:
        return resultats
    for morceau in srcset_val.split(","):
        morceau = morceau.strip()
        if not morceau:
            continue
        parties = morceau.split()
        url_img = urljoin(base_url, parties[0])
        largeur = 0
        if len(parties) > 1 and parties[1].endswith("w"):
            try:
                largeur = int(parties[1][:-1])
            except ValueError:
                largeur = 0
        resultats.append((url_img, largeur))
    return resultats


class GestionnairePlaywright:
    """Mission 3 : rendu dynamique, captures standardisees et API espace partenaire."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or os.getenv("DB_PATH", "donnees/vigie.db")
        self.base_url = os.getenv("WOURI_BASE_URL", "http://" + "127.0.0.1:8000").rstrip("/")
        self.login = os.getenv("WOURI_LOGIN", os.getenv("WOURI_GROUPE", "G06"))
        self.password = os.getenv("WOURI_PASSWORD", "vigie2026")
        self.dossier_captures = Path(os.getenv("DOSSIER_CAPTURES", "donnees/captures"))
        self.dossier_captures.mkdir(parents=True, exist_ok=True)
        self.collecteur = CollecteurResponsable(db_path=self.db_path)

    def _recuperer_annonces_a_capturer(self) -> List[Tuple[str, str]]:
        with sqlite3.connect(self.db_path) as conn:
            lignes = conn.execute(
                "SELECT id, url FROM annonces WHERE active = 1 ORDER BY id"
            ).fetchall()
        if lignes:
            return [(row[0], row[1]) for row in lignes]

        decouvertes: List[Tuple[str, str]] = []
        vus = set()
        page_num = 1
        while True:
            url_cat = f"{self.base_url}/annonces/?page={page_num}"
            rep = self.collecteur.get(url_cat)
            if rep.status_code != 200:
                break
            soup = BeautifulSoup(rep.text, "lxml")
            liens = soup.select("a[href*='/annonce/']")
            if not liens:
                break
            nouveaux = 0
            for a in liens:
                href = a.get("href", "")
                m = re.search(r"/annonce/([^/?#]+)", href)
                if m:
                    slug = m.group(1)
                    m_code = re.search(r"-(a\d+)$", slug)
                    ann_id = m_code.group(1) if m_code else slug
                    full_url = urljoin(self.base_url, href)
                    if ann_id not in vus:
                        vus.add(ann_id)
                        decouvertes.append((ann_id, full_url))
                        nouveaux += 1
            if nouveaux == 0:
                break
            page_num += 1
        return decouvertes

    def _faire_defiler_et_attendre(self, page: Page) -> None:
        hauteur = page.evaluate("document.body.scrollHeight")
        for pos in range(0, hauteur + 400, 300):
            page.evaluate(f"window.scrollTo(0, {pos})")
            page.wait_for_timeout(150)
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(300)

    def _extraire_photos_et_jetons_rendus(
        self, page: Page, annonce_id: str, url_annonce: str, jour: str
    ) -> None:
        donnees_dom = page.evaluate(
            """() => {
                const imgs = Array.from(document.querySelectorAll('img')).map(img => ({
                    src: img.currentSrc || img.src || '',
                    srcset: img.getAttribute('srcset') || '',
                    width: img.naturalWidth || 0
                }));
                const jetons = [];
                document.querySelectorAll('[data-jeton], [data-token], .jeton, .jeton-controle').forEach(el => {
                    const val = el.getAttribute('data-jeton') || el.getAttribute('data-token') || el.textContent.trim();
                    if (val) jetons.push(val);
                });
                const bodyText = document.body.innerText || '';
                const m = bodyText.match(/(?:JETON|CTRL|CONTROLE)[-_: ]+([A-Za-z0-9_-]+)/i);
                if (m) jetons.push(m[1]);
                return { imgs, jetons: Array.from(new Set(jetons)) };
            }"""
        )

        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO annonces (id, titre, partenaire, prix_saisi, url, date_collecte)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (annonce_id, f"Annonce {annonce_id}", "inconnu", 0, url_annonce, jour),
            )

            for img in donnees_dom["imgs"]:
                if "/static/" in img["src"]:
                    continue
                variantes = parser_srcset(img["srcset"], url_annonce)
                if not variantes and img["src"]:
                    variantes = [(urljoin(url_annonce, img["src"]), img["width"])]
                for u_img, largeur in variantes:
                    conn.execute(
                        """
                        INSERT INTO photos (annonce, url, largeur)
                        VALUES (?, ?, ?)
                        ON CONFLICT(annonce, url) DO UPDATE SET
                            largeur = MAX(photos.largeur, excluded.largeur)
                        """,
                        (annonce_id, u_img, largeur),
                    )

            for jeton in donnees_dom["jetons"]:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO controles (chemin, jeton, jour, source)
                    VALUES (?, ?, ?, 'visuel')
                    """,
                    (f"/annonce/{annonce_id}", jeton, jour),
                )

    def capturer_annonces(self, limite: Optional[int] = None) -> int:
        annonces = self._recuperer_annonces_a_capturer()
        if limite:
            annonces = annonces[:limite]

        jour = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        dossier_jour = self.dossier_captures / jour
        dossier_jour.mkdir(parents=True, exist_ok=True)
        nb_captures = 0

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                viewport={"width": 1280, "height": 900},
                device_scale_factor=1,
                user_agent=self.collecteur.ua_wouri,
                locale="fr-FR",
            )
            page = context.new_page()

            for annonce_id, url_ann in annonces:
                if not self.collecteur.est_autorise(url_ann):
                    continue

                page.goto(url_ann, wait_until="domcontentloaded", timeout=15000)
                self._faire_defiler_et_attendre(page)
                self._extraire_photos_et_jetons_rendus(page, annonce_id, url_ann, jour)

                chemin_png = dossier_jour / f"{annonce_id}.png"
                cible = page.locator("main, article, .fiche-annonce").first
                if cible.count() > 0:
                    cible.screenshot(path=str(chemin_png))
                else:
                    page.screenshot(path=str(chemin_png), full_page=True)

                sha = calculer_sha256_fichier(chemin_png)
                with sqlite3.connect(self.db_path) as conn:
                    conn.execute(
                        """
                        INSERT INTO captures (annonce, chemin, sha256, date, url, navigateur)
                        VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT(annonce, date) DO UPDATE SET
                            chemin = excluded.chemin,
                            sha256 = excluded.sha256,
                            url = excluded.url
                        """,
                        (annonce_id, str(chemin_png), sha, jour, url_ann, "chromium"),
                    )
                nb_captures += 1

            browser.close()
        return nb_captures

    def collecter_stats_espace_partenaire(self) -> Optional[Dict]:
        url_login = f"{self.base_url}/espace/connexion"
        jour = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        api_detectee: Optional[str] = None
        cookies_session: Dict[str, str] = {}

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                viewport={"width": 1280, "height": 900},
                device_scale_factor=1,
                user_agent=self.collecteur.ua_wouri,
            )
            page = context.new_page()

            def intercepter_requete(req):
                nonlocal api_detectee
                if "/api/" in req.url or "/statistiques" in req.url:
                    api_detectee = req.url

            page.on("request", intercepter_requete)
            page.goto(url_login, wait_until="networkidle")

            page.locator("input[name='identifiant']").fill(self.login)
            page.locator("input[name='mot_de_passe']").fill(self.password)
            page.locator("button[type='submit'], input[type='submit']").first.click()
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(600)

            for c in context.cookies():
                cookies_session[c["name"]] = c["value"]

            browser.close()

        url_api = api_detectee or f"{self.base_url}/espace/api/statistiques"
        for k, v in cookies_session.items():
            self.collecteur.session.cookies.set(k, v)

        rep = self.collecteur.get(url_api, headers={"X-Requested-With": "fetch"})
        if rep.status_code == 200:
            donnees = rep.json()
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    """
                    INSERT INTO stats_partenaire (date, donnees_json)
                    VALUES (?, ?)
                    ON CONFLICT(date) DO UPDATE SET donnees_json = excluded.donnees_json
                    """,
                    (jour, json.dumps(donnees, ensure_ascii=False)),
                )
            return donnees
        return None


if __name__ == "__main__":
    gp = GestionnairePlaywright()
    print("Test de capture sur 3 annonces...")
    n = gp.capturer_annonces(limite=3)
    print(f"Captures realisees : {n}")
    stats = gp.collecter_stats_espace_partenaire()
    print("Stats espace partenaire :", stats)
if __name__ == "__main__":
    gp = GestionnairePlaywright()
    print("Test de capture sur 3 annonces...")
    n = gp.capturer_annonces(limite=3)
    print(f"Captures realisees : {n}")
    stats = gp.collecter_stats_espace_partenaire()
    if stats:
        annonces_stats = stats.get("annonces", [])
        print(f"Stats partenaire ({stats.get('groupe')}) : {len(annonces_stats)} annonces | Controle : {stats.get('controle')}")
        for a in annonces_stats[:3]:
            print(f"  - {a['annonce']} : {a['vues']} vues, {a['clics']} clics, {a['ventes']} ventes")
