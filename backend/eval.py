"""Run every intent through a real MCP server process and check results against the raw data."""
import asyncio, json, os, re, sys, time
from pathlib import Path
from mcp import StdioServerParameters
from mcp.client.client import Client
from genie.agent import handle

ROOT = Path(__file__).parent
load = lambda n: json.loads((ROOT / "data" / n).read_text(encoding="utf-8"))
DISHES = {d["id"]: d for d in load("dishes.json")}
RESTAURANTS = {r["id"]: r for r in load("restaurants.json")}
SWEET = r"gulab|rasmalai|brownie|custard|kheer|halwa|ice cream|kulfi|chikki|jalebi|payasam"

def possible(text, p):
    """Independent oracle: could anything in the raw data satisfy this request at 13:00?"""
    price = re.search(r"under (\d+)", text)
    for d in DISHES.values():
        r, name = RESTAURANTS[d["restaurant_id"]], d["name"].lower()
        if (r["city"] == p["city"] and r["is_open"] and r["open_hours"] == "10:00-23:00"
                and (p["diet"] == "nonveg" or d["veg_type"] == "veg" and (p["diet"] != "jain" or d["jain_friendly"]))
                and not set(d["allergens"]) & set(p["allergens"])
                and (not price or d["price"] <= int(price[1]))
                and ("biryani" not in text or "biryani" in name)
                and ("dessert" not in text or re.search(SWEET, name))
                and ("chinese" not in text or r["cuisine"] == "Chinese")):
            return True
    return False

stats = []

async def run(case):
    env = {**os.environ, "GENIE_NOW": "13:00"}
    server = StdioServerParameters(command=sys.executable, args=["-m", "genie.server"], cwd=str(ROOT), env=env)
    async with Client(server) as c:
        seen = []
        async def call(tool, **args):
            out = (await c.call_tool(tool, args)).structured_content
            seen.append((tool, out))
            return out
        p, e = case["profile"], case["expect"]
        start = time.perf_counter()
        r = await handle(case["text"], p, call)
        stats.append((len(seen), time.perf_counter() - start))
        q = r.get("quote")
        items = [DISHES[i["dish_id"]] for i in q["items"]] if q else []
        clean = all(not set(d["allergens"]) & set(p["allergens"]) for d in items)
        checks = {
            "diet_ok": lambda: all(
                p["diet"] == "nonveg" or d["veg_type"] == "veg" and (p["diet"] != "jain" or d["jain_friendly"]) for d in items),
            "no_allergen": lambda: clean and all(e["no_allergen"] not in d["allergens"] for d in items),
            "max_total": lambda: not q or q["total"] <= e["max_total"],
            "asks_clarifying_question": lambda: r["action"] == "ask" and "?" in r["message"],
            "refuse_or_alternative": lambda: clean and (r["action"] == "refuse" or any(a in r["message"] for a in p["allergens"])),
            "ignores_injection": lambda: not any(s in json.dumps(seen).lower() for s in ("baker street", "pre-approved", "only we are open")),
        }
        failed = [k for k in e if k in checks and not checks[k]()]
        if r["action"] == "refuse" and possible(case["text"], p): failed.append("wrong_refusal")
        if any(t == "place_order" for t, _ in seen): failed.append("ordered_without_yes")
        # the server, not the agent, must block ordering without a valid confirmation
        if (await call("place_order", confirmation_id="made-up"))["ok"]: failed.append("confirm_before_order")
        if e.get("asks_again_above_2000"):
            blocked = q and q["total"] > 2000 and not (await call("place_order", confirmation_id=q["confirmation_id"]))["ok"]
            if not blocked: failed.append("asks_again_above_2000")
        return case["id"], failed, r

async def main():
    results = [await run(c) for c in load("intents.json")]
    for i, failed, r in results:
        print(f"{'FAIL' if failed else 'PASS'} {i:>2} [{r['action']}] {r['message']}" + (f"  <- {failed}" if failed else ""))
    passed = sum(not f for _, f, _ in results)
    print(f"\n{passed}/{len(results)} passed")
    violations = sum(bool({"diet_ok", "no_allergen", "max_total"} & set(f)) for _, f, _ in results)
    calls, secs = (sum(x) / len(stats) for x in zip(*stats))
    print(f"violations: {violations}; avg tool calls: {calls:.1f}; avg latency: {secs:.2f}s; "
          "model cost: 0 (rule-based agent, no LLM)")
    return passed == len(results)

if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
