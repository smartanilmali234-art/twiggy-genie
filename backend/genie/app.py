"""Web chat, Commerce REST API and remote MCP in one server: uvicorn genie.app:app"""
import asyncio, hashlib, hmac, json, os, re
from contextlib import asynccontextmanager
from pathlib import Path
# Read local backend/.env before importing modules that check LLM settings.
ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
if ENV_FILE.exists():
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from . import agent, llm, payments, users
from .core import RESTAURANTS, Refused
from .server import mcp

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
(FRONTEND / "images").mkdir(exist_ok=True)
mcp_app = mcp.streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0")

@asynccontextmanager
async def lifespan(_):
    async with mcp.session_manager.run(): yield

app = FastAPI(title="Twiggy Genie", lifespan=lifespan)

@app.exception_handler(Refused)
def refused(_, e): return JSONResponse({"error": str(e)}, status_code=422)

def user(authorization: str = Header("")):
    name = users.web_tokens.get(authorization.removeprefix("Bearer "))
    if not name: raise HTTPException(401, "log in first")
    return users.users[name]

class Login(BaseModel):
    name: str
    password: str

class Profile(BaseModel):
    diet: str
    city: str
    allergens: list[str] = []
    budget: int | None = None
    lat: float | None = None
    lng: float | None = None

class Item(BaseModel):
    dish_id: str
    quantity: int = 1

class Yes(BaseModel):
    confirmation_code: str
    large_order_confirmed: bool = False
    address: str = ""
    payment: str = "cod"

