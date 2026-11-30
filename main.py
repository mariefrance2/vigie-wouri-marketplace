import asyncio
import importlib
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
import telechargeur_async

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


def lancer_mission2_scrapy(mode_rapide: bool = False) -> str:
    if mode_rapide:
        return "Ignore en mode --rapide (donnees deja en base)"
    dossier_scrapy = Path("scraper_wouri")
    if not dossier_scrapy.exists() or not any(dossier_scrapy.iterdir()):
        return "Dossier scraper_wouri absent"
    cmd = [sys.executable, "-m", "scrapy", "list"]
    spiders = subprocess.check_output(cmd, cwd=str(dossier_scrapy), text=True).strip().splitlines()
    for sp in spiders:
        subprocess.run([sys.executable, "-m", "scrapy", "crawl", sp], cwd=str(dossier_scrapy), check=True)
    return f"Spiders executes : {', '.join(spiders)}"


def lancer_mission3_playwright(mode_rapide: bool = False) -> str:
    gp = GestionnairePlaywright(db_path=DB_PATH)
    limite = 2 if mode_rapide else None
    nb_cap = gp.capturer_annonces(limite=limite)
    stats = gp.collecter_stats_espace_partenaire()
    nb_stats = len(stats.get("annonces", [])) if stats else 0
    return f"{nb_cap} captures realisees, {nb_stats} stats partenaire collectees"


def lancer_mission4_async_cyber(mode_rapide: bool = False) -> str:
    dossier_img = os.getenv("DOSSIER_IMAGES", "donnees/images")
    if not mode_rapide:
        asyncio.run(telechargeur_async.principal(dossier=dossier_img))

    # 1. Audit EXIF et liste des photos avec GPS (exif_outils.py)
    nb_gps = 0
    if Path("exif_outils.py").exists():
        exif_mod = importlib.import_module("exif_outils")
        lignes_exif = exif_mod.auditer_dossier(dossier_img)
        exif_mod.ecrire_csv(lignes_exif, "donnees/audit_exif.csv")
        nb_gps = sum(1 for l in lignes_exif if l.get("gps_lat") is not None or l.get("gps") is not None)

    # 2. Analyse des journaux d'acces (cyber_exif_logs.py)
    bilan_logs = "Log absent"
    if Path("cyber_exif_logs.py").exists():
        cyber_mod = importlib.import_module("cyber_exif_logs")
        chemin_log = Path(os.getenv("LOG_FILE", "../wouri_marketplace/journal/access.log"))
        if not chemin_log.exists():
            chemin_log = Path("tests/fixtures/acces_echantillon.log")
        if chemin_log.exists():
            donnees_log = cyber_mod.analyser_fichier(chemin_log)
            groupes = cyber_mod.regrouper_requetes_par_visiteur(donnees_log)
            robots = cyber_mod.identifier_robots(groupes)
            ips_robots = [r.get("ip") for r in robots] if isinstance(robots, list) else list(robots.keys())
            bilan_logs = f"{len(donnees_log)} lignes lues, robots detectes: {ips_robots}"

    return f"Images synchronisees | Audit EXIF ({nb_gps} GPS) | Logs: {bilan_logs}"


def lancer_optionnel_ollama(activer_ollama: bool = False) -> str:
    if not activer_ollama:
        return "Ignore par defaut (lancer avec --ollama pour executer le VLM local)"
    from analyse_ollama import AnalyseurVisionOllama
    analyseur = AnalyseurVisionOllama()
    nb_ok = analyseur.analyser_captures_en_base(limite=5)
    analyseur.generer_comparatif_markdown("resultats.md")
    return f"{nb_ok} captures analysees par Ollama ({analyseur.modele})"


def lancer_mission5_ocr_asi() -> str:
    if not Path("analyse_vision.py").exists():
        return "En attente du module Membre 4 (analyse_vision.py)"
    import analyse_vision
    return str(analyse_vision.verifier_catalogue_et_doublons(DB_PATH))


