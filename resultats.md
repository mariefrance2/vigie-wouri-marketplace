# Resultats et metriques - Vigie Wouri Marketplace

## 1. Volet IA

## 2. Volet Cybersecurite

## 3. Volet ASI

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
