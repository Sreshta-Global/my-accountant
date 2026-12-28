"""The checklist by type of entity that the work tracker shows, sends and downloads."""

from datetime import date

import pytest

from app.registration import form, outline, rules
from test_registration import admin, c, key  # noqa: F401

ON = date(2027, 1, 1)


def d(entity, place="", people=(), reg_type=""):
    premises, _, agreement = place.partition("_")
    return {**form.blank(), "entity": entity, "premises": premises, "agreement": agreement, "reg_type": reg_type, "people": [{"name": n, "signs": s, "member": True} for n, s in people]}


def names(groups, kind):
    return [x["name"] for g in groups if g["kind"] == kind for x in g["items"]]


@pytest.mark.parametrize("entity,has,signs", [
    ("proprietor", ["Photo of the proprietor", "Aadhaar of the proprietor"], []),
    ("huf", ["PAN card of the HUF", "Photo of the Karta"], []),
    ("partnership", ["PAN card of the firm", "Partnership deed", "Photo of each partner", "Aadhaar of the person who signs"], ["Authorisation letter"]),
    ("llp", ["PAN card of the LLP", "Certificate of incorporation", "Photo of each designated partner"], ["Authorisation letter"]),
    ("company", ["Certificate of incorporation", "Photo of each director", "PAN card of each director"], ["Resolution and the signatory's acceptance"]),
    ("opc", ["Certificate of incorporation", "Photo of the director"], ["Authorisation letter"]),
    ("trust", ["Registration certificate or deed", "Photo of each trustee or committee member"], ["Resolution and the signatory's acceptance"]),
    ("government", ["Proof of how the department was set up", "Appointment letter of the Drawing and Disbursing Officer"], ["Authorisation letter"])])
def test_each_entity_has_its_own_list(entity, has, signs):
    g = outline.outline(rules.DEFAULTS, d(entity), ON)
    assert set(has) <= set(names(g, "main")) and names(g, "sign") == signs
    sets = next(x for x in g if x["kind"] == "places")["sets"]
    assert [s["title"] for s in sets] == list(form.PLACES.values()) and all(s["items"] for s in sets)


def test_names_and_the_place_make_it_exact():
    g = outline.outline(rules.DEFAULTS, d("partnership", "consent", [("Anil", True), ("Sunita", False)]), ON)
    assert {"Photo of Anil", "Photo of Sunita", "Aadhaar of Anil"} <= set(names(g, "main")) and "Aadhaar of Sunita" not in names(g, "main")
    assert names(g, "place") == ["Ownership paper in the owner's name"] and names(g, "sign") == ["Owner's consent letter (NOC)", "Authorisation letter"]
    text = outline.text("Sample & Sons", "The Firm", d("partnership", "consent"), g, "Circular X")
    assert "*Place of business: Used with the owner's consent*" in text and "as per Circular X" in text and text.endswith("The Firm")
    assert "Sample &amp; Sons" in outline.html("Sample & Sons", "", d("partnership", "consent"), g, "X", ON)


def test_a_rule_of_the_firm_and_one_for_a_type():
    own = [rules.RuleIn(key="geo", name="Photo of the shop", types=["casual"]).model_dump(mode="json")]
    assert names(outline.outline(own, d("company"), ON), "main") == ["Photo of the shop (Casual only)"]
    assert names(outline.outline(own, d("company", reg_type="casual"), ON), "main") == ["Photo of the shop"]
    assert outline.outline(own, d("company", reg_type="regular"), ON) == []


def test_the_tracker_asks_for_it(c, key, admin):  # noqa: F811
    ask = lambda path="", **kw: c.post(f"/api/tracker/checklist{path}", json={"name": "Not Here Yet LLP", "firm": "The Firm", **kw}, headers=key)  # noqa: E731
    r = ask(entity_name="LLP").json()
    assert r["entity"] == "llp" and r["place"] == "" and "Certificate of incorporation" in r["text"] and "*Place of business*" in r["text"]
    assert r["checked_on"] and r["basis"] and r["basis"] in r["text"] and set(r["choices"]) == {"entity", "reg_type", "place"}
    assert ask(entity_name="Something else").json()["groups"] == [] and ask(entity_name="x", entity="nonsense").status_code == 422
    r = ask(entity_name="LLP", entity="company", place="owned", people=[{"name": "Anil", "signs": True}]).json()
    assert r["entity"] == "company" and "Photo of Anil" in r["text"]
    pdf = ask(".pdf", entity_name="LLP")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and ask(".pdf", entity_name="x").status_code == 400
    assert c.post("/api/tracker/checklist", json={"name": "x"}).status_code == 401
