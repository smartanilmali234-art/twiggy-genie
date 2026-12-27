import pytest
from fastapi.testclient import TestClient
from genie import core
from genie.app import app

def session(monkeypatch, **k):
    monkeypatch.setenv("GENIE_NOW", "13:00")
    s = core.Session()
    s.set_profile(**{"diet": "veg", "city": "Mumbai", **k})
    return s

def test_menu_marks_blocked_dishes(monkeypatch):
    s = session(monkeypatch, allergens=["dairy"])
    menu = s.full_menu(s.browse()[0]["id"])["dishes"]
    assert all(d["blocked"] for d in menu if "dairy" in d["allergens"])

def test_quantity_changes_and_same_profile_keeps_cart(monkeypatch):
    s = session(monkeypatch)
    d = s.search()[0]["id"]
    assert s.set_quantity(d, 3)["items"][0]["quantity"] == 3
    s.set_profile("veg", "Mumbai")
    assert s.cart == {d: 3}
    assert s.set_quantity(d, 0)["items"] == []

def order(s, **k):
    s.add(s.search()[0]["id"])
    return s.place(s.preview(**k)["confirmation_code"])

def test_coupon_is_applied_by_server(monkeypatch):
    s = session(monkeypatch)
    o = order(s, coupon="welcome10")
    assert o["discount"] == min(sum(i["price"] for i in o["items"]) // 10, 100)

def test_staff_steps_and_review(monkeypatch):
    s = session(monkeypatch)
    oid = order(s)["order_id"]
    with pytest.raises(core.Refused): s.review(oid, 5)
    with pytest.raises(core.Refused): s.advance(oid, "delivered")
    for step in core.STAGES[1:]: s.advance(oid, step)
    assert s.review(oid, 4, "Good")["review"]["rating"] == 4
    with pytest.raises(core.Refused): s.review(oid, 1)

def test_staff_api_needs_key(monkeypatch):
    c = TestClient(app)
    monkeypatch.delenv("STAFF_KEY", raising=False)
    assert c.get("/staff/orders").status_code == 403
    monkeypatch.setenv("STAFF_KEY", "s3cret")
    assert c.get("/staff/orders", headers={"X-Staff-Key": "s3cret"}).status_code == 200

def test_usual_previews_but_never_orders(monkeypatch):
    s = session(monkeypatch)
    order(s)
    assert s.usual()["confirmation_id"] and len(s.orders) == 1

def test_chat_streams_tool_calls(monkeypatch):
    monkeypatch.setenv("GENIE_NOW", "13:00")
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    c = TestClient(app)
    w = {"Authorization": "Bearer " + c.post("/signup", json={"name": "streamer", "password": "password123"}).json()["token"]}
    c.put("/profile", headers=w, json={"diet": "veg", "city": "Pune"})
    r = c.post("/chat/stream", headers=w, json={"text": "something spicy under 300"})
    assert '"tool": "search_dishes"' in r.text and '"reply"' in r.text
