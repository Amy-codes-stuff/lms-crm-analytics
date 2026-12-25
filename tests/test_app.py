import pytest
from streamlit.testing.v1 import AppTest

import db
import seed


@pytest.fixture
def path(tmp_path):
    p = tmp_path / "test.db"
    seed.build(p)
    return p


def test_cleaning_removes_duplicates_and_standardises_sources():
    clean, report = seed.clean_leads(seed.make_raw_leads())
    assert clean["lead_id"].is_unique
    assert report["duplicates_removed"] == 35
    assert set(clean["source"]) <= set(seed.SOURCES) | {"Unknown"}


def test_integrity_checks_pass(path):
    assert db.quality_checks(path)["failures"].sum() == 0


def test_funnel_never_increases(path):
    funnel = db.query(db.FUNNEL_SQL, db_path=path)["leads"]
    assert funnel.is_monotonic_decreasing


def test_add_and_enroll_lead(path):
    lead_id = db.add_lead("Test User", "t@example.com", "Website", 1, "Priya", db_path=path)
    db.update_stage(lead_id, "Enrolled", db_path=path)
    assert db.quality_checks(path)["failures"].sum() == 0
    with pytest.raises(ValueError):
        db.update_stage(lead_id, "Lost", db_path=path)


def test_bad_input_is_rejected(path):
    with pytest.raises(ValueError):
        db.add_lead("", "nope", "Website", 1, "Priya", db_path=path)
    with pytest.raises(ValueError):
        db.add_lead("Dup", "lead0001@example.com", "Website", 1, "Priya", db_path=path)


@pytest.mark.parametrize("page", ["CRM: Sales pipeline", "LMS: Learning", "Manage leads", "Data quality"])
def test_every_page_renders(page):
    at = AppTest.from_file("../app.py", default_timeout=60).run()
    at.sidebar.radio[0].set_value(page).run()
    assert not at.exception
