"""Smoke tests: every page renders against demo data without raising."""

from datetime import date
from pathlib import Path

import pytest

st_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = st_testing.AppTest

ROOT = Path(__file__).resolve().parent.parent
PAGES = ["dashboard", "advisor", "transactions", "cards", "budget", "fees", "review", "terms", "settings"]

SCRIPT = """
import sys
sys.path.insert(0, {root!r})
import streamlit as st
from tracker.config import load_config, build_storage
from tracker.repository import Repository
cfg = load_config()
st.session_state.storage = build_storage(cfg)
st.session_state.repo = Repository(st.session_state.storage)
st.session_state.cfg = cfg
st.session_state.me = "Me"
from ui import {page} as page_module
page_module.page()
"""


@pytest.fixture
def demo(tmp_path, monkeypatch):
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    from seed_demo import main

    main(str(tmp_path / "data"), today=date.today())
    monkeypatch.setenv("TRACKER_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("TRACKER_CONFIG_FILE", str(tmp_path / "cfg.json"))
    return tmp_path / "data"


def run(page: str) -> AppTest:
    at = AppTest.from_string(SCRIPT.format(root=str(ROOT), page=page), default_timeout=60)
    return at.run()


@pytest.mark.parametrize("page", PAGES)
def test_page_renders(demo, page):
    at = run(page)
    assert not at.exception, at.exception


def test_advisor_ranks_cards_for_a_merchant(demo):
    at = run("advisor")
    at.text_input[0].input("Uniqlo").run()
    assert not at.exception
    headers = [m.value for m in at.markdown if m.value.startswith("#### 1.")]
    assert headers, "expected a ranked card list"
    assert "Citi Rewards" in headers[0]


def test_add_transaction_from_form(demo):
    at = run("transactions")
    at.text_input(key="add_merchant").input("Cold Storage")
    at.number_input(key="add_amount").set_value(42.5)
    at.run()
    at.button[0].click().run()
    assert not at.exception
    from tracker.repository import Repository
    from tracker.storage import LocalFolderStorage

    merchants = [t.merchant for t in Repository(LocalFolderStorage(demo)).transactions()]
    assert "Cold Storage" in merchants


def test_save_a_new_card_from_terms_page(demo):
    at = run("terms")
    cid = at.selectbox[0].value
    yaml_box = at.text_area(key=f"yaml_{cid}")
    yaml_box.input(yaml_box.value.replace(yaml_box.value.splitlines()[0], "name: My Test Card", 1))
    at.text_input(key=f"newid_{cid}").input("My Test-Card")
    at.run()
    at.button(key=f"savenew_{cid}").click().run()
    assert not at.exception
    from tracker.engine import Engine
    from tracker.repository import Repository
    from tracker.storage import LocalFolderStorage

    eng = Engine.from_repo(Repository(LocalFolderStorage(demo)))
    assert eng.catalog["my_test_card"].name == "My Test Card"


def test_app_remembers_who_is_using_it_in_the_address(demo):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
    at.query_params["me"] = "Spouse"
    at.run()
    assert not at.exception, at.exception
    assert at.session_state.me == "Spouse"
    at.sidebar.selectbox[0].select("Me").run()
    assert at.query_params["me"] == "Me"