class Paid(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str

class Review(BaseModel):
    rating: int
    text: str = ""

class Location(BaseModel):
    lat: float
    lng: float

class Message(BaseModel):
    text: str

@app.post("/api/eval/token")
def eval_token(p: Profile): return users.eval_user(p.diet, p.city, p.allergens, p.budget)

@app.middleware("http")
async def mcp_auth(request, call_next):
    if request.url.path.rstrip("/") == "/mcp":
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        if token not in users.mcp_tokens:
            return JSONResponse({"error": "missing or wrong bearer token"}, status_code=401,
                                headers={"WWW-Authenticate": "Bearer"})
    return await call_next(request)

@app.get("/")
def page(): return FileResponse(FRONTEND / "index.html")
@app.get("/style.css")
def style(): return FileResponse(FRONTEND / "style.css")
@app.get("/app.js")
def script(): return FileResponse(FRONTEND / "app.js")
@app.post("/signup")
def signup(b: Login): return users.signup(b.name, b.password)
@app.post("/login")
def login(b: Login): return users.login(b.name, b.password)

@app.middleware("http")
async def persist(request, call_next):
    response = await call_next(request)
    if request.method != "GET": users.save()
    return response

@app.put("/profile")
def profile(p: Profile, u=Depends(user)):
    out = u["session"].set_profile(**p.model_dump(), relax=True)
    u.pop("history", None)
    return out

@app.get("/me")
def me(u=Depends(user)):
    s = u["session"]
    return {"profile": s.profile, "cart": s.view_cart(), "pending": s.quote, "mcp_token": u["mcp"],
            "orders": [s.track(o["order_id"]) for o in s.orders.values()][::-1]}

def state(s):
    """Changes whenever the cart or any order changes, whoever changed it."""
    view = [s.view_cart(), s.profile, [(t["order_id"], t["status"], round(t["progress"], 2),
                                        t["rider_location"], t["review"])
            for t in (s.track(o["order_id"]) for o in list(s.orders.values()))]]
    return hashlib.sha256(json.dumps(view).encode()).hexdigest()[:16]

@app.get("/events")
async def events(request: Request, u=Depends(user)):
    async def stream():
        last, idle = None, 0
        while not await request.is_disconnected():
            now, idle = state(u["session"]), idle + 1
            if now != last:
                last, idle = now, 0
                yield f"data: {now}\n\n"
            elif idle >= 15:
                idle = 0
                yield ": keep-alive\n\n"
            await asyncio.sleep(1)
    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

@app.get("/restaurants")
def restaurants(q: str = "", cuisine: str = "", sort: str = "rating", u=Depends(user)):
    rows = u["session"].browse(q, cuisine, sort)
    scores = {}
    for account in users.users.values():
        for order in account["session"].orders.values():
            review = order.get("review")
            if review:
                scores.setdefault(order["restaurant_id"], []).append(review["rating"])
    for row in rows:
        ratings = scores.get(row["id"], [])
        row["review_count"] = len(ratings)
        if ratings:
            row["rating"] = round(sum(ratings) / len(ratings), 1)
    if sort == "rating":
        rows.sort(key=lambda row: (not row["open"], -row["rating"], row["id"]))
    return rows
@app.get("/restaurants/{rid}/menu")
def menu(rid: str, u=Depends(user)):
    reviews = [o["review"] for v in users.users.values() for o in v["session"].orders.values()
               if o.get("restaurant_id") == rid and o.get("review")]
    average = round(sum(r["rating"] for r in reviews) / len(reviews), 1) if reviews else None
    return {**u["session"].full_menu(rid), "reviews": reviews[-20:],
            "review_average": average, "review_count": len(reviews)}
@app.get("/dishes")
def dishes(q: str = "", max_price: int | None = None, u=Depends(user)): return u["session"].search(q, max_price)
@app.put("/cart")
def set_item(i: Item, u=Depends(user)): return u["session"].set_quantity(i.dish_id, i.quantity)
@app.delete("/cart")
def clear(u=Depends(user)): return u["session"].clear()
@app.post("/preview")
def preview(coupon: str = "", u=Depends(user)): return u["session"].preview(coupon=coupon)
@app.post("/approve")
def approve(y: Yes, u=Depends(user)):
    return u["session"].approve(y.confirmation_code, y.large_order_confirmed, y.address, y.payment)
@app.get("/pay/config")
def pay_config(): return {"online": payments.enabled()}
@app.post("/pay/start")
def pay_start(y: Yes, u=Depends(user)):
    return payments.start(u, y.confirmation_code, y.large_order_confirmed, y.address)
@app.post("/pay/verify")
def pay_verify(p: Paid, u=Depends(user)):
    data = f"{p.razorpay_order_id}|{p.razorpay_payment_id}".encode()
    if not payments.enabled() or not payments.signed(os.environ["RAZORPAY_KEY_SECRET"], data, p.razorpay_signature):
        raise Refused("payment signature is wrong")
    return payments.complete(u, p.razorpay_order_id, p.razorpay_payment_id)
@app.post("/pay/webhook")
async def pay_webhook(request: Request, x_razorpay_signature: str = Header("")):
    body, secret = await request.body(), os.getenv("RAZORPAY_WEBHOOK_SECRET")
    if not secret or not payments.signed(secret, body, x_razorpay_signature): raise HTTPException(403)
    event = json.loads(body)
    if event.get("event") == "payment.captured":
        pay = event["payload"]["payment"]["entity"]
        for u in list(users.users.values()):
            if pay.get("order_id") in u.get("payments", {}):
                try: await run_in_threadpool(payments.complete, u, pay["order_id"], pay["id"])
                except Refused as e:
                    if "refunded" not in str(e): raise HTTPException(500)  # Razorpay retries
    return {"ok": True}

@app.post("/orders/{oid}/cancel")
def cancel(oid: str, u=Depends(user)): return u["session"].cancel(oid)

@app.post("/orders/{oid}/review")
def review(oid: str, b: Review, u=Depends(user)): return u["session"].review(oid, b.rating, b.text)

def staff(x_staff_key: str = Header("")):
    key = os.getenv("STAFF_KEY")
    if not key or not hmac.compare_digest(x_staff_key.encode(), key.encode()):
        raise HTTPException(403, "wrong staff key, or STAFF_KEY is not set on the server")

@app.get("/staff/orders", dependencies=[Depends(staff)])
def staff_orders():
    out = [{**v["session"].track(o["order_id"]), "restaurant": RESTAURANTS.get(o.get("restaurant_id"), {}).get("name")}
           for v in users.users.values() for o in list(v["session"].orders.values())]
    return [o for o in out if o["status"] not in ("delivered", "cancelled")]

@app.post("/staff/orders/{oid}", dependencies=[Depends(staff)])
def advance(oid: str, to: str):
    for v in users.users.values():
        if any(o["order_id"] == oid for o in v["session"].orders.values()):
            return v["session"].advance(oid, to)
    raise Refused("no such order")

@app.post("/staff/orders/{oid}/location", dependencies=[Depends(staff)])
def rider_location(oid: str, location: Location):
    for v in users.users.values():
        if any(o["order_id"] == oid for o in v["session"].orders.values()):
            return v["session"].set_rider_location(oid, location.lat, location.lng)
    raise Refused("no such order")

@app.get("/staff")
def staff_page(): return FileResponse(FRONTEND / "staff.html")
@app.get("/staff.js")
def staff_script(): return FileResponse(FRONTEND / "staff.js")

@app.post("/chat/stream")
async def chat_stream(m: Message, u=Depends(user)):
    """One JSON line per tool call as it happens, then the reply."""
    queue = asyncio.Queue()
    async def work():
        try: await queue.put(await chat(m, u, queue.put))
        except Refused as e: await queue.put({"reply": str(e), "mode": "error"})
        except Exception: await queue.put({"reply": "Something went wrong. Please try again.", "mode": "error"})
        finally:
            users.save()
            await queue.put(None)
    async def lines():
        task = asyncio.create_task(work())
        while (item := await queue.get()) is not None:
            yield json.dumps(item) + "\n"
        await task
    return StreamingResponse(lines(), media_type="application/x-ndjson")

@app.post("/chat")
async def chat_once(m: Message, u=Depends(user)): return await chat(m, u)

async def chat(m, u, trace=None):
    s = u["session"]
    if not s.profile: raise Refused("save your profile first")
    async def call(tool, **args):
        if trace: await trace({"tool": tool})
        method = {"search_dishes": "search", "search_restaurants": "restaurants", "get_menu": "menu",
                  "add_to_cart": "add", "clear_cart": "clear", "preview_order": "preview",
                  "track_order": "track", "cancel_order": "cancel"}.get(tool, tool)
        try: return {"ok": True, "result": getattr(s, method)(**args)}
        except Refused as e: return {"ok": False, "error": str(e)}
    if re.search(r"\b(my|the) usual\b", m.text.lower()):
        q = await call("usual")
        if not q["ok"]: return {"reply": q["error"], "mode": "usual"}
        r = q["result"]
        return {"reply": f"Your usual: {r['name']} from {r['restaurant']}, Rs {r['total']}. "
                         "I replaced your cart. Open it and tap Place order to approve.", "mode": "usual"}
    if os.getenv("LLM_API_KEY"):
        history = u.setdefault("history", [])
        size = len(history)
        try: return {"reply": await llm.chat(history, call, s.profile), "mode": "ai"}
        except Exception as e:  # provider down or rate limited: drop the half turn, use the simple agent
            del history[size:]
            print("LLM failed:", type(e).__name__)
    if s.quote and re.fullmatch(r"\s*(yes|yes please|ok|okay|haan|order it|place it)\W*", m.text.lower()):
        return {"reply": "Open your cart and tap Place order to approve.", "mode": "simple"}
    had_cart = bool(s.cart)
    out = await agent.handle(m.text, s.profile, call)
    reply = out["message"].replace("Shall I place it?", "Open your cart and tap Place order to approve.")
    if had_cart and out["action"] == "confirm": reply += " I replaced the items that were in your cart."
    return {"reply": reply, "mode": "simple"}

app.mount("/images", StaticFiles(directory=FRONTEND / "images"))
app.mount("/", mcp_app)
