"""ROC: changing what was passed. A Super Admin does it, the others are sent to their reporting partner. Made-up names."""

from datetime import date

from tests.test_roc import c, person  # noqa: F401
from tests.test_roc_lock import decide, ok, record, transfer, w  # noqa: F401
from tests.test_roc_work import PDF, ago, fill

WHY = "The bank asked for a correction"


def refused(c, w, url, body):  # noqa: F811
    for who in ("make", "okay"):
        r = c.put(url, headers=w[who], json=body)
        assert r.status_code == 403 and "Contact your reporting partner" in r.json()["detail"], r.text


def resolution(c, w, key, values, who="board"):  # noqa: F811
    i = ok(c.post(f"/api/roc/clients/{w['co']}/resolutions", headers=w["make"], json={"who": who, "key": key}))["id"]
    url = f"/api/roc/resolutions/{i}"
    r = ok(c.get(url, headers=w["see"]))["res"]
    ok(c.put(url, headers=w["make"], json={**r, "values": {**r["values"], **values}}))
    return url


def test_a_meeting(c, w):  # noqa: F811
    url = resolution(c, w, "own", {})
    d = ok(c.get(url, headers=w["see"]))
    ok(c.put(url, headers=w["make"], json={**d["res"], "title": "Buying a van", "text": "RESOLVED THAT a van is bought for the Company."}))
    mid = ok(c.post(f"{url}/board/meeting", headers=w["make"], json={"on": ago(30)}))["meeting"]
    fill(c, w, mid)
    ok(c.post(f"{url}/board/decide", headers=w["okay"], json={"really": True}))
    m = f"/api/roc/meetings/{mid}"
    d = ok(c.get(m, headers=w["see"]))
    body = {"on": d["on"], "data": {**d["data"], "place": "9 New Street", "end": "12:45"}}
    refused(c, w, m, body)
    assert c.put(m, headers=w["admin"], json=body).status_code == 400  # the reason
    ok(c.put(m, headers=w["admin"], json={**body, "why": WHY}))
    d = ok(c.get(m, headers=w["see"]))
    assert d["held"] and d["data"]["place"] == "9 New Street" and d["edited"]["why"] == WHY
    # not without a quorum
    bad = {**d["data"], "present": [{**p, "how": "absent"} for p in d["data"]["present"]]}
    assert "quorum" in c.put(m, headers=w["admin"], json={"on": d["on"], "data": bad, "why": WHY}).json()["detail"]
    # the words of the minutes go to the resolution
    items = [{**y, "resolution": "RESOLVED THAT two vans are bought for the Company."} if y["work"] else y for y in d["data"]["items"]]
    ok(c.put(m, headers=w["admin"], json={"on": d["on"], "data": {**d["data"], "items": items}, "why": WHY}))
    x = ok(c.get(url, headers=w["see"]))
    assert "two vans" in x["text"] and x["drift"] and x["marks"] == {"board": "passed"}
    # also when the signed minutes are kept, and on another day
    ok(c.post(f"{m}/files", headers=w["make"], files={"file": ("m.pdf", PDF, "application/pdf")}))
    d = ok(c.get(m, headers=w["see"]))
    ok(c.put(m, headers=w["admin"], json={"on": ago(29), "data": d["data"], "why": WHY}))
    d, x = ok(c.get(m, headers=w["see"])), ok(c.get(url, headers=w["see"]))
    assert d["on"] == ago(29) and d["held"] and x["begins"] == ago(29) and x["marks"] == {"board": "passed"} and "two vans" in x["text"]
    assert c.put(m, headers=w["admin"], json={"on": ago(-3), "data": d["data"], "why": WHY}).status_code == 400
    # taking it back is an edit too
    for path in (f"{m}/undo", f"{url}/undo"):
        assert c.post(path, headers=w["okay"], json={"reason": "Wrong"}).status_code == 403


def test_a_resolution_with_an_entry(c, w):  # noqa: F811
    url = resolution(c, w, "auditors_first", {"firm": "Sample Rao and Co", "frn": "000001S"})
    d = ok(c.get(url, headers=w["see"]))
    ok(c.post(f"{url}/board/meeting", headers=w["make"], json={"on": ago(25)}))
    mid = ok(c.get(url, headers=w["see"]))["board"]["id"]
    fill(c, w, mid)
    ok(c.post(f"{url}/board/decide", headers=w["okay"], json={"really": True}))
    d = ok(c.get(url, headers=w["see"]))
    assert d["entered"] and d["locked"]
    form = next((x for x in d["forms"]), None)
    if form:
        ok(c.put(f"/api/roc/clients/{w['co']}/done", headers=w["okay"], json={"key": form["key"], "on": ago(1), "srn": "AB1"}))
    body = {**d["res"], "values": {**d["res"]["values"], "firm": "Sample Iyer and Co"}}
    assert "Sample Iyer" in ok(c.post(f"{url}/preview", headers=w["admin"], json=body))["text"]
    refused(c, w, url, body)
    ok(c.put(url, headers=w["admin"], json={**body, "edit_reason": WHY}))
    d = ok(c.get(url, headers=w["see"]))
    assert "Sample Iyer" in d["text"] and "Sample Rao" not in d["text"] and d["entered"] and d["marks"]["board"] == "passed" and d["cancelled"] is None
    assert not form or d["forms"][0]["done"]["srn"] == "AB1"  # the mark of the form goes along
    assert "Sample Iyer" in ok(c.get(f"/api/roc/meetings/{mid}", headers=w["see"]))["told"][-1]["resolution"]
    assert "Sample Iyer" in str(record(c, w))


