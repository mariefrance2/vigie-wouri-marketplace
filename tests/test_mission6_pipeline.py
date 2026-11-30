import sqlite3
from pathlib import Path
from init_db import initialiser_base
from main import executer_etape, generer_rapport_final


def test_resilience_etape_en_erreur():
    def etape_cassee():
        raise RuntimeError("Panne simulee")

    res = executer_etape("Etape Test Panne", etape_cassee)
    assert res["statut"] == "ERREUR"
    assert "Panne simulee" in res["detail"]


def test_idempotence_base_et_rapport(tmp_path, monkeypatch):
    db_test = tmp_path / "test_vigie.db"
    initialiser_base(str(db_test))
    initialiser_base(str(db_test))  # 2e execution le meme jour

    with sqlite3.connect(db_test) as conn:
        (nb_tables,) = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
        ).fetchone()
    assert nb_tables >= 10

    monkeypatch.setattr("main.DB_PATH", str(db_test))
    bilan = [{"etape": "Test", "statut": "OK", "duree_s": 0.01, "detail": "OK"}]
    msg = generer_rapport_final(bilan)
    assert "rapport_vigie.md" in msg
    assert Path("donnees/rapport_vigie.md").exists()
