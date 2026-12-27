"""Accounts, kept in memory. The web token can approve orders; the MCP token cannot."""
import hashlib, hmac, json, os, secrets, sqlite3
from .core import Refused, Session

users, web_tokens, mcp_tokens = {}, {}, {}

DB = os.getenv("TWIGGY_DB", "twiggy.db")

def _db():
    db = sqlite3.connect(DB)
    db.execute("CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, data TEXT)")
    return db

def save():
    db = _db()
    with db:
        for name, u in users.items():
            s = u["session"]
            data = {"salt": u["salt"].hex(), "hash": u["hash"].hex(), "mcp": u["mcp"],
                    "profile": s.profile, "payments": u.get("payments", {}), "approval": s.needs_approval, "orders": s.orders}
            db.execute("REPLACE INTO users VALUES(?, ?)", (name, json.dumps(data)))
    db.close()

def load():
    db = _db()
    for name, text in db.execute("SELECT name, data FROM users").fetchall():
        d = json.loads(text)
        s = Session(needs_approval=d.get("approval", True))
        s.profile, s.orders = d["profile"], d["orders"]
        users[name] = {"salt": bytes.fromhex(d["salt"]), "hash": bytes.fromhex(d["hash"]),
                       "mcp": d["mcp"], "session": s, "payments": d.get("payments", {})}
        mcp_tokens[d["mcp"]] = name
    db.close()

def eval_user(diet, city, allergens, budget):
    """Contract for automated tests: a fresh user whose MCP token may place previewed orders."""
    session = Session()
    session.set_profile(diet, city, allergens, budget)  # refuses a bad profile before anything is stored
    name, mcp = "eval-" + secrets.token_hex(8), secrets.token_urlsafe(24)
    users[name] = {"salt": b"", "hash": b"", "mcp": mcp, "session": session}  # empty hash: no web login
    mcp_tokens[mcp] = name
    return {"token": mcp}

def _hash(password, salt): return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)

def signup(name, password):
    name = name.strip().lower()
    if not name or len(password) < 8: raise Refused("enter a name and a password of 8+ characters")
    if name in users: raise Refused("that name is taken")
    salt, mcp = secrets.token_bytes(16), secrets.token_urlsafe(24)
    users[name] = {"salt": salt, "hash": _hash(password, salt), "mcp": mcp,
                   "session": Session(needs_approval=True)}
    mcp_tokens[mcp] = name
    return login(name, password)

def login(name, password):
    u = users.get(name.strip().lower())
    if not u or not hmac.compare_digest(u["hash"], _hash(password, u["salt"])):
        raise Refused("wrong name or password")
    token = secrets.token_urlsafe(24)
    web_tokens[token] = name.strip().lower()
    return {"token": token, "mcp_token": u["mcp"]}

load()
