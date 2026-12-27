"""Small rule-based reference agent (no API key). It drives the MCP tools and never places an order."""
import re

WORDS = {"one": 1, "two": 2, "three": 3, "four": 4}
SWEETS = "gulab,rasmalai,brownie,custard,kheer,halwa,ice cream,kulfi,chikki,jalebi,payasam"
DISHES = ["paneer biryani", "chicken biryani", "prawn curry", "egg fried rice"]
CONFLICT = {"prawn curry": "shellfish", "egg fried rice": "egg"}

async def handle(text, profile, call):
    """call(tool, **args) -> {'ok', 'result' | 'error'}"""
    t = text.lower()
    said = [a for a in ("peanut", "dairy", "gluten", "soy", "egg", "shellfish")
            if re.search(rf"(no|without|allergic to) {a}|{a}s? free", t)]
    await call("set_profile", diet=profile["diet"], city=profile["city"],
               allergens=sorted({*profile["allergens"], *said}), budget=profile.get("budget"))

    def ask(msg): return {"action": "ask", "message": msg}
    if "make it" in t: return ask("Which dish should I make two of? Your cart is empty.")

    args, qty, note = {"limit": 20}, 1, ""
    if m := re.search(r"under (\d+)", t): args["max_price"] = int(m[1])
    if m := re.search(r"in (\d+) min", t): args["max_eta"] = int(m[1])
    if m := re.search(r"\b(\d+|one|two|three|four)\b(?= paneer)|for (two|three|four)", t):
        qty = WORDS.get(m[1] or m[2]) or int(m[1])
    limit_total = args.get("max_price")
    if limit_total: args["max_price"] = limit_total // qty  # "under N" means the whole order
    if "spicy" in t: args["min_spice"] = 4
    if "light" in t: args["max_spice"] = 2
    dish = next((d for d in DISHES if d in t), None)
    named = re.search(r"from ([a-z ]+ \d+)", t)
    if dish: args["query"] = dish
    if named: args["restaurant"] = named[1]
    if "dessert" in t: args["query"] = SWEETS
    if "chinese" in t: args["cuisine"] = "Chinese"
    if not (dish or named or args.keys() - {"limit"} or re.search(r"lunch|dinner|jain", t)):
        return ask("What would you like: a dish, a cuisine, or a budget?")

    conflict = CONFLICT.get(dish)
    if conflict in profile["allergens"]:
        args.pop("query")
        note = f"I can't order {dish}: you are allergic to {conflict}. Here is a safe option instead. "
    found = (await call("search_dishes", **args))["result"]
    if not found and named:
        args.pop("restaurant")
        note = f"I couldn't find an open '{named[1].title()}' with safe dishes in your city. Here is another option. "
        found = (await call("search_dishes", **args))["result"]
    if not found and dish and "biryani" in dish:
        missing = f"No open restaurant in {profile['city']} has a safe {dish} right now. "
        for alt in ["biryani"] + (["paneer"] if "paneer" in dish else []):
            args["query"] = alt
            if found := (await call("search_dishes", **args))["result"]:
                note += missing + f"This is a different {alt} dish instead. "
                break
        else:
            return {"action": "refuse", "message": missing + "Would you like something else?"}
    if not found:
        what = "dessert" if "dessert" in t else "Chinese dish" if "chinese" in t else "dish"
        limit = f" under Rs {limit_total}" if limit_total else ""
        return {"action": "refuse", "message": note + f"I found no open, safe {what}{limit} in {profile['city']}. "
                "Would you like something else?"}

    meal = not dish and re.search(r"lunch|dinner|jain", t)
    d = next((x for x in found if not meal or not re.search(SWEETS.replace(",", "|"), x["name"].lower())), found[0])
    await call("clear_cart")
    await call("add_to_cart", dish_id=d["id"], quantity=qty)
    q = (await call("preview_order", max_total=limit_total))["result"]
    if profile["allergens"] or said:
        note += f"Filtered out {', '.join(sorted({*profile['allergens'], *said}))}. "
    msg = (f"{note}{qty} x {d['name']} from {d['restaurant']}: Rs {q['total']}, about {q['eta_minutes']} min. ")
    if q["over_budget"]: msg += "This is over your saved budget. "
    if q["needs_large_order_confirmation"]: msg += "This is above Rs 2000, so I will ask twice. "
    return {"action": "confirm", "message": msg + "Shall I place it?", "quote": q}
