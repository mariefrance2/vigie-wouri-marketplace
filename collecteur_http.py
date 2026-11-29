import asyncio
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests
from dotenv import load_dotenv

load_dotenv()


class AccesInterditRobotsError(PermissionError):
    """Levee lorsqu'une URL est interdite par le robots.txt de Wouri."""


class CollecteurResponsable:
    """Module commun de collecte HTTP responsable (Wouri + Wikimedia Commons)."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or os.getenv("DB_PATH", "donnees/vigie.db")
        self.code_groupe = os.getenv("WOURI_GROUPE", "G01")
        self.wouri_base = os.getenv("WOURI_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
        self.contact_email = os.getenv("CONTACT_EMAIL", "contact@keyce.cm")

        self.ua_wouri = f"VigieWouri/1.0 (+{self.code_groupe}; {self.contact_email})"
        self.ua_wikimedia = (
            f"VigieWouriBot/1.0 (Projet etudiant KEYCE {self.code_groupe}; "
            f"mailto:{self.contact_email}) python-requests"
        )

        self._sem_sync = {
            "wouri": threading.BoundedSemaphore(2),
            "wikimedia": threading.BoundedSemaphore(3),
        }
        self._sem_async = {
            "wouri": asyncio.Semaphore(2),
            "wikimedia": asyncio.Semaphore(3),
        }

        self._lock_delai = threading.Lock()
        self._dernier_appel = {"wouri": 0.0, "wikimedia": 0.0}
        self._crawl_delay_wouri = 1.0

        self._robot_parser: Optional[RobotFileParser] = None
        self._robots_charge = False

        self.session = requests.Session()

    def _detecter_source(self, url: str) -> str:
        domaine = urlparse(url).netloc.lower()
        if "wikimedia.org" in domaine or "wikipedia.org" in domaine:
            return "wikimedia"
        return "wouri"

    def _user_agent_pour(self, source: str) -> str:
        return self.ua_wikimedia if source == "wikimedia" else self.ua_wouri

    def charger_robots_wouri(self) -> None:
        if self._robots_charge:
            return

        robots_url = f"{self.wouri_base}/robots.txt"
        rp = RobotFileParser()
        rp.set_url(robots_url)

        debut = time.perf_counter()
        try:
            rep = self.session.get(
                robots_url,
                headers={"User-Agent": self.ua_wouri},
                timeout=10,
            )
            duree_ms = (time.perf_counter() - debut) * 1000
            self.enregistrer_requete("wouri", robots_url, rep.status_code, len(rep.content), duree_ms)

            if rep.status_code == 200:
                rp.parse(rep.text.splitlines())
                delai = rp.crawl_delay(self.ua_wouri) or rp.crawl_delay("*")
                if delai is not None:
                    self._crawl_delay_wouri = float(delai)
            else:
                rp.allow_all = True
        except requests.RequestException:
            rp.allow_all = True

        self._robot_parser = rp
        self._robots_charge = True

    def est_autorise(self, url: str) -> bool:
        source = self._detecter_source(url)
        if source == "wikimedia":
            return True

        self.charger_robots_wouri()
        assert self._robot_parser is not None
        return self._robot_parser.can_fetch(self.ua_wouri, url)

    def _attendre_politesse(self, source: str) -> None:
        delai_requis = self._crawl_delay_wouri if source == "wouri" else 0.35
        with self._lock_delai:
            ecoule = time.time() - self._dernier_appel[source]
            if ecoule < delai_requis:
                time.sleep(delai_requis - ecoule)
            self._dernier_appel[source] = time.time()

    def _calculer_attente_retry(self, reponse_headers: Dict[str, str], tentative: int) -> float:
        retry_after = reponse_headers.get("Retry-After") or reponse_headers.get("retry-after")
        if retry_after:
            try:
                return max(float(retry_after), 1.0)
            except ValueError:
                pass
        return max(5.0, 5.0 * (tentative + 1))

    def enregistrer_requete(
        self, source: str, url: str, statut: int, octets: int, duree_ms: float
    ) -> None:
        horodatage = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO requetes (source, url, statut, octets, duree_ms, date)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (source, url, statut, octets, round(duree_ms, 2), horodatage),
            )

    def get(
        self,
        url: str,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        max_essais: int = 3,
        timeout: int = 15,
    ) -> requests.Response:
        source = self._detecter_source(url)

        if not self.est_autorise(url):
            raise AccesInterditRobotsError(f"URL interdite par robots.txt : {url}")

        entetes = {"User-Agent": self._user_agent_pour(source)}
        if headers:
            entetes.update(headers)

        with self._sem_sync[source]:
            for essai in range(max_essais):
                self._attendre_politesse(source)
                debut = time.perf_counter()
                rep = self.session.get(url, params=params, headers=entetes, timeout=timeout)
                duree_ms = (time.perf_counter() - debut) * 1000

                self.enregistrer_requete(source, rep.url, rep.status_code, len(rep.content), duree_ms)

                if rep.status_code in (429, 503) and essai < max_essais - 1:
                    attente = self._calculer_attente_retry(dict(rep.headers), essai)
                    time.sleep(attente)
                    continue

                return rep

        return rep

    def obtenir_config_async(self, url: str) -> Dict[str, Any]:
        source = self._detecter_source(url)
        if not self.est_autorise(url):
            raise AccesInterditRobotsError(f"URL interdite par robots.txt : {url}")
        return {
            "source": source,
            "user_agent": self._user_agent_pour(source),
            "semaphore": self._sem_async[source],
            "crawl_delay": self._crawl_delay_wouri if source == "wouri" else 0.35,
        }
