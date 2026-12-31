"""What the work tracker holds of a client goes into its GST registration, and never over an answer."""

import pytest

from app.registration import form, known
from test_portal import _add, _join
from test_registration import ANSWERS, admin, c, get, key  # noqa: F401

K = {"entity": "Private Limited Company", "cin": "U74999KA2014PTC012345", "email": "info@eco.example", "mobile": "9845000001", "has_gstin": False,
     "address": "No. 12, 3rd Main, Sample Nagar, Bengaluru, Karnataka - 560 001",
     "people": [{"name": "Anil Sample", "din": "01234567", "pan": "ABCPS1234K", "father": None, "dob": "1980-05-04", "gender": "Male", "mobile": None, "email": None, "address": None, "signs": True},
                {"name": "Sunita Sample", "din": "07654321", "pan": None, "father": None, "dob": None, "gender": None, "mobile": None, "email": None, "address": None, "signs": False}]}


def test_empty_answers_are_filled():
    d, said = known.fill(form.blank(), K)
    assert (d["entity"], d["cin"], d["mobile"], d["email"], d["state"]) == ("company", K["cin"], "9845000001", "info@eco.example", "Karnataka")
    assert d["address"] == {"unit": "No. 12", "floor": "", "building": "", "road": "3rd Main", "locality": "Sample Nagar", "city": "Bengaluru", "district": "", "pin": "560001"}
    assert [(p["id"], p["name"], p["din"], p["role"], p["signs"]) for p in d["people"]] == [("p1", "Anil Sample", "01234567", "Director", True), ("p2", "Sunita Sample", "07654321", "Director", False)]
    assert said == ["Type of entity", "CIN", "Mobile", "Email", "Address", "Anil Sample", "Sunita Sample"]
    form.DetailsIn(**d)
    assert known.fill(d, K) == (d, []) and known.fill(form.blank(), None) == (form.blank(), [])


def test_an_answer_is_never_written_over():
    mine = form.clean(form.DetailsIn(**{**ANSWERS, "entity": "company", "cin": "", "people": [{"id": "p4", "name": "ANIL  SAMPLE", "mobile": "9000000009", "signs": True}, {"id": "p5", "name": "Someone Else"}]}))
    d, said = known.fill(mine, K)
    assert said == ["CIN", "Date of birth of ANIL SAMPLE", "Gender of ANIL SAMPLE", "PAN of ANIL SAMPLE", "DIN of ANIL SAMPLE"]
    assert d["email"] == mine["email"] and d["address"] == mine["address"] and [p["name"] for p in d["people"]] == ["ANIL SAMPLE", "Someone Else"]
    assert d["people"][0]["mobile"] == "9000000009" and d["people"][0]["din"] == "01234567" and d["people"][1] == mine["people"][1]
    assert mine["cin"] == ""                                                    # the answers given in are left alone


def test_what_does_not_fit_stays_out():
    d, _ = known.fill(form.blank(), {**K, "has_gstin": True})                    # another place of a business that has a GSTIN
    assert not any(d["address"].values()) and d["state"] == ""
    d, said = known.fill(form.blank(), {**K, "entity": "Partnership Firm"})
    assert d["cin"] == "" and "CIN" not in said and [p["din"] for p in d["people"]] == ["", ""] and d["people"][0]["role"] == "Partner"
    d, said = known.fill(form.blank(), {**K, "people": [], "entity": "Proprietorship"})
    assert [(p["name"], p["signs"], p["role"]) for p in d["people"]] == [("", True, "Proprietor")]
    d["people"][0]["father"] = "Typed first"
    d, _ = known.fill(d, {**K, "people": K["people"][1:]})
    assert [(p["id"], p["name"], p["father"], p["signs"]) for p in d["people"]] == [("p1", "Sunita Sample", "Typed first", True)]