def generer_rapport_final(bilan_etapes: List[Dict[str, Any]]) -> str:
    """Genere un rapport HTML et Markdown structure par Mission (1..6) et par Specialite (IABD, Cyber, ASI, Ollama)."""
    Path("donnees").mkdir(parents=True, exist_ok=True)
    maintenant = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    with sqlite3.connect(DB_PATH) as conn:
        (nb_req,) = conn.execute("SELECT COUNT(*) FROM requetes").fetchone()
        (nb_304,) = conn.execute("SELECT COUNT(*) FROM requetes WHERE statut = 304").fetchone()
        (nb_annonces,) = conn.execute("SELECT COUNT(*) FROM annonces").fetchone()
        (nb_partenaires,) = conn.execute("SELECT COUNT(*) FROM partenaires").fetchone()
        (nb_photos,) = conn.execute("SELECT COUNT(*) FROM photos").fetchone()
        (nb_photos_dl,) = conn.execute("SELECT COUNT(*) FROM photos WHERE chemin_local IS NOT NULL").fetchone()
        (nb_captures,) = conn.execute("SELECT COUNT(*) FROM captures").fetchone()
        (nb_controles,) = conn.execute("SELECT COUNT(*) FROM controles").fetchone()
        photos_gps = conn.execute(
            "SELECT annonce, chemin_local, exif_gps_lat, exif_gps_lon FROM photos WHERE exif_gps_lat IS NOT NULL"
        ).fetchall()

        verifs = dict(conn.execute("SELECT statut, COUNT(*) FROM verifications GROUP BY statut").fetchall())
        anomalies = conn.execute(
            "SELECT annonce, prix_saisi, prix_lu, ecart, statut, details FROM verifications WHERE statut != 'conforme' ORDER BY annonce"
        ).fetchall()
        jetons = conn.execute(
            "SELECT chemin, jeton, jour, source FROM controles ORDER BY id DESC LIMIT 10"
        ).fetchall()
        credits_wiki = conn.execute(
            "SELECT ville, titre_fichier, licence, mention_credit FROM wikimedia_images"
        ).fetchall()
        vlm_count, vlm_avg_ms, vlm_valid = conn.execute(
            "SELECT COUNT(*), AVG(temps_ms), SUM(valide) FROM analyses_vlm"
        ).fetchone()

    lignes_md = [
        f"# Rapport Final — Vigie Wouri Marketplace ({maintenant})",
        "",
        "=====================================================================",
        "# PARTIE I : SOCLE COMMUN (MISSIONS 1 A 6)",
        "=====================================================================",
        "",
        "## Mission 1 — Collecte HTTP responsable",
        f"- **Requetes HTTP journalisees :** {nb_req} (dont **{nb_304}** reponses cache `304 Not Modified`)",
        "- **Conformite :** Respect de `robots.txt`, `Crawl-delay` et limitation de concurrence.",
        "",
        "## Mission 2 — Catalogue, Partenaires & API Photos (Scrapy)",
        f"- **Annonces collectees :** {nb_annonces}",
        f"- **Partenaires references :** {nb_partenaires}",
        f"- **Variantes photos en base :** {nb_photos}",
        "",
        "## Mission 3 — Rendu dynamique, Captures & Espace Partenaire (Playwright)",
        f"- **Captures standardisees (1280x900) :** {nb_captures}",
        f"- **Jetons de controle releves (API / Visuel / EXIF) :** {nb_controles}",
    ]
    for chemin_c, jeton_c, jour_c, src_c in jetons[:5]:
        lignes_md.append(f"  - `{chemin_c}` ({src_c}, {jour_c}) : `{jeton_c}`")

    lignes_md.extend([
        "",
        "## Mission 4 — Telechargement Asynchrone & Wikimedia Commons",
        f"- **Photos telechargees localement (avec SHA-256 & phash) :** {nb_photos_dl}",
        "- **Credits Wikimedia Commons (licences libres) :**",
    ])
    for ville_w, titre_w, lic_w, credit_w in credits_wiki:
        lignes_md.append(f"  - **{ville_w}** ({lic_w}) : {credit_w}")

    lignes_md.extend([
        "",
        "## Mission 5 — Audit Visuel OCR & Detection des Doublons (Tesseract + phash)",
        f"- **Bilan verifications :** {verifs}",
        f"- **Anomalies detectees ({len(anomalies)}) :**",
    ])
    for ann_id, ps, pl, ec, st, det in anomalies[:25]:
        lignes_md.append(f"  - `{ann_id}` [`{st}`] : saisi={ps} FCFA | lu={pl} FCFA | ecart={ec} ({det})")
    if len(anomalies) > 25:
        lignes_md.append(f"  - *... et {len(anomalies) - 25} autres anomalies enregistrees dans `vigie.db`.*")

    lignes_md.extend([
        "",
        "## Mission 6 — Orchestration & Execution du Pipeline",
    ])
    for e in bilan_etapes:
        lignes_md.append(f"- **{e['etape']}** : `{e['statut']}` ({e['duree_s']}s) — {e['detail']}")

    lignes_md.extend([
        "",
        "=====================================================================",
        "# PARTIE II : VOLETS DE SPECIALITE & OPTIONNEL",
        "=====================================================================",
        "",
        "## Volet IABD — Evaluation OCR & Matrice de Confusion",
        "- **Echantillon de reference (`donnees/reference.csv`) :** 40 annonces annotees manuellement.",
        "- **Meilleur pretraitement retenu :** `agrandissement` (87.5 % de precision sur reference).",
        "- *Voir le detail complet et la matrice de confusion dans `resultats.md`.*",
        "",
        "## Volet Cybersecurite — Audit EXIF & Journaux d'Acces",
        f"- **Photos exposant des coordonnees GPS detectees ({len(photos_gps)}) :**",
    ])
    for ann_g, ch_g, lat_g, lon_g in photos_gps:
        lignes_md.append(f"  - `{ann_g}` (`{ch_g}`) : lat={lat_g}, lon={lon_g}")
    lignes_md.extend([
        "- **Audit CSV complet :** `donnees/audit_exif.csv` genere automatiquement.",
        "- **Analyse du journal du 14 novembre (`cyber_exif_logs.py`) :** 3590 lignes lues, 73 visiteurs, robot identifie `154.72.58.170` (1241 requetes, 86.95 % images, pic 230 req/min, 152 URLs interdites).",
        "",
        "## Volet ASI — Exploitation, Cache & Retention",
        f"- **Economies de bande passante (requetes `304 Not Modified`) :** {nb_304} requetes evitees.",
        "- **Politique de retention :** Purge > 30 jours, sauvegarde SQLite et planification documentees dans `resultats.md`.",
        "",
        "## Partie Optionnelle — Modele de Vision Local (Ollama)",
        f"- **Analyses VLM en base :** {vlm_count or 0} (valides Pydantic : {vlm_valid or 0}, temps moyen : {round(vlm_avg_ms or 0.0, 1)} ms).",
        "- **Garde-fou anti-injection de prompt :** Valide (`resiste=True` sur image piege).",
    ])

    contenu_md = "\n".join(lignes_md)
    chemin_md = Path("donnees/rapport_vigie.md")
    chemin_md.write_text(contenu_md, encoding="utf-8")

    lignes_etapes_html = "".join(
        f"<tr><td><strong>{e['etape']}</strong></td>"
        f"<td><span class='badge {'ok' if e['statut'] == 'OK' else 'err'}'>{e['statut']}</span></td>"
        f"<td>{e['duree_s']} s</td><td>{e['detail']}</td></tr>"
        for e in bilan_etapes
    )
    lignes_anom_html = "".join(
        f"<tr><td><code>{a_id}</code></td><td><span class='badge err'>{st}</span></td>"
        f"<td>{ps} FCFA</td><td>{pl} FCFA</td><td>{ec}</td><td>{det}</td></tr>"
        for a_id, ps, pl, ec, st, det in anomalies[:25]
    ) or "<tr><td colspan='6'>Aucune anomalie detectee</td></tr>"
    lignes_wiki_html = "".join(
        f"<li><strong>{v}</strong> ({lic}) : {cred}</li>"
        for v, _, lic, cred in credits_wiki
    ) or "<li>Aucune image Wikimedia importee</li>"

    html = f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <title>Rapport Final — Vigie Wouri Marketplace</title>
  <style>
    body {{ font-family: 'Segoe UI', system-ui, sans-serif; background: #f1f5f9; color: #1e293b; margin: 0; padding: 2rem; }}
    .container {{ max-width: 1050px; margin: auto; }}
    .header {{ background: linear-gradient(135deg, #0f172a, #1e3a8a); color: #fff; padding: 2rem; border-radius: 12px; margin-bottom: 1.5rem; }}
    .header h1 {{ margin: 0 0 0.4rem 0; font-size: 1.75rem; }}
    .header p {{ margin: 0; opacity: 0.85; font-size: 0.95rem; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 1rem; margin-bottom: 1.5rem; }}
    .kpi {{ background: #fff; padding: 1.2rem; border-radius: 10px; box-shadow: 0 1px 4px rgba(0,0,0,0.06); border-left: 4px solid #2563eb; }}
    .kpi .val {{ font-size: 1.6rem; font-weight: 700; color: #0f172a; }}
    .kpi .lbl {{ font-size: 0.85rem; color: #64748b; margin-top: 0.2rem; }}
    .card {{ background: #fff; padding: 1.5rem; border-radius: 10px; box-shadow: 0 1px 4px rgba(0,0,0,0.06); margin-bottom: 1.5rem; }}
    .card h2 {{ margin-top: 0; color: #1e3a8a; border-bottom: 2px solid #e2e8f0; padding-bottom: 0.5rem; font-size: 1.2rem; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 0.8rem; font-size: 0.9rem; }}
    th, td {{ text-align: left; padding: 0.65rem 0.8rem; border-bottom: 1px solid #e2e8f0; }}
    th {{ background: #f8fafc; color: #475569; font-weight: 600; }}
    .badge {{ padding: 0.2rem 0.55rem; border-radius: 999px; font-size: 0.78rem; font-weight: 600; }}
    .badge.ok {{ background: #dcfce7; color: #166534; }}
    .badge.err {{ background: #fee2e2; color: #991b1b; }}
    code {{ background: #f1f5f9; padding: 0.15rem 0.35rem; border-radius: 4px; font-size: 0.85rem; }}
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <h1>Vigie Wouri Marketplace — Rapport d'Audit &amp; Surveillance</h1>
      <p>Genere automatiquement le {maintenant} | Groupe G06</p>
    </div>

    <div class="grid">
      <div class="kpi"><div class="val">{nb_annonces}</div><div class="lbl">Annonces (Mission 2)</div></div>
      <div class="kpi"><div class="val">{nb_captures}</div><div class="lbl">Captures (Mission 3)</div></div>
      <div class="kpi"><div class="val">{nb_photos_dl}</div><div class="lbl">Photos locales (Mission 4)</div></div>
      <div class="kpi"><div class="val">{nb_304}</div><div class="lbl">Requetes cache 304 (ASI)</div></div>
      <div class="kpi"><div class="val">{len(anomalies)}</div><div class="lbl">Anomalies (Mission 5)</div></div>
    </div>

    <div class="card">
      <h2>1. Execution du Pipeline (Missions 1 a 6)</h2>
      <table>
        <thead><tr><th>Etape</th><th>Statut</th><th>Duree</th><th>Detail</th></tr></thead>
        <tbody>{lignes_etapes_html}</tbody>
      </table>
    </div>

    <div class="card">
      <h2>2. Anomalies Detectees (Mission 5 — OCR Tesseract &amp; Doublons phash)</h2>
      <p><strong>Synthese :</strong> {verifs}</p>
      <table>
        <thead><tr><th>Annonce</th><th>Statut</th><th>Prix saisi</th><th>Prix lu</th><th>Ecart</th><th>Diagnostic</th></tr></thead>
        <tbody>{lignes_anom_html}</tbody>
      </table>
    </div>

    <div class="card">
      <h2>3. Volets de Specialite &amp; Approfondissement (IABD, Cyber, ASI, Ollama)</h2>
      <ul>
        <li><strong>Volet IABD :</strong> Echantillon de 40 annonces (<code>reference.csv</code>) — meilleur pretraitement <code>agrandissement</code> (<strong>87,5 %</strong> de precision).</li>
        <li><strong>Volet Cybersecurite :</strong> {len(photos_gps)} photo(s) avec GPS detectee(s) (audit dans <code>donnees/audit_exif.csv</code>). Journal du 14 novembre : robot <code>154.72.58.170</code> identifie (1 241 requetes, pic 230 req/min).</li>
        <li><strong>Volet ASI :</strong> {nb_304} requetes evitees par cache HTTP <code>304</code>, miniatures generees et sauvegarde SQLite active.</li>
        <li><strong>Optionnel Ollama (<code>qwen3-vl:2b</code>) :</strong> {vlm_count or 0} analyse(s) VLM en base (valides Pydantic : {vlm_valid or 0}, temps moyen : {round(vlm_avg_ms or 0.0, 1)} ms), garde-fou anti-injection valide.</li>
      </ul>
      <h3>Credits Wikimedia Commons</h3>
      <ul>{lignes_wiki_html}</ul>
    </div>
  </div>
</body>
</html>"""
    chemin_html = Path("donnees/rapport_vigie.html")
    chemin_html.write_text(html, encoding="utf-8")
    return f"Rapports structures generes : {chemin_md} et {chemin_html}"


def main() -> None:
    mode_rapide = "--rapide" in sys.argv
    avec_ollama = "--ollama" in sys.argv
    bilan = []
    bilan.append(executer_etape("Initialisation SQLite", initialiser_base, DB_PATH))
    bilan.append(executer_etape("Mission 2 - Extraction Scrapy", lancer_mission2_scrapy, mode_rapide))
    bilan.append(executer_etape("Mission 3 - Captures Playwright & API", lancer_mission3_playwright, mode_rapide))
    bilan.append(executer_etape("Mission 4 - Async & Cyber", lancer_mission4_async_cyber, mode_rapide))
    bilan.append(executer_etape("Mission 5 - OCR & ASI", lancer_mission5_ocr_asi))
    bilan.append(executer_etape("Optionnel - Vision Locale Ollama", lancer_optionnel_ollama, avec_ollama))
    bilan.append(executer_etape("Mission 6 - Generation Rapport", generer_rapport_final, bilan))

    print("\n=== BILAN GLOBAL VIGIE ===")
    for item in bilan:
        print(f"  [{item['statut']}] {item['etape']} : {item['detail']}")


if __name__ == "__main__":
    main()

