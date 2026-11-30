import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from dotenv import load_dotenv

from init_db import initialiser_base
from captures_playwright import GestionnairePlaywright

load_dotenv()

DB_PATH = os.getenv("DB_PATH", "donnees/vigie.db")


def executer_etape(nom: str, fonction, *args, **kwargs) -> Dict[str, Any]:
    """Execute une etape du pipeline sans interrompre le programme en cas d'erreur."""
    print(f"\n=== [ETAPE] {nom} ===")
    debut = time.perf_counter()
    try:
        resultat = fonction(*args, **kwargs)
        duree = round(time.perf_counter() - debut, 2)
        print(f"[OK] {nom} terminee en {duree}s")
        return {"etape": nom, "statut": "OK", "duree_s": duree, "detail": str(resultat)}
    except Exception as exc:
        duree = round(time.perf_counter() - debut, 2)
        print(f"[ERREUR] {nom} a echoue ({duree}s) : {exc}")
        return {"etape": nom, "statut": "ERREUR", "duree_s": duree, "detail": str(exc)}


def lancer_mission2_scrapy() -> str:
    """Lance le spider Scrapy du Membre 2 s'il est present."""
    dossier_scrapy = Path("scraper_wouri")
    if not dossier_scrapy.exists():
        return "Dossier scraper_wouri absent (en attente)"
    cmd = [sys.executable, "-m", "scrapy", "list"]
    spiders = subprocess.check_output(cmd, cwd=str(dossier_scrapy), text=True).strip().splitlines()
    for sp in spiders:
        subprocess.run([sys.executable, "-m", "scrapy", "crawl", sp], cwd=str(dossier_scrapy), check=True)
    return f"Spiders executes : {', '.join(spiders)}"


def lancer_mission3_playwright() -> str:
    gp = GestionnairePlaywright(db_path=DB_PATH)
    nb_cap = gp.capturer_annonces()
    stats = gp.collecter_stats_espace_partenaire()
    nb_stats = len(stats.get("annonces", [])) if stats else 0
    return f"{nb_cap} captures realisees, {nb_stats} stats partenaire collectees"


def lancer_mission4_async_cyber() -> str:
    """Branchement du module Membre 3 (telechargeur_async + cyber_exif_logs)."""
    if not Path("telechargeur_async.py").exists():
        return "En attente du module Membre 3 (telechargeur_async.py)"
    import telechargeur_async
    if hasattr(telechargeur_async, "executer_tout"):
        return str(telechargeur_async.executer_tout())
    return "Module telechargeur_async detecte (fonction executer_tout a brancher)"


def lancer_mission5_ocr_asi() -> str:
    """Branchement du module Membre 4 (analyse_vision + exploitation_asi)."""
    if not Path("analyse_vision.py").exists():
        return "En attente du module Membre 4 (analyse_vision.py)"
    import analyse_vision
    if hasattr(analyse_vision, "executer_tout"):
        return str(analyse_vision.executer_tout())
    return "Module analyse_vision detecte (fonction executer_tout a brancher)"


def generer_rapport_final(bilan_etapes: List[Dict[str, Any]]) -> str:
    """Genere un rapport HTML et Markdown complet a partir de la base SQLite."""
    Path("donnees").mkdir(parents=True, exist_ok=True)
    maintenant = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    with sqlite3.connect(DB_PATH) as conn:
        nb_annonces = conn.execute("SELECT COUNT(*) FROM annonces").fetchone()
        nb_photos = conn.execute("SELECT COUNT(*) FROM photos").fetchone()
        nb_captures = conn.execute("SELECT COUNT(*) FROM captures").fetchone()
        nb_controles = conn.execute("SELECT COUNT(*) FROM controles").fetchone()
        nb_requetes = conn.execute("SELECT COUNT(*) FROM requetes").fetchone()
        anomalies = conn.execute(
            "SELECT annonce, prix_saisi, prix_lu, ecart, statut, details FROM verifications WHERE statut != 'conforme'"
        ).fetchall()
        jetons = conn.execute(
            "SELECT chemin, jeton, jour, source FROM controles ORDER BY id DESC LIMIT 15"
        ).fetchall()
        credits_wiki = conn.execute(
            "SELECT ville, titre_fichier, licence, mention_credit FROM wikimedia_images"
        ).fetchall()

    lignes_md = [
        f"# Rapport Vigie Wouri Marketplace ({maintenant})",
        "",
        "## 1. Compteurs de collecte",
        f"- **Annonces en base :** {nb_annonces}",
        f"- **Photos referencees :** {nb_photos}",
        f"- **Captures Playwright :** {nb_captures}",
        f"- **Jetons de controle :** {nb_controles}",
        f"- **Requetes HTTP journalisees :** {nb_requetes}",
        "",
        "## 2. Execution des etapes du pipeline",
    ]
    for e in bilan_etapes:
        lignes_md.append(f"- **{e['etape']}** : `{e['statut']}` ({e['duree_s']}s) — {e['detail']}")

    lignes_md.append("\n## 3. Anomalies detectees")
    if anomalies:
        for a in anomalies:
            lignes_md.append(f"- Annonce `{a}` : saisi={a} FCFA, lu={a} FCFA, ecart={a} ({a})")
    else:
        lignes_md.append("- Aucune anomalie enregistree ou verification OCR en attente.")

    lignes_md.append("\n## 4. Derniers jetons de controle")
    for j in jetons:
        lignes_md.append(f"- `{j}` (`{j}`, {j}) : `{j}`")

    lignes_md.append("\n## 5. Credits Wikimedia Commons")
    if credits_wiki:
        for w in credits_wiki:
            lignes_md.append(f"- **{w}** ({w}) : {w} — {w}")
    else:
        lignes_md.append("- Aucune image Wikimedia importee pour le moment.")

    contenu_md = "\n".join(lignes_md)
    chemin_md = Path("donnees/rapport_vigie.md")
    chemin_md.write_text(contenu_md, encoding="utf-8")

    html = f"<html><head><meta charset='utf-8'><title>Rapport Vigie Wouri</title></head><body><pre>{contenu_md}</pre></body></html>"
    chemin_html = Path("donnees/rapport_vigie.html")
    chemin_html.write_text(html, encoding="utf-8")
    return f"Rapports generes : {chemin_md} et {chemin_html}"


def main() -> None:
    bilan = []
    bilan.append(executer_etape("Initialisation SQLite", initialiser_base, DB_PATH))
    bilan.append(executer_etape("Mission 2 - Extraction Scrapy", lancer_mission2_scrapy))
    bilan.append(executer_etape("Mission 3 - Captures Playwright & API", lancer_mission3_playwright))
    bilan.append(executer_etape("Mission 4 - Async & Cyber", lancer_mission4_async_cyber))
    bilan.append(executer_etape("Mission 5 - OCR & ASI", lancer_mission5_ocr_asi))
    bilan.append(executer_etape("Mission 6 - Generation Rapport", generer_rapport_final, bilan))

    print("\n=== BILAN GLOBAL VIGIE ===")
    for item in bilan:
        print(f"  [{item['statut']}] {item['etape']} : {item['detail']}")


if __name__ == "__main__":
    main()

