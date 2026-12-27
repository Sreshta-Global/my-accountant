"""Tasks clients create: who sees them, what the tracker gets, and what comes back."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.portal.view import today
from test_portal import PDF, _add, _h, _join, _staff

SOON = (today() + timedelta(days=5)).isoformat()


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as cl:
        yield cl


@pytest.fixture(scope="module")
def admin(c):
    return _staff(c, "admin@sreshta.local")


@pytest.fixture(scope="module")
def key(c, admin):
    return _h(c.post("/api/admin/tracker/key", headers=admin).json()["key"])


@pytest.fixture(scope="module")
def co(c, admin):
    return c.post("/api/admin/clients", headers=admin, json={"name": "Tasks Alpha", "gstin": "29TSKAL1234F1Z5"}).json()["id"]


@pytest.fixture(scope="module")
def who(c, admin, co):
    other = c.post("/api/admin/clients", headers=admin, json={"name": "Tasks Beta"}).json()["id"]
    return {"admin": _join(c, _add(c, admin, co, "owner@tasks.example.com", "admin")["invite_key"], mfa=True)[0],
            "staff": _join(c, _add(c, admin, co, "clerk@tasks.example.com", "staff")["invite_key"])[0],
            "beta": _join(c, _add(c, admin, other, "clerk@beta-tasks.example.com", "staff")["invite_key"])[0]}


def make(c, h, co, title="Net worth certificate", files=(), **kw):
    return c.post(f"/api/portal/companies/{co}/tasks", headers=h, data={"title": title, "due_on": SOON, **kw},
                  files=[("files", (n, d)) for n, d in files] or None)


def seen(c, h, co):
    return c.get(f"/api/portal/companies/{co}/home", headers=h).json()["tasks"]


def state(c, key):
    return c.get("/api/tracker/state", headers=key).json()["tasks"]


def tell(c, key, **kw):
    r = c.post("/api/tracker/client-tasks", headers=key, json={"items": [kw]})
    assert r.status_code == 200, r.text


def test_only_for_a_client_the_tracker_shares(c, key, co, who):
    assert c.get(f"/api/portal/companies/{co}/home", headers=who["staff"]).json()["tasks_on"] is False
    assert make(c, who["staff"], co).status_code == 409
    c.put("/api/tracker/clients/701", headers=key, json={"pan": "TSKAL1234F", "items": []})
    assert c.get(f"/api/portal/companies/{co}/home", headers=who["staff"]).json()["tasks_on"] is True


def test_what_is_refused(c, co, who):
    h = who["staff"]
    assert make(c, h, co, title="  ").status_code == 400
    assert make(c, h, co, title="x" * 201).status_code == 400
    assert make(c, h, co, details="x" * 1001).status_code == 400
    assert make(c, h, co, due_on=(today() - timedelta(days=1)).isoformat()).status_code == 400
    assert make(c, h, co, files=[("a.exe", b"MZ")]).status_code == 400
    assert make(c, who["beta"], co).status_code == 404
    assert seen(c, h, co) == []


def test_from_the_client_to_the_tracker_and_back(c, admin, key, co, who):
    r = make(c, who["staff"], co, details="For the bank\x07 loan", files=[("sheet.pdf", PDF), ("same.pdf", PDF)])
    assert r.status_code == 200, r.text
    tid = r.json()["id"]
    own = make(c, who["admin"], co, title="Owner's own").json()["id"]
    assert [t["id"] for t in seen(c, who["staff"], co)] == [tid]
    assert [t["id"] for t in seen(c, who["admin"], co)] == [own, tid]
    level = lambda lv: [t["id"] for t in c.get(f"/api/clients/{co}/portal/preview?level={lv}", headers=admin).json()["tasks"]]  # noqa: E731
    assert (level("staff"), level("admin")) == ([tid], [own, tid])

    got = state(c, key)[0]
    f = got["files"][0]
    assert (got["id"], got["client"], got["details"], got["due_on"], got["cancelled"], len(got["files"])) == (tid, 701, "For the bank loan", SOON, False, 1)
    assert c.get(f"/api/tracker/client-tasks/{tid}/files/{f['id']}", headers=key).content == PDF
    assert c.get(f"/api/tracker/client-tasks/{own}/files/{f['id']}", headers=key).status_code == 404
    assert c.get(f"/api/portal/task-files/{f['id']}", headers=who["staff"]).content == PDF
    assert c.get(f"/api/portal/task-files/{f['id']}", headers=who["beta"]).status_code == 404
    assert c.get(f"/api/portal-task-files/{f['id']}", headers=admin).content == PDF
    assert c.post(f"/api/portal/tasks/{own}/cancel", headers=who["staff"]).status_code == 404
    assert c.post(f"/api/portal/tasks/{own}/files", headers=who["staff"], files=[("files", ("a.pdf", PDF))]).status_code == 404

    tell(c, key, id=tid, status="data_awaited", due_on="2030-01-01", note="Send the bank letter", ref_number="hidden")
    t = seen(c, who["staff"], co)[0]
    assert (t["stage"], t["due_on"], t["note"], t["ref_number"]) == ("you", "2030-01-01", "Send the bank letter", None)
    assert c.post(f"/api/portal/tasks/{tid}/cancel", headers=who["staff"]).status_code == 409
    assert c.post(f"/api/portal/tasks/{tid}/files", headers=who["staff"], files=[("files", ("letter.pdf", PDF + b"2"))]).json() == {"added": 1}
    assert len(next(x for x in state(c, key) if x["id"] == tid)["files"]) == 2
    tell(c, key, id=tid, status="completed", completed_on="2026-12-27", ref_number="UDIN 1")
    t = seen(c, who["staff"], co)[0]
    assert (t["stage"], t["completed_on"], t["ref_number"], t["note"]) == ("done", "2026-12-27", "UDIN 1", None)
    assert tid not in [x["id"] for x in state(c, key)]
    assert c.post(f"/api/portal/tasks/{tid}/files", headers=who["staff"], files=[("files", ("a.pdf", PDF))]).status_code == 409


def test_cancelling(c, key, co, who):
    h = who["staff"]
    a, b = (make(c, h, co, title=x).json()["id"] for x in ("One", "Two"))
    for i in (a, b):
        assert c.post(f"/api/portal/tasks/{i}/cancel", headers=h).status_code == 200
        tell(c, key, id=i, status="not_started")  # sent before the tracker knew
    assert {t["id"]: t["stage"] for t in seen(c, h, co)}[a] == "cancelled"
    assert [t["cancelled"] for t in state(c, key) if t["id"] in (a, b)] == [True, True]
    tell(c, key, id=a, status="cancelled")
    tell(c, key, id=b, status="wip")  # someone had started
    got = {t["id"]: t["stage"] for t in seen(c, h, co)}
    assert (got[a], got[b]) == ("cancelled", "progress")
    tell(c, key, id=b, status="closed")
    assert {t["id"]: t["stage"] for t in seen(c, h, co)}[b] == "closed"
    tell(c, key, id=999999, status="wip")


def test_it_goes_with_the_client(c, admin, co, who):
    r = c.post(f"/api/admin/clients/{co}/delete", headers=admin, json={"confirm_name": "Tasks Alpha"})
    assert r.status_code == 200, r.text
    assert r.json()["deleted"]["client_tasks"] >= 4
