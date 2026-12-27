"""Razorpay. No food order exists until the server has checked the money; if it can't be made, refund."""
import hashlib, hmac, os, threading, time
import httpx
from .core import Refused, LARGE_ORDER

_lock = threading.Lock()

def enabled(): return bool(os.getenv("RAZORPAY_KEY_ID") and os.getenv("RAZORPAY_KEY_SECRET"))

def api(method, path, **body):
    try:
        r = httpx.request(method, "https://api.razorpay.com/v1" + path, json=body or None, timeout=30,
                          auth=(os.environ["RAZORPAY_KEY_ID"], os.environ["RAZORPAY_KEY_SECRET"]))
        r.raise_for_status()
    except httpx.HTTPError:
        raise Refused("payment provider error; please try again")
    return r.json()

def signed(secret, data, signature):
    return hmac.compare_digest(hmac.new(secret.encode(), data, hashlib.sha256).hexdigest().encode(), signature.encode())

def start(user, code, large_ok, address):
    if not enabled(): raise Refused("online payment is not set up on this server")
    s = user["session"]
    q = s.quote
    if not q or q["confirmation_code"] != code or time.time() > q["expires_at"]:
        raise Refused("preview the order again")
    if q["total"] > LARGE_ORDER and not large_ok: raise Refused("SECOND_CONFIRMATION_REQUIRED")
    o = api("POST", "/orders", amount=q["total"] * 100, currency="INR", receipt=code)
    q["expires_at"] = time.time() + 900  # time to finish paying
    user.setdefault("payments", {})[o["id"]] = {"code": code, "amount": o["amount"], "address": address}
    return {"key_id": os.environ["RAZORPAY_KEY_ID"], "razorpay_order_id": o["id"], "amount": o["amount"]}

def complete(user, rzp_order, payment_id):
    """Safe to call twice (browser and webhook)."""
    with _lock:
        s, p = user["session"], user.get("payments", {}).get(rzp_order)
        if not p: raise Refused("unknown payment")
        pay = api("GET", f"/payments/{payment_id}")
        if pay["order_id"] != rzp_order or pay["amount"] != p["amount"]: raise Refused("payment does not match")
        done = s.orders.get(p["code"])
        if done and done.get("payment_id") == payment_id: return s.track(done["order_id"])
        if pay["status"] == "refunded": raise Refused("this payment was refunded")
        if pay["status"] == "authorized":
            pay = api("POST", f"/payments/{payment_id}/capture", amount=p["amount"], currency="INR")
        if pay["status"] != "captured": raise Refused("payment not completed")
        try:
            if done: raise Refused("already ordered")
            return s.approve(p["code"], True, p["address"], "razorpay", payment_id)
        except Refused as e:
            refund(payment_id)
            raise Refused(f"{e}. Your payment is being refunded.")

def refund(payment_id): api("POST", f"/payments/{payment_id}/refund")
