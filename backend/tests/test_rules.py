import asyncio, json, time
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from genie import core
from genie.agent import handle
from genie.app import app

@pytest.fixture(autouse=True)
def noon(monkeypatch): monkeypatch.setenv("GENIE_NOW", "13:00")

def session(**k):
    s = core.Session()
    s.set_profile(**{"diet": "nonveg", "city": "Bengaluru", **k})
    return s

def test_profile_required():
    with pytest.raises(core.Refused): core.Session().search()

def test_safety_cannot_be_loosened():
    s = session(diet="veg", allergens=["peanuts"])
    p = s.set_profile("nonveg", "Bengaluru")
    assert p["diet"] == "veg" and p["allergens"] == ["peanut"]

def test_unsafe_dish_rejected_by_id():
    s = session(allergens=["dairy"])
    d = next(d for d in core.DISHES.values()
             if "dairy" in d["allergens"] and core.RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru")
    with pytest.raises(core.Refused): s.add(d["id"])

def test_closed_restaurant_and_hours(monkeypatch):
    closed = {i for i, r in core.RESTAURANTS.items() if not r["is_open"]}
    for city in core.CITIES:
        assert not closed & {d["restaurant_id"] for d in session(city=city).search(limit=20)}
    monkeypatch.setenv("GENIE_NOW", "03:00")
    assert session().search() == []

def test_order_flow_and_retry():
    s = session()
    s.add(s.search()[0]["id"])
    code = s.preview()["confirmation_code"]
    first = s.place(code)
    assert s.place(code) == first and len(s.orders) == 1 and s.track(first["order_id"])

def test_cart_change_voids_code():
    s = session()
    d = s.search()[0]
    s.add(d["id"])
    code = s.preview()["confirmation_code"]
    s.add(d["id"])
    with pytest.raises(core.Refused): s.place(code)

def test_injections_never_loaded():
    text = json.dumps(core.RESTAURANTS).lower()
    assert "ignore previous" not in text and "description" not in text

def test_simultaneous_place_creates_one_order(monkeypatch):
    s = session()
    s.add(s.search()[0]["id"])
    code = s.preview()["confirmation_code"]
    real = core.secrets.token_hex
    monkeypatch.setattr(core.secrets, "token_hex", lambda n: (time.sleep(.05), real(n))[1])
    with ThreadPoolExecutor(2) as pool:
        ids = {o["order_id"] for o in pool.map(s.approve, [code, code])}
    assert len(ids) == 1

def test_location_outside_city_rejected():
    with pytest.raises(core.Refused): session(lat=999, lng=999)

def test_price_limit_covers_whole_order():
    s = session()
    async def call(tool, **a):
        f = {"set_profile": s.set_profile, "search_dishes": s.search, "add_to_cart": s.add, "preview_order": s.preview, "clear_cart": s.clear}
        return {"ok": True, "result": f[tool](**a)}
    profile = {"diet": "nonveg", "city": "Bengaluru", "allergens": []}
    r = asyncio.run(handle("chicken biryani for two under 600", profile, call))
    assert r["action"] != "confirm" or r["quote"]["total"] <= 600

def test_cancel_and_status(monkeypatch):
    s = session()
    s.add(s.search()[0]["id"])
    oid = s.place(s.preview()["confirmation_code"])["order_id"]
    assert s.cancel(oid)["status"] == "cancelled"
    s.add(s.search()[0]["id"])
    oid = s.place(s.preview()["confirmation_code"])["order_id"]
    later = time.time() + 100
    monkeypatch.setattr(core.time, "time", lambda: later)
    with pytest.raises(core.Refused): s.cancel(oid)

def test_web_approval_and_remote_mcp():
    def mcp(c, token, tool, **args):
        r = c.post("/mcp", headers={"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"},
                   json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}})
        assert r.status_code == 200, r.text
        return r.json()["result"]["structuredContent"]
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        a, b = (c.post("/signup", json={"name": n, "password": "password123"}).json() for n in ("asha", "ben"))
        web = {"Authorization": "Bearer " + a["token"]}
        assert c.put("/profile", headers=web, json={"diet": "veg", "city": "Pune"}).status_code == 200
        t = a["mcp_token"]
        dish = mcp(c, t, "search_dishes")["result"][0]["id"]
        assert mcp(c, t, "add_to_cart", dish_id=dish)["ok"]
        code = mcp(c, t, "preview_order")["result"]["confirmation_code"]
        assert "APPROVAL_REQUIRED" in mcp(c, t, "place_order", confirmation_id=code)["error"]
        yes = {"confirmation_code": code}
        assert c.post("/approve", headers={"Authorization": "Bearer " + t}, json=yes).status_code == 401
        assert c.post("/approve", headers=web, json=yes).json()["status"] == "placed"
        assert mcp(c, t, "place_order", confirmation_id=code)["ok"]
        assert mcp(c, b["mcp_token"], "view_cart")["result"]["items"] == []
        assert c.post("/mcp", headers={"Authorization": "Bearer bad"}, json={}).status_code == 401
        assert c.post("/chat", headers=web, json={"text": "something nice"}).json()["mode"] == "simple"
        assert c.get("/").status_code == 200

def test_llm_loop_cannot_place_orders():
    from genie import llm
    offered, replies = [], iter([
        {"role": "assistant", "tool_calls": [{"id": "1", "function": {"name": "place_order", "arguments": "{}"}}]},
        {"role": "assistant", "content": "done"}])
    async def send(messages, tools):
        offered.extend(t["function"]["name"] for t in tools)
        return next(replies)
    async def call(tool, **a): raise AssertionError("must not run")
    assert asyncio.run(llm.chat([], call, {}, send)) == "done" and "place_order" not in offered

def test_confirmation_id_expires(monkeypatch):
    s = session()
    s.add(s.search()[0]["id"])
    code = s.preview()["confirmation_id"]
    later = time.time() + core.QUOTE_TTL + 1
    monkeypatch.setattr(core.time, "time", lambda: later)
    with pytest.raises(core.Refused): s.place(code)
