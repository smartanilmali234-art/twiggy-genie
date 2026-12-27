from genie import core, payments

def setup(monkeypatch):
    monkeypatch.setenv("GENIE_NOW", "13:00")
    monkeypatch.setenv("RAZORPAY_KEY_ID", "k")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "s")
    log = []
    def api(method, path, **b):
        log.append(path)
        if path == "/orders": return {"id": "order_1", "amount": b["amount"]}
        return {"order_id": "order_1", "amount": amount[0], "status": "captured"}
    monkeypatch.setattr(payments, "api", api)
    s = core.Session(needs_approval=True)
    s.set_profile("nonveg", "Bengaluru")
    s.add(s.search()[0]["id"])
    q, user = s.preview(), {"session": s}
    amount = [q["total"] * 100]
    payments.start(user, q["confirmation_code"], False, "addr")
    return s, user, log

def test_paid_once_then_refunded_on_cancel(monkeypatch):
    s, user, log = setup(monkeypatch)
    first = payments.complete(user, "order_1", "pay_1")
    assert payments.complete(user, "order_1", "pay_1")["order_id"] == first["order_id"] and len(s.orders) == 1
    s.cancel(first["order_id"])
    s.cancel(first["order_id"])
    assert log.count("/payments/pay_1/refund") == 1

def test_refund_if_cart_changed_after_paying(monkeypatch):
    s, user, log = setup(monkeypatch)
    s.clear()
    try: payments.complete(user, "order_1", "pay_1")
    except core.Refused: pass
    assert not s.orders and "/payments/pay_1/refund" in log
