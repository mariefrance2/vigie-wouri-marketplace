# Vigie Wouri Marketplace — Plateforme de Collecte, Audit Visuel et Contrôle de Sécurité

Projet réalisé en groupe de 4 étudiants dans le cadre du cours de Scraping et Collecte de Données.

## Équipe et Répartition des Missions
- **Cheffe de groupe :** Socle SQLite (`init_db.py`), Collecte HTTP responsable (`collecteur_http.py`), Rendu dynamique & API Partenaire (`captures_playwright.py`), Orchestrateur & Rapport (`main.py`), Modèle de vision local Ollama (`analyse_ollama.py`).
- **Membre 2 :** Extraction catalogue, partenaires et variantes photos via Scrapy + validation Pydantic (`scraper_wouri/`).
- **Membre 3 :** Téléchargement asynchrone avec gestion du cache `304` & API Wikimedia Commons (`telechargeur_async.py`), Audit et nettoyage EXIF (`exif_outils.py`), Analyse des journaux d'intrusion (`cyber_exif_logs.py`).
- **Membre 4 :** Lecture OCR Tesseract, détection de doublons perceptuels (`analyse_vision.py`), Constitution de l'échantillon `reference.csv`, Exploitation ASI (`exploitation_asi.py`).

## Installation et Configuration
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
copy .env.example .env
python init_db.py
```

## Exécution
- **Pipeline complet (toutes les missions + rapport HTML/Markdown) :**
  ```bash
  python main.py
  ```
- **Exécution rapide de vérification :**
  ```bash
  python main.py --rapide
  ```
- **Activer l'audit visuel par modèle local Ollama (`qwen3-vl:2b`) :**
  ```bash
  python main.py --rapide --ollama
  ```
- **Lancer la suite de tests automatisés (`124+ tests`) :**
  ```bash
  pytest
  ```
