"""Zoho API allowance per company: a reading run may use the day's allowance less 10%, less what the app used today."""

from types import SimpleNamespace

from app.audit.fetch import OutOfCalls, Reader
from app.zoho import usage


def _org(oid, calls=None):
    return SimpleNamespace(id=oid, firm_id=1, zoho_calls=calls, locations=None)


def test_budget_from_allowance_and_today_use():
    o = _org(990001)
    assert usage.run_budget(o) == usage.DEFAULT_RUN  # not set: as before
    o.zoho_calls = {"limit": 20000}
    assert usage.run_budget(o) == 18000
    usage.add(o.id, 500)
    assert usage.used_today(o) == 500 and usage.run_budget(o) == 17500
    usage.save(o)
    assert o.zoho_calls["used"] == 500 and o.zoho_calls["limit"] == 20000 and o.zoho_calls["day"] == usage.today()
    # a saved count from another day doesn't count
    o2 = _org(990002, {"limit": 2000, "day": "2000-01-01", "used": 1999})
    assert usage.run_budget(o2) == 1800
    o3 = _org(990003, {"limit": 2000, "day": usage.today(), "used": 1900})
    assert usage.run_budget(o3) == 0


class _Z:
    def __init__(self):
        self.calls = 0

    def get(self, *_a, **_k):
        self.calls += 1
        return {}

    def get_all(self, *_a, **_k):
        self.calls += 1
        return []


def test_reader_stops_at_allowance(monkeypatch):
    o = _org(990004, {"limit": 1000})
    db = SimpleNamespace(scalars=lambda *_: [])
    rd = Reader(db, o, _Z())
    assert rd.budget == 900 and rd.limited
    rd._pace = lambda: None
    rd.z.calls = 900
    try:
        rd._call(rd.z.get, "/x")
        raise AssertionError("should stop")
    except OutOfCalls as e:
        assert "allowance" in str(e)
    plain = Reader(db, _org(990005), _Z())
    assert plain.budget == usage.DEFAULT_RUN and not plain.limited


def test_out_of_calls_while_listing_is_partial_not_failed():
    from datetime import date
    o = _org(990006)
    db = SimpleNamespace(scalars=lambda *_: [])
    rd = Reader(db, o, _Z(), budget=1)
    rd._pace = lambda: None
    rd.z.calls = 1
    assert rd.listing("invoice", date(2026, 4, 1), date(2026, 4, 30)) == []
    assert rd.stopped and rd.pending == 1
    assert rd.contacts("vendor") == {} and rd.pending == 2
    assert rd.listing("bill", date(2026, 4, 1), date(2026, 4, 30)) == [] and rd.pending == 3


def test_zoho_timeout_ends_run_as_partial():
    import httpx
    from datetime import date

    class _Slow(_Z):
        def get_all(self, *_a, **_k):
            raise httpx.ReadTimeout("The read operation timed out")

    db = SimpleNamespace(scalars=lambda *_: [])
    rd = Reader(db, _org(990007), _Slow())
    rd._pace = lambda: None
    assert rd.listing("invoice", date(2026, 4, 1), date(2026, 4, 30)) == []
    assert "Run again" in rd.stopped and rd.pending == 1


def test_client_retries_a_timed_out_read_but_not_a_write(monkeypatch):
    import httpx
    import pytest
    from app.zoho import client as zc

    seen = {"GET": 0, "POST": 0}

    def handler(req):
        seen[req.method] += 1
        if req.method == "POST" or seen["GET"] == 1:
            raise httpx.ReadTimeout("The read operation timed out", request=req)
        return httpx.Response(200, json={"code": 0, "invoices": []})

    monkeypatch.setattr(zc, "TRANSPORT", httpx.MockTransport(handler))
    monkeypatch.setattr(zc.time, "sleep", lambda *_: None)
    z = zc.ZohoClient.__new__(zc.ZohoClient)
    z.conn = SimpleNamespace(api_domain="https://www.zohoapis.in")
    z.zoho_org_id, z.calls, z.org_id = "1", 0, None
    z.token = lambda force=False: "t"
    assert z.get("/invoices") == {"code": 0, "invoices": []} and seen["GET"] == 2
    with pytest.raises(httpx.ReadTimeout):
        z.post("/invoices", {})
    assert seen["POST"] == 1
