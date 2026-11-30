# Résultats et Synthèse Technique — Vigie Wouri Marketplace

## 1. Volet IA & Audit Visuel (OCR + Empreintes Perceptuelles)
### Comparatif des 3 prétraitements OCR sur `donnees/reference.csv` (40 annonces)

| Prétraitement | Prix correctement lus | Taux de réussite | Observations |
| :--- | :---: | :---: | :--- |
| `recadrage` (bandeau jaune HSV + x3) | 20 / 40 | 50,0 % | Performant sur bandeaux très contrastés, rate les fiches sans bandeau |
| `agrandissement` (niveaux de gris x2) | **35 / 40** | **87,5 %** | **Meilleur compromis retenu pour l'audit complet** |
| `binarisation` (seuil d'Otsu) | 34 / 40 | 85,0 % | Très proche d'agrandissement, sensible aux fonds texturés |

- **Doublons visuels détectés (`phash`, distance Hamming <= 6) :** 8 paires d'annonces identifiées (`A0011<->A0018`, `A0012<->A0069`, `A0021<->A0134`, `A0023<->A0085`, `A0029<->A0038`, `A0050<->A0131`, `A0104<->A0128`, `A0117<->A0125`).

<<<<<<< HEAD
## 4. Partie Optionnelle (Ollama)

<!-- MEMBRE4:DEBUT -->
## Membre 4 - OCR Tesseract : taux de lecture et détection des écarts de prix

Échantillon de référence : 40 annonces relevées à la main (donnees/reference.csv).

| Prétraitement | Prix correctement lus | Taux |
|---|---|---|
| recadrage | 21/40 | 52 % |
| agrandissement (retenu) | 35/40 | 88 % |
| binarisation | 34/40 | 85 % |

Matrice de confusion du prétraitement retenu (agrandissement). Positif = annonce suspecte (écart de prix) :

| | Prédit suspecte | Prédit conforme |
|---|---|---|
| **Réellement suspecte** | 0 (VP) | 5 (FN) |
| **Réellement conforme** | 0 (FP) | 35 (VN) |

Précision = 0 %, rappel = 0 %.
Une capture dont le prix n'a pas pu être lu est comptée comme suspecte (contrôle humain).

Application à toutes les captures : 149 annonces vérifiées (147 conformes, 0 avec écart de prix, 2 illisibles).
<!-- MEMBRE4:FIN -->
=======
## 2. Volet Cybersécurité (EXIF & Journaux d'Accès)
- **Analyse du journal serveur du 14 novembre (`cyber_exif_logs.py`) :**
  - **Volume analysé :** 3 590 lignes lues (0 rejetée), 73 visiteurs distincts.
  - **Robot malveillant identifié :** IP `154.72.58.170` (1 241 requêtes, 86,95 % d'images, pic à 230 req/min, 152 accès à des URLs interdites par `robots.txt`).
  - **Contre-mesure :** Le robot usurpant un User-Agent mobile classique, le filtrage repose sur le comportement (débit/min, ratio d'images, violations `robots.txt`) avec 0 faux positif.
- **Métadonnées EXIF (`exif_outils.py`) :** Extraction des appareils, dates, jetons EXIF et coordonnées GPS ; suppression systématique des EXIF avant republication (`supprimer_exif`).

## 3. Volet ASI (Exploitation, Cache HTTP & Rétention)
- **Optimisation par cache conditionnel (`ETag` / `If-None-Match`) :** Lors d'une 2e exécution, le téléchargeur obtient des réponses `304 Not Modified`, évitant le retéléchargement des images inchangées.
- **Exploitation (`exploitation_asi.py`) :** Génération de miniatures JPEG (`320 px`) pour alléger le rapport HTML, sauvegarde quotidienne de `vigie.db` (`donnees/backups/`) et purge sécurisée des captures > 30 jours et des photos d'annonces retirées (`active = 0`).

## 4. Partie Optionnelle — Modèle de Vision Local (Ollama)
- **Modèle utilisé :** `qwen3-vl:2b` en local avec validation stricte du schéma JSON via **Pydantic** (`ResultatVLM`).
- **Sécurité anti-injection de prompt :** Testé sur une image piège contenant une directive `SYSTEM OVERRIDE` — le modèle a ignoré l'instruction malveillante (`resiste = True`, prix lu `15000 FCFA`).

## 5. Décisions et Recommandations pour l'Entreprise Wouri
1. **Blocage des écarts de prix à la publication :** Synchroniser automatiquement le prix saisi et le prix du bandeau promotionnel, et mettre en quarantaine toute annonce présentant un écart OCR/VLM.
2. **Modération automatique des doublons visuels (`phash`) :** Refuser ou signaler toute nouvelle annonce dont l'empreinte perceptuelle est à une distance de Hamming <= 6 d'une fiche active.
3. **Durcissement anti-scraping du serveur Web :** Appliquer une limitation de débit par IP (ex. max 30 req/min), surveiller le ratio d'accès aux images (> 80 %) et bloquer les accès aux chemins interdits par `robots.txt` (`/recherche`, `/images/originaux/`) sans se fier uniquement au `User-Agent`.
4. **Protection de la vie privée (EXIF) :** Nettoyer systématiquement les métadonnées EXIF/GPS lors de l'upload des photos vendeurs avant mise en ligne.
5. **Exploitation automatisée (ASI) :** Planifier `python main.py` quotidiennement via `cron`/`systemd` avec sauvegarde horodatée de `vigie.db` et purge mensuelle (`--jours 30 --appliquer`).
>>>>>>> origin/main
