import time
from unittest.mock import MagicMock, patch
from urllib.robotparser import RobotFileParser
import pytest
from init_db import initialiser_base
from collecteur_http import AccesInterditRobotsError, CollecteurResponsable

BASE_TEST = "http://" + "127.0.0.1:8000"


@pytest.fixture
def collecteur(tmp_path):
    db_file = str(tmp_path / "test_vigie.db")
    initialiser_base(db_file)
    c = CollecteurResponsable(db_path=db_file)
    rp = RobotFileParser()
    rp.parse(["User-agent: *", "Disallow: /compte", "Crawl-delay: 0"])
    c._robot_parser = rp
    c._robots_charge = True
    c._crawl_delay_wouri = 0.0
    return c


def test_url_interdite_jamais_demandee(collecteur):
    with patch.object(collecteur.session, "get") as mock_get:
        with pytest.raises(AccesInterditRobotsError):
            collecteur.get(f"{BASE_TEST}/compte")
        mock_get.assert_not_called()


def test_reponse_429_respecte_retry_after(collecteur):
    rep_429 = MagicMock(
        status_code=429,
        headers={"Retry-After": "1"},
        content=b"",
        url=f"{BASE_TEST}/catalogue",
    )
    rep_200 = MagicMock(
        status_code=200,
        headers={},
        content=b"OK",
        url=f"{BASE_TEST}/catalogue",
    )

    with patch.object(collecteur.session, "get", side_effect=[rep_429, rep_200]):
        debut = time.perf_counter()
        rep = collecteur.get(f"{BASE_TEST}/catalogue")
        duree = time.perf_counter() - debut

    assert rep.status_code == 200
    assert duree >= 0.95
