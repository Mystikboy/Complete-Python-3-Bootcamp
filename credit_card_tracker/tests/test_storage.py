import json
from datetime import date

from tracker.models import Transaction
from tracker.repository import Repository
from tracker.storage import LocalFolderStorage, OneDriveGraphStorage, merge_records


def test_merge_newest_wins_and_keeps_both_sides():
    a = [{"id": "1", "v": "old", "updated_at": "2026-01-01"}, {"id": "2", "v": "x", "updated_at": "2026-01-01"}]
    b = [{"id": "1", "v": "new", "updated_at": "2026-02-01"}, {"id": "3", "v": "y", "updated_at": "2026-01-05"}]
    merged = {r["id"]: r["v"] for r in merge_records(a, b)}
    assert merged == {"1": "new", "2": "x", "3": "y"}


def test_two_people_saving_keep_each_others_changes(tmp_path):
    me, spouse = Repository(LocalFolderStorage(tmp_path)), Repository(LocalFolderStorage(tmp_path))
    me.transactions()
    spouse.transactions()  # both loaded an empty file
    me.upsert(Transaction(txn_date=date(2026, 12, 1), amount=10, merchant="A", card_id=""))
    spouse.upsert(Transaction(txn_date=date(2026, 12, 2), amount=20, merchant="B", card_id=""))
    fresh = Repository(LocalFolderStorage(tmp_path))
    assert sorted(t.merchant for t in fresh.transactions()) == ["A", "B"]


def test_delete_is_a_tombstone_that_syncs(tmp_path):
    repo = Repository(LocalFolderStorage(tmp_path))
    t = Transaction(txn_date=date(2026, 12, 1), amount=10, merchant="A", card_id="")
    repo.upsert(t)
    repo.delete(t)
    assert Repository(LocalFolderStorage(tmp_path)).transactions() == []


def test_onedrive_conflict_copies_are_merged_and_archived(tmp_path):
    store = LocalFolderStorage(tmp_path)
    store.save("transactions", [{"id": "1", "updated_at": "2026-01-01"}])
    (tmp_path / "transactions-LAPTOP-SPOUSE.json").write_text(
        json.dumps({"records": [{"id": "2", "updated_at": "2026-01-02"}]}))
    assert {r["id"] for r in store.load("transactions")} == {"1", "2"}
    store.save("transactions", [])
    assert not (tmp_path / "transactions-LAPTOP-SPOUSE.json").exists()
    assert {r["id"] for r in json.loads((tmp_path / "transactions.json").read_text())["records"]} == {"1", "2"}


class FakeResp:
    def __init__(self, status, payload=None, content=b""):
        self.status_code, self._payload, self.content, self.text = status, payload or {}, content, ""

    def json(self):
        return self._payload


class FakeGraph:
    """Pretends to be OneDrive: one file, eTags, and a concurrent edit on the first PUT."""

    def __init__(self):
        self.doc = {"records": [{"id": "theirs", "updated_at": "2026-01-01"}]}
        self.etag = "v1"
        self.puts = 0

    def get(self, url, headers=None, timeout=None):
        if url.endswith(":/content"):
            return FakeResp(200, content=json.dumps(self.doc).encode())
        return FakeResp(200, {"eTag": self.etag})

    def put(self, url, headers=None, data=None, timeout=None):
        self.puts += 1
        if self.puts == 1:  # spouse saved in between -> 412
            self.doc["records"].append({"id": "spouse", "updated_at": "2026-01-03"})
            self.etag = "v2"
            return FakeResp(412)
        assert headers["If-Match"] == self.etag
        self.doc = json.loads(data)
        self.etag = "v3"
        return FakeResp(200, {"eTag": "v3"})


def test_onedrive_graph_retries_and_merges_on_conflict():
    fake = FakeGraph()
    store = OneDriveGraphStorage("CardTracker", lambda: "token", session=fake)
    merged = store.save("transactions", [{"id": "mine", "updated_at": "2026-01-04"}])
    assert {r["id"] for r in merged} == {"theirs", "spouse", "mine"}
    assert fake.puts == 2