@pytest.mark.parametrize("name,entity", [("LLP", "llp"), ("Limited Liability Partnership", "llp"), ("Partnership Firm", "partnership"), ("One Person Company", "opc"), ("Public Limited Company", "company"),
                                         ("Individual", "proprietor"), ("HUF", "huf"), ("Society", "trust"), ("AOP / BOI", "trust"), ("Government Body", "government")])
def test_entity_types_of_the_tracker(name, entity):
    assert known.fill(form.blank(), {**K, "entity": name})[0]["entity"] == entity


@pytest.mark.parametrize("text,parts,state", [
    ("Flat 4, Sai Residency, MG Road, Whitefield, Bangalore - 560066", {"unit": "Flat 4", "road": "Sai Residency, MG Road", "locality": "Whitefield", "city": "Bangalore", "pin": "560066"}, ""),
    ("5 Ring Road, Karol Bagh, New Delhi 110005", {"unit": "5 Ring Road", "road": "Karol Bagh", "city": "New Delhi", "pin": "110005"}, "Delhi"),
    ("Main Road, Hubli", {"unit": "Main Road", "road": "Hubli", "pin": ""}, ""),
    ("Main Road", {"road": "Main Road", "pin": ""}, "")])
def test_an_address_is_cut_as_well_as_commas_allow(text, parts, state):
    assert known.split_address(text) == (parts, state)


def test_it_comes_from_the_tracker(c, admin, key):  # noqa: F811
    co = c.post("/api/admin/clients", headers=admin, json={"name": "Eco Known LLP", "pan": "AABFK5678L"}).json()["id"]
    owner = _join(c, _add(c, admin, co, "owner@known.example.com", "admin")["invite_key"], mfa=True)[0]
    put = lambda *rows: c.put("/api/tracker/details", headers=key, json={"clients": list(rows)})  # noqa: E731
    row = {"id": 4501, "pan": "AABFK5678L", **K, "entity": "LLP", "cin": "AAB-1234"}
    assert c.get("/api/tracker/state", headers=key).json()["details"] is True
    new = lambda: c.post("/api/registrations", headers=admin, json={"client_id": co}).json()["id"]  # noqa: E731
    before = new()
    assert get(c, admin, before)["filled"] is None and get(c, admin, before)["details"]["cin"] == ""
    assert put(row, {"id": 5, "pan": "ZZZZZ0000Z", "entity": "LLP"}).status_code == 200
    assert get(c, admin, before)["details"]["cin"] == "AAB-1234" and get(c, admin, before)["filled"] is None      # nobody had answered yet
    rid = c.post(f"/api/portal/companies/{co}/registration", headers=owner).json()["id"]
    x = c.get(f"/api/portal/registrations/{rid}", headers=owner).json()["questions"]["details"]
    assert [p["din"] for p in x["people"]] == ["01234567", "07654321"] and x["legal_name"] == "Eco Known LLP"
    # once someone has saved, the empty ones are offered on the page and kept only when a person saves
    r = get(c, admin, before)
    save = lambda d, rev, **kw: c.put(f"/api/registrations/{before}/details", headers=admin, json={"details": d, "rev": rev, **kw})  # noqa: E731
    assert save({**r["details"], "cin": "", "mobile": "9111111111"}, r["rev"]).status_code == 200
    r = get(c, admin, before)
    assert r["details"]["cin"] == "" and r["filled"]["what"] == ["LLPIN"] and r["filled"]["details"]["mobile"] == "9111111111"
    assert put({**row, "email": "new@eco.example"}).status_code == 200 and get(c, admin, before)["details"]["cin"] == ""
    assert save({**r["filled"]["details"], "reg_type": "regular", "premises": "owned"}, r["rev"], confirm=True).status_code == 200
    assert get(c, admin, before)["filled"] is None
    assert put().status_code == 200                                              # no longer in the tracker
    y = get(c, admin, new())
    assert y["details"]["cin"] == "" and y["details"]["people"] == [] and y["filled"] is None
    assert c.put("/api/tracker/details", headers=admin, json={"clients": []}).status_code in (401, 403)
