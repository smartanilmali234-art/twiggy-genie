"""All business and safety rules live here, so no assistant or prompt can skip them."""
import json, math, os, re, secrets, threading, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
load = lambda n: json.loads((DATA / n).read_text(encoding="utf-8"))
# restaurant descriptions hold prompt injections: drop them at load so they can never reach a model
RESTAURANTS = {r["id"]: {k: v for k, v in r.items() if k != "description"} for r in load("restaurants.json")}
DISHES = {d["id"]: d for d in load("dishes.json")}
CITIES = {r["city"] for r in RESTAURANTS.values()}
ALLERGENS = {a for d in DISHES.values() for a in d["allergens"]}
STRICTNESS = {"nonveg": 0, "egg": 1, "veg": 2, "jain": 3}
LARGE_ORDER, MAX_QTY, KMPH = 2000, 20, 20
QUOTE_TTL = 300  # seconds a confirmation id stays valid
STAGES = ["placed", "accepted", "preparing", "ready", "out for delivery", "delivered"]
CLOCK = (30, 60, 120, 135, 180)  # demo seconds at which each stage ends, unless staff take over
COUPONS = {"TWIGGY50": (300, lambda t: 50), "WELCOME10": (0, lambda t: min(t // 10, 100))}
IST = timezone(timedelta(hours=5, minutes=30))

class Refused(Exception):
    pass

def now_minutes():
    t = os.getenv("GENIE_NOW") or datetime.now(IST).strftime("%H:%M")
    return int(t[:2]) * 60 + int(t[3:5])

def is_open(r):
    a, b = (int(x[:2]) * 60 + int(x[3:]) for x in r["open_hours"].split("-"))
    n = now_minutes()
    return r["is_open"] and (a <= n < b if a < b else n >= a or n < b)

def diet_ok(d, diet):
    return {"nonveg": True, "egg": d["veg_type"] != "nonveg",
            "veg": d["veg_type"] == "veg",
            "jain": d["veg_type"] == "veg" and d["jain_friendly"]}[diet]

class Session:
    def __init__(self, needs_approval=False):
        self.needs_approval = needs_approval
        self.profile, self.cart, self.quote, self.orders = None, {}, None, {}
        self._lock = threading.Lock()

    def set_profile(self, diet, city, allergens=(), budget=None, lat=None, lng=None, relax=False):
        diet, city = diet.lower().replace("eggetarian", "egg"), city.title()
        allergens = {a.lower().strip().replace(" ", "_").removesuffix("s") for a in allergens}
        if diet not in STRICTNESS: raise Refused(f"diet must be one of {list(STRICTNESS)}")
        if city not in CITIES: raise Refused(f"we serve only {sorted(CITIES)}")
        if allergens - ALLERGENS: raise Refused(f"unknown allergen; use {sorted(ALLERGENS)}")
        old = self.profile
        if old and not relax:  # only the user, on the website, may loosen safety settings
            allergens |= set(old["allergens"])
            diet = max(diet, old["diet"], key=STRICTNESS.get)
            budget = budget or old["budget"]
        assumed = lat is None or lng is None
        if not assumed:
            near = any(abs(r["lat"] - lat) < 0.5 and abs(r["lng"] - lng) < 0.5
                       for r in RESTAURANTS.values() if r["city"] == city)
            if not near: raise Refused(f"that location is not in {city}")
        if assumed:
            rs = [r for r in RESTAURANTS.values() if r["city"] == city]
            lat, lng = (sum(r[k] for r in rs) / len(rs) for k in ("lat", "lng"))
        same = old and (old["city"], old["diet"], old["allergens"]) == (city, diet, sorted(allergens))
        self.profile = dict(diet=diet, city=city, allergens=sorted(allergens), budget=budget,
                            lat=lat, lng=lng, address_assumed=assumed)
        if not same: self.cart, self.quote = {}, None
        return self.profile

    def _need_profile(self):
        if not self.profile: raise Refused("call set_profile first (diet, city, allergies)")
        return self.profile

    def _problem(self, d):
        p, r = self._need_profile(), RESTAURANTS[d["restaurant_id"]]
        if r["city"] != p["city"]: return "restaurant does not deliver in your city"
        if not is_open(r): return "restaurant is closed"
        if not diet_ok(d, p["diet"]): return f"not suitable for a {p['diet']} diet"
        bad = set(d["allergens"]) & set(p["allergens"])
        if bad: return f"contains {', '.join(sorted(bad))}"

    def eta(self, d):
        p, r = self.profile, RESTAURANTS[d["restaurant_id"]]
        a, b, c, e = map(math.radians, (p["lat"], p["lng"], r["lat"], r["lng"]))
        h = math.sin((c-a)/2)**2 + math.cos(a)*math.cos(c)*math.sin((e-b)/2)**2
        return d["prep_minutes"] + math.ceil(12742 * math.asin(math.sqrt(h)) / KMPH * 60)

    def _view(self, d):
        r = RESTAURANTS[d["restaurant_id"]]
        return {**d, "restaurant": r["name"], "cuisine": r["cuisine"], "eta_minutes": self.eta(d)}

    def search(self, query="", max_price=None, max_eta=None, min_spice=None, max_spice=None,
               cuisine=None, restaurant=None, limit=5):
        self._need_profile()
        alts = [q.split() for q in query.lower().split(",") if q.strip()]
        out = []
        for d in DISHES.values():
            r = RESTAURANTS[d["restaurant_id"]]
            if (self._problem(d)
                or (alts and not any(all(w in d["name"].lower() for w in a) for a in alts))
                or (max_price is not None and d["price"] > max_price)
                or (min_spice and d["spice_level"] < min_spice)
                or (max_spice and d["spice_level"] > max_spice)
                or (cuisine and cuisine.lower() != r["cuisine"].lower())
                or (restaurant and restaurant.lower() not in (r["name"].lower(), r["id"].lower()))):
                continue
            v = self._view(d)
            if max_eta is None or v["eta_minutes"] <= max_eta: out.append(v)
        out.sort(key=lambda v: (-v["rating"], v["eta_minutes"], v["price"], v["id"]))
        return out[:max(1, min(limit, 20))]

    def restaurants(self, cuisine=None, limit=10, veg=False, max_price=None, min_rating=None, max_eta=None):
        p = self._need_profile()
        found = []
        for r in RESTAURANTS.values():
            if (r["city"] != p["city"] or not is_open(r) or (cuisine and cuisine.lower() != r["cuisine"].lower())
                    or (min_rating is not None and r["rating"] < min_rating)):
                continue
            dishes = [d for d in DISHES.values() if d["restaurant_id"] == r["id"] and not self._problem(d)
                      and (not veg or d["veg_type"] == "veg")
                      and (max_price is None or d["price"] <= max_price)
                      and (max_eta is None or self.eta(d) <= max_eta)]
            if dishes:
                found.append({**r, "eta_minutes": min(map(self.eta, dishes)),
                              "from_price": min(d["price"] for d in dishes)})
        return sorted(found, key=lambda r: (-r["rating"], r["id"]))[:max(1, min(limit, 20))]

    def browse(self, q="", cuisine="", sort="rating"):
        """Website listing: closed places are shown, but cannot be ordered from."""
        p, q, out = self._need_profile(), q.lower().strip(), []
        for r in RESTAURANTS.values():
            if r["city"] != p["city"] or (cuisine and r["cuisine"] != cuisine): continue
            dishes = [d for d in DISHES.values() if d["restaurant_id"] == r["id"]]
            safe = [d for d in dishes if diet_ok(d, p["diet"]) and not set(d["allergens"]) & set(p["allergens"])]
            if q and q not in f"{r['name']} {r['cuisine']}".lower() and not any(q in d["name"].lower() for d in safe):
                continue
            if safe:
                out.append({**r, "open": is_open(r), "safe_items": len(safe),
                            "eta_minutes": min(map(self.eta, safe)), "from_price": min(d["price"] for d in safe)})
        key = {"rating": lambda r: -r["rating"], "time": lambda r: r["eta_minutes"],
               "price": lambda r: r["from_price"]}.get(sort, lambda r: -r["rating"])
        return sorted(out, key=lambda r: (not r["open"], key(r), r["id"]))

    def full_menu(self, restaurant_id):
        """Website menu: every dish, with the reason when it is blocked for this user."""
        p, r = self._need_profile(), RESTAURANTS.get(restaurant_id)
        if not r or r["city"] != p["city"]: raise Refused("no such restaurant in your city")
        return {"restaurant": {**r, "open": is_open(r)}, "dishes": [
            {**self._view(d), "blocked": self._problem(d)} for d in DISHES.values()
            if d["restaurant_id"] == restaurant_id]}

    def set_quantity(self, dish_id, quantity):
        old = self.cart.pop(dish_id, None)
        if quantity > 0:
            try: self.add(dish_id, quantity)
            except Refused:
                if old: self.cart[dish_id] = old
                raise
        self.quote = None
        return self.view_cart()

    def menu(self, restaurant_id):
        self._need_profile()
        if restaurant_id not in RESTAURANTS: raise Refused("no such restaurant")
        return [self._view(d) for d in DISHES.values()
                if d["restaurant_id"] == restaurant_id and not self._problem(d)]

    def add(self, dish_id, quantity=1):
        d = DISHES.get(dish_id)
        if not d: raise Refused("no such dish")
        if why := self._problem(d): raise Refused(f"{d['name']}: {why}")
        if not 1 <= quantity <= MAX_QTY - self.cart.get(dish_id, 0):
            raise Refused(f"quantity must be 1 to {MAX_QTY} per dish")
        if any(DISHES[i]["restaurant_id"] != d["restaurant_id"] for i in self.cart):
            raise Refused("cart holds another restaurant; call clear_cart first")
        self.cart[dish_id] = self.cart.get(dish_id, 0) + quantity
        self.quote = None
        return self.view_cart()

    def clear(self):
        self.cart, self.quote = {}, None
        return self.view_cart()

    def usual(self):
        """Preview the dish ordered most often that is still safe and open. Never orders."""
        counts = {}
        for o in self.orders.values():
            if not o["cancelled"]:
                for i in o["items"]:
                    counts[i["dish_id"]] = counts.get(i["dish_id"], 0) + 1
        for i in sorted(counts, key=counts.get, reverse=True):
            d = DISHES.get(i)
            if d and not self._problem(d):
                self.clear()
                self.add(i)
                return {"name": d["name"], "restaurant": RESTAURANTS[d["restaurant_id"]]["name"], **self.preview()}
        raise Refused("no past order that is safe and open right now")

    def view_cart(self):
        items = [dict(dish_id=i, name=DISHES[i]["name"], quantity=q, price=DISHES[i]["price"],
                      allergens=DISHES[i]["allergens"]) for i, q in self.cart.items()]
        return {"items": items, "total": sum(x["price"] * x["quantity"] for x in items)}

    def preview(self, max_total=None, coupon=""):
        p, c = self._need_profile(), self.view_cart()
        if not c["items"]: raise Refused("cart is empty")
        coupon, discount = (coupon or "").strip().upper(), 0
        if coupon:
            if coupon not in COUPONS: raise Refused("unknown coupon")
            minimum, off = COUPONS[coupon]
            if c["total"] < minimum: raise Refused(f"{coupon} needs a cart of Rs {minimum} or more")
            discount = off(c["total"])
        c = {**c, "subtotal": c["total"], "coupon": coupon, "discount": discount, "total": c["total"] - discount}
        if max_total is not None and c["total"] > max_total:
            raise Refused(f"total Rs {c['total']} is over the limit of Rs {max_total}")
        for i in self.cart:
            if why := self._problem(DISHES[i]): raise Refused(why)
        code = secrets.token_hex(8)
        self.quote = {**c, "confirmation_code": code, "confirmation_id": code,
                      "expires_in_seconds": QUOTE_TTL, "expires_at": time.time() + QUOTE_TTL,
                      "eta_minutes": max(self.eta(DISHES[i]) for i in self.cart),
                      "over_budget": bool(p["budget"] and c["total"] > p["budget"]),
                      "needs_large_order_confirmation": c["total"] > LARGE_ORDER,
                      "address_assumed": p["address_assumed"],
                      "next_step": ("Ask the user to approve on the Twiggy web page." if self.needs_approval
                                    else "Show this to the user. Place the order only after they say yes.")}
        return {k: v for k, v in self.quote.items() if k != "expires_at"}

    def place(self, confirmation_code, large_order_confirmed=False):
        """What an assistant may call. With approval on, it can only report what the user approved."""
        if confirmation_code in self.orders: return self.track(self.orders[confirmation_code]["order_id"])
        if self.needs_approval:
            raise Refused("APPROVAL_REQUIRED: the user must tap Yes on the Twiggy web page")
        return self.approve(confirmation_code, large_order_confirmed)

    def approve(self, confirmation_code, large_order_confirmed=False, address="", payment="cod", payment_id=""):
        """The user's own yes. Never exposed as an assistant tool when approval is on."""
        with self._lock:  # two simultaneous calls must not create two orders
            if confirmation_code in self.orders: return self.track(self.orders[confirmation_code]["order_id"])
            q = self.quote
            if not q or confirmation_code != q["confirmation_code"]:
                raise Refused("invalid or outdated code; call preview_order again")
            if time.time() > q["expires_at"]:
                self.quote = None
                raise Refused("confirmation id expired; call preview_order again")
            if q["needs_large_order_confirmation"] and not large_order_confirmed:
                raise Refused(f"SECOND_CONFIRMATION_REQUIRED: the total is over Rs {LARGE_ORDER}")
            for i in self.cart:
                if why := self._problem(DISHES[i]): raise Refused(why)
            if payment not in ("cod", "upi_demo") and not (payment == "razorpay" and payment_id):
                raise Refused("payment must be cod, or paid online through Razorpay")
            r, p = RESTAURANTS[DISHES[next(iter(self.cart))]["restaurant_id"]], self.profile
            order = {"payment": payment, "payment_id": payment_id, "discount": q["discount"], "restaurant_id": r["id"],
                     "from": [r["lat"], r["lng"]], "to": [p["lat"], p["lng"]],
                     "address_assumed": p["address_assumed"], "order_id": "O-" + secrets.token_hex(4), "items": q["items"], "total": q["total"],
                     "eta_minutes": q["eta_minutes"], "address": address[:200], "placed_at": time.time(), "cancelled": False}
            self.orders[confirmation_code] = order
            self.cart, self.quote = {}, None
        return self.track(order["order_id"])

    def _order(self, order_id):
        for o in self.orders.values():
            if o["order_id"] == order_id: return o
        raise Refused("no such order")

    def track(self, order_id):
        o = self._order(order_id)
        now, age = time.time(), time.time() - o["placed_at"]
        stage = o.get("stage")
        if stage is None: stage = 0 if os.getenv("LIVE_ORDERS") else sum(age >= t for t in CLOCK)
        status = "cancelled" if o["cancelled"] else STAGES[stage]
        start = o.get("stage_at") or o["placed_at"] + CLOCK[3]
        keys = ("order_id", "items", "total", "eta_minutes", "address", "payment", "discount",
                "restaurant_id", "from", "to", "address_assumed", "rider_location", "location_at", "review")
        return {**{k: o.get(k) for k in keys}, "status": status,
                "progress": min(max((now - start) / 45, 0), 1) if status == "out for delivery" else 0}

    def cancel(self, order_id):
        with self._lock:
            status = self.track(order_id)["status"]
            if status not in ("placed", "accepted", "cancelled"):
                raise Refused(f"too late to cancel: order is {status}")
            o = self._order(order_id)
            if o.get("payment_id") and not o["cancelled"]:
                from .payments import refund
                refund(o["payment_id"])  # if this fails, the order stays active
            o["cancelled"] = True
        return self.track(order_id)

    def advance(self, order_id, to):
        """Restaurant or delivery partner moves an order exactly one step forward."""
        with self._lock:
            status = self.track(order_id)["status"]
            if status == "cancelled" or to not in STAGES or STAGES.index(to) != STAGES.index(status) + 1:
                raise Refused(f"cannot move from {status} to {to}")
            self._order(order_id).update(stage=STAGES.index(to), stage_at=time.time())
        return self.track(order_id)

    def set_rider_location(self, order_id, lat, lng):
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise Refused("invalid GPS coordinates")
        with self._lock:
            if self.track(order_id)["status"] != "out for delivery":
                raise Refused("GPS updates are only accepted while an order is out for delivery")
            self._order(order_id).update(rider_location=[lat, lng], location_at=time.time())
        return self.track(order_id)

    def review(self, order_id, rating, text=""):
        o = self._order(order_id)
        if self.track(order_id)["status"] != "delivered": raise Refused("review after delivery")
        if o.get("review"): raise Refused("already reviewed")
        if not 1 <= rating <= 5: raise Refused("rating must be 1 to 5")
        o["review"] = {"rating": rating, "text": text.strip()[:300]}
        return self.track(order_id)