def test_by_circulation(c, w):  # noqa: F811
    url = resolution(c, w, "gst", {})
    d = ok(c.get(url, headers=w["see"]))
    vals = {a["key"]: d["directors"][:1] if a["kind"] == "signers" else d["directors"][0] if a["kind"] == "person" else "Something" for a in d["asked"] if a["need"] or a["kind"] == "signers"}
    ok(c.put(url, headers=w["make"], json={**d["res"], "how": "circulation", "values": {**d["res"]["values"], **vals}}))
    sent = {"sent_on": ago(9), "reply_by": None, "no": "", "why": "", "replies": [{"who": i, "vote": "yes", "on": ago(7)} for i in d["directors"]]}
    ok(c.put(f"{url}/circulation", headers=w["make"], json=sent))
    ok(c.post(f"{url}/own/decide", headers=w["okay"], json={"really": True}))
    d = ok(c.get(url, headers=w["see"]))
    now = {**d["circ"], "replies": [{**r, "on": ago(6)} for r in d["circ"]["replies"]]}
    refused(c, w, f"{url}/circulation", now)
    ok(c.put(f"{url}/circulation", headers=w["admin"], json={**now, "edit_reason": WHY}))
    assert ok(c.get(url, headers=w["see"]))["begins"] == ago(6)
    # by what is typed it is not passed any more: nothing changes
    lost = {**now, "replies": [{**r, "vote": "no"} for r in now["replies"]]}
    assert c.put(f"{url}/circulation", headers=w["admin"], json={**lost, "edit_reason": WHY}).status_code == 400
    d = ok(c.get(url, headers=w["see"]))
    assert d["marks"] == {"own": "passed"} and d["begins"] == ago(6)
    ok(c.put(url, headers=w["admin"], json={**d["res"], "text": "RESOLVED THAT the Company registers under GST at once.", "edit_reason": WHY}))
    assert "at once" in ok(c.get(url, headers=w["see"]))["text"]


def test_a_transfer(c, w):  # noqa: F811
    url, mid = transfer(c, w)
    decide(c, w, url, mid)
    d = ok(c.get(url, headers=w["see"]))
    ok(c.put(f"/api/roc/clients/{w['co']}/done", headers=w["okay"], json={"key": f"certs:{d['event']}", "on": ago(1)}))
    refused(c, w, url, {**d["deal"], "shares": 150})
    ok(c.put(url, headers=w["admin"], json={**d["deal"], "shares": 150, "edit_reason": WHY}))
    x = ok(c.get(url, headers=w["see"]))
    assert x["event"] != d["event"] and x["decided"] == "approved" and x["given"] == ago(1) and "150" in x["meeting"]["told"]["resolution"]
    assert sum(h[2] for h in x["holders"]) == 10000 and next(h for h in x["holders"] if "Nisha" in h[0])[2] == 150
    # what the record does not have changes the papers only
    ok(c.put(url, headers=w["admin"], json={**x["deal"], "by": w["b"], "edit_reason": WHY}))
    assert ok(c.get(url, headers=w["see"]))["event"] == x["event"]


def test_an_appointment_and_a_leaving(c, w):  # noqa: F811
    i = ok(c.post(f"/api/roc/clients/{w['co']}/appointments", headers=w["make"]))["id"]
    url = f"/api/roc/appointments/{i}"
    seat = {**ok(c.get(url, headers=w["see"]))["seat"], "how": "additional", "article": "52", "who": w["n"], "dir2_on": ago(22), "dir8_on": ago(22), "mbp_on": ago(22)}
    ok(c.put(url, headers=w["make"], json=seat))
    mid = ok(c.post(f"{url}/board/meeting", headers=w["make"], json={"on": ago(20)}))["meeting"]
    decide(c, w, url, mid, "board/decide")
    refused(c, w, url, {**seat, "start": ago(15)})
    ok(c.put(url, headers=w["admin"], json={**seat, "start": ago(15), "edit_reason": WHY}))
    d = ok(c.get(url, headers=w["see"]))
    assert d["since"] == ago(15) and d["marks"] == {"board": "passed"} and d["locked"]
    day = date.fromisoformat(ago(15)).strftime("%d %B %Y").lstrip("0")
    assert day in d["board"]["told"]["resolution"]
    # the meeting on another day: the appointment goes along, the day it counts from stays
    m = ok(c.get(f"/api/roc/meetings/{mid}", headers=w["see"]))
    ok(c.put(f"/api/roc/meetings/{mid}", headers=w["admin"], json={"on": ago(19), "data": m["data"], "why": WHY}))
    d = ok(c.get(url, headers=w["see"]))
    assert d["board"]["on"] == ago(19) and d["since"] == ago(15) and d["marks"] == {"board": "passed"}
    # leaves
    j = ok(c.post(f"/api/roc/clients/{w['co']}/leavings", headers=w["make"]))["id"]
    url = f"/api/roc/leavings/{j}"
    seat = {**ok(c.get(url, headers=w["see"]))["seat"], "how": "resign", "who": w["n"], "letter_on": ago(9), "received_on": ago(8), "ends": ago(8), "bank": "no", "portals": "no"}
    ok(c.put(url, headers=w["make"], json=seat))
    ok(c.post(f"{url}/enter", headers=w["okay"], json={"really": True}))
    refused(c, w, url, {**seat, "ends": ago(7)})
    ok(c.put(url, headers=w["admin"], json={**seat, "ends": ago(7), "edit_reason": WHY}))
    d = ok(c.get(url, headers=w["see"]))
    assert d["last"] == ago(7) and d["marks"]["entry"] == "passed"
    assert d["edited"]["by"]
