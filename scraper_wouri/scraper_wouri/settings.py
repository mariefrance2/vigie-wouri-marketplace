"""Réglages Scrapy du projet scraper_wouri (Mission 2)."""
import os
from pathlib import Path

from dotenv import load_dotenv

RACINE = Path(__file__).resolve().parents[2]          # racine du dépôt
load_dotenv(RACINE / ".env")                          # .env : jamais versionné

BOT_NAME = "scraper_wouri"
SPIDER_MODULES = ["scraper_wouri.spiders"]
NEWSPIDER_MODULE = "scraper_wouri.spiders"

# --- Politesse -----------------------------------------------------------------
GROUPE = os.getenv("WOURI_GROUPE", "G00")
CONTACT = os.getenv("CONTACT_EMAIL", "contact@example.com")
USER_AGENT = f"VigieWouri/1.0 (+{GROUPE}; {CONTACT})"
ROBOTSTXT_OBEY = True                  # refuse /recherche et /images/originaux/
DOWNLOAD_DELAY = 1.0                   # = Crawl-delay du robots.txt (Scrapy ne le lit pas seul)
DOWNLOAD_DELAY_JITTER = 0           # délai fixe, sans variation aléatoire
CONCURRENT_REQUESTS = 1
CONCURRENT_REQUESTS_PER_DOMAIN = 1
RETRY_ENABLED = True
RETRY_HTTP_CODES = [500, 502, 504, 522, 524, 408]    # 429/503 : gérés par PolitesseMiddleware
POLITESSE_ESSAIS_MAX = 3
POLITESSE_ATTENTE_DEFAUT = 5.0

DOWNLOADER_MIDDLEWARES = {
    "scraper_wouri.middlewares.PolitesseMiddleware": 560,
    "scraper_wouri.middlewares.JournalRequetesMiddleware": 580,
}
ITEM_PIPELINES = {
    "scraper_wouri.pipelines.ValidationPipeline": 100,
    "scraper_wouri.pipelines.SqlitePipeline": 300,
}

# --- Données ---------------------------------------------------------------------
from scraper_wouri.db import chemin_base  # noqa: E402  (lit DB_PATH dans le .env)

VIGIE_DB = chemin_base()
REJETS_PATH = os.getenv("REJETS_PATH", str(RACINE / "logs" / "rejets_scrapy.jsonl"))

LOG_LEVEL = "INFO"
FEED_EXPORT_ENCODING = "utf-8"
