# Journal de bord du groupe
- **29/11/2026 - Cheffe de groupe :** Initialisation du depot Git, schema SQLite (init_db.py) et Mission 1 (collecteur_http.py).

**29/11/2026 - Membre 3 WARREN:**
installation de l'environnement, clonage du depor, creation de la 
## 30/11/2026 — Membre 3 : téléchargement asynchrone et cybersécurité

### Mission 4 — `telechargeur_async.py`
- Téléchargement avec `asyncio` + `httpx2` : robots.txt, User-Agent, Crawl-delay partagé par source, requêtes simultanées limitées.
- Reprise sur erreur : nouveaux essais pour les erreurs temporaires, respect de `Retry-After` sur 429/503, erreurs définitives journalisées sans bloquer les autres images.
- `If-None-Match` / 304 pour les photos, contrôle du type MIME et de la taille, écriture par blocs, SHA-256 et hash perceptuel.
- Wikimedia Commons : filtre strict des licences (domaine public, CC0, CC BY, CC BY-SA) et mention de crédit.
- Correction : le Crawl-delay pouvait ne pas être respecté quand des réponses étaient lentes (attente déplacée après le sémaphore, test ajouté).

### Cybersécurité
- `exif_outils.py` : extraction appareil, date, GPS et jeton ; normalisation du jeton ; audit d'un dossier.
- Suppression des métadonnées avant republication, orientation conservée, avec tests automatisés.
- `cyber_exif_logs.py` : analyse du journal du 14 novembre et identification du robot, avec tests.
  Résultat : un robot identifié (154.72.58.170, 1241 requêtes, pic à 230/min, 152 URLs interdites) ; un visiteur à 1 seul signe non signalé.

### Vérifications
- Tests au vert (dont 48 pour le téléchargeur).
- Essai sur le site local (annonce A0001, 3 variantes) : second passage en 304, aucune erreur.
- Essai réel sur Commons : 991 fichiers au bilan, 0 erreur, 2 réponses 429 reprises après 11 s.

### Reste à faire
- Télécharger toutes les photos du site et établir la liste des photos avec GPS.
- Vérifier la largeur des miniatures Commons (800 px demandés, surtout 960 px reçus).