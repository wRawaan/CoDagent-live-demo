"""The live demo's engine: the real offer decision, offer state machine, COD conversation and shop views, running on an in-memory store.

No database, no network and no language model: everything a visitor does happens in their own browser tab (this file is run by
Pyodide there), so every visitor has a private sandbox with its own clock. The modules it imports are the same ones the backend uses."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.flow.cod import EXPIRED, OPEN, ButtonClick, Flow, TextMessage
from app.flow.service import FlowService, OrderRecord
from app.negotiator.decision import NegotiatorConfig
from app.negotiator.offer import OPEN as OFFER_OPEN
from app.negotiator.offer import PAID, PAYMENT_PENDING, PENDING_APPROVAL, InvalidShopDecision, ShopDecision
from app.negotiator.routing import route
from app.negotiator.service import ALERT_TEXT, OfferResult, OfferService, OrderFacts
from app.shop import views

HUMAN_PAUSE_SECONDS = 20                      # people take a moment to answer: each action moves the demo clock a little
SHOP = {"max_discount_pct": 10, "min_margin_pct": 15, "rto_cost_inr": 150}
PINCODES = {
    "560001": {"city": "Bengaluru", "state": "Karnataka", "cod": True, "rto": 28},
    "110001": {"city": "New Delhi", "state": "Delhi", "cod": True, "rto": 25},
    "400001": {"city": "Mumbai", "state": "Maharashtra", "cod": True, "rto": 20},
    "500001": {"city": "Hyderabad", "state": "Telangana", "cod": True, "rto": 8},
    "744101": {"city": "Port Blair", "state": "Andaman and Nicobar Islands", "cod": False, "rto": 40},
}

SCENARIOS = [
    dict(key="asha", name="Asha Verma", phone="919810000001", item="Chikankari Kurta Set", price=2499, cost=1100, pincode="560001", house="12 MG Road",
         finished=5, rto=4, title="Returning customer, big basket",
         story="Asha has sent back 4 of her 5 past orders, so another COD order from her is risky. The algorithm offers a small discount to pay online and, "
               "because it is a tiny share of the price, sends it straight away. Tap Pay online, then Pay in the payment message."),
    dict(key="rahul", name="Rahul Singh", phone="919810000002", item="Gaming Headset", price=500, cost=200, pincode="110001", house="45 Lajpat Nagar",
         finished=3, rto=3, title="Small basket, high risk",
         story="A small basket where the discount would be a large share of the price. The customer is told nothing until a person approves it: "
               "open the shop console, pick the amount with the slider, approve, then come back here."),
    dict(key="neha", name="Neha Kapoor", phone="919810000003", item="Printed Dupatta Pair", price=900, cost=400, pincode="400001", house="7 Marine Drive",
         finished=0, rto=0, title="First order, small basket",
         story="A first-time customer with a small basket. The most the rules allow is below the minimum, so no offer is made. "
               "The shop console's Decisions tab says why."),
    dict(key="imran", name="Imran Sheikh", phone="919810000004", item="Wireless Earbuds", price=1800, cost=900, pincode="500001", house="23 Banjara Hills",
         finished=8, rto=0, title="Reliable returning customer",
         story="Eight past orders, none returned, in a low-risk area: no discount is needed, so none is offered."),
    dict(key="vikram", name="Vikram Rao", phone="919810000005", item="Bluetooth Speaker", price=1499, cost=1290, pincode="560001", house="88 Indiranagar",
         finished=4, rto=2, title="Thin margin",
         story="A risky customer, but the shop only keeps about 14% on this item, so the margin guard leaves nothing to give away. No offer."),
]
BY_KEY = {s["key"]: s for s in SCENARIOS}

AGENT_TEXT = {
    "english": "This live demo has no AI assistant running (the real system uses a small language model for free-text questions). "
               "Use the buttons, or type: yes, cancel, change address, online, cod, or any discount?",
    "hinglish": "Is live demo mein AI assistant band hai (asli system free-text ke liye ek chhota language model use karta hai). "
                "Buttons use karein, ya likhein: yes, cancel, change address, online, cod, ya any discount?",
}


class Store:
    """One in-memory store that satisfies both the COD flow's and the offer service's storage interfaces."""

    def __init__(self, start: datetime):
        self.now = start
        self.customers: dict[int, dict] = {}
        self.orders: dict[int, dict] = {}
        self.flows: dict[int, Flow] = {}
        self.offers, self.snapshots, self.decided_by = {}, {}, {}
        self.decisions: list[tuple] = []
        self.payments: dict[str, tuple] = {}
        self.events: list[tuple] = []
        self.alerts: list[dict] = []
        self.messages: list[dict] = []
        self._seq, self._order_id, self._customer_id, self._alert_id = 0, 1000, 0, 0

    # ---- helpers ----
    def next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def new_order_id(self) -> int:
        self._order_id += 1
        return self._order_id

    def new_customer_id(self) -> int:
        self._customer_id += 1
        return self._customer_id

    # ---- shared ----
    def customer_language(self, customer_id):
        return self.customers[customer_id]["language"]

    def add_outbox(self, **fields):
        self.messages.append({"seq": self.next_seq(), "dir": "out", "at": fields["created_at"], "customer_id": fields["customer_id"], "order_id": fields.get("order_id"),
                              "kind": fields["kind"], "template": fields["template"], "text": fields["text"], "buttons": fields.get("buttons", []),
                              "source": fields.get("source", "")})

    def add_alert(self, order_id, reason, created_at):
        self._alert_id += 1
        self.alerts.append({"id": self._alert_id, "order_id": order_id, "reason": reason, "at": created_at, "resolved": False})

    # ---- the COD flow's interface ----
    def order(self, order_id, for_update=False):
        o = self.orders.get(order_id)
        if o is None:
            return None
        return OrderRecord(o["id"], o["customer_id"], o["status"], o["payment_method"], o["address"], o["pincode"], o["item"], o["price"] * o["qty"] - o["discount"])

    def pincode(self, pincode):
        known = PINCODES.get(pincode)
        return (known is not None, bool(known and known["cod"]))

    def flow(self, order_id):
        return self.flows.get(order_id)

    def active_flow_for_customer(self, customer_id):
        mine = [f for f in self.flows.values() if self.orders[f.order_id]["customer_id"] == customer_id and (f.state in OPEN or f.state == EXPIRED)]
        return max(mine, key=lambda f: (f.started_at, f.order_id), default=None)

    def save_flow(self, flow):
        self.flows[flow.order_id] = flow

    def due_flows(self, now):
        return [f for f in self.flows.values() if f.state in OPEN and f.next_due_at is not None and f.next_due_at <= now]

    def set_status(self, order_id, status):
        self.orders[order_id]["status"] = status

    def set_address(self, order_id, address, pincode):
        self.orders[order_id]["address"], self.orders[order_id]["pincode"] = address, pincode

    # ---- the offer service's interface ----
    def facts(self, order_id, for_update=False):
        o = self.orders.get(order_id)
        if o is None:
            return None
        c, p = self.customers[o["customer_id"]], PINCODES.get(o["pincode"], {"cod": False, "rto": 0})
        return OrderFacts(o["id"], o["customer_id"], o["status"], o["payment_method"], o["item"], o["qty"], o["price"], o["cost"], o["discount"], c["finished"], c["rto"],
                          p["rto"], p["cod"], True, SHOP["max_discount_pct"], SHOP["min_margin_pct"], SHOP["rto_cost_inr"])

    def offer(self, order_id, for_update=False):
        return self.offers.get(order_id)

    def latest_offer_for_customer(self, customer_id):
        mine = [o for o in self.offers.values() if self.orders[o.order_id]["customer_id"] == customer_id]
        return max(mine, key=lambda o: (o.created_at, o.order_id), default=None)

    def save_offer(self, offer, snapshot=None, decided_by=None):
        self.offers[offer.order_id] = offer
        if snapshot is not None:
            self.snapshots[offer.order_id] = snapshot
        if decided_by:
            self.decided_by[offer.order_id] = decided_by

    def due_offers(self, now):
        return [o for o in self.offers.values() if o.state in OFFER_OPEN and o.deadline is not None and o.deadline <= now]

    def log_decision(self, order_id, now, decision):
        self.decisions.append((order_id, now, decision))

    def claim_payment(self, reference, order_id, amount_inr, now):
        if reference in self.payments:
            return False
        self.payments[reference] = (order_id, amount_inr, now)
        return True

    def apply_prepaid(self, order_id, discount_inr):
        o = self.orders[order_id]
        o["payment_method"], o["discount"] = "PREPAID", discount_inr
        if o["status"] == "PLACED":
            o["status"] = "CONFIRMED"

    def log_event(self, order_id, at, kind, detail):
        self.events.append((order_id, at, kind, detail))


class Engine:
    def __init__(self, start_iso: str, language: str = "english"):
        start = datetime.fromisoformat(start_iso.replace("Z", "+00:00"))
        self.store = Store(start if start.tzinfo else start.replace(tzinfo=timezone.utc))
        self.language = language
        self.cfg = NegotiatorConfig()
        self.flows = FlowService(self.store)
        self.offers = OfferService(self.store, self.cfg, "https://pay.example.test/offers")

    # ------------------------------------------------------------------ the customer's phone

    def _customer_by_phone(self, phone: str):
        return next((cid for cid, c in self.store.customers.items() if c["phone"] == phone), None)

    def snapshot(self) -> dict:
        s = self.store
        return {"now": s.now.isoformat(), "language": self.language, "scenarios": SCENARIOS,
                "customers": [{"phone": c["phone"], "name": c["name"], "orders": len([o for o in s.orders.values() if o["customer_id"] == cid]),
                               "last": max([m["seq"] for m in s.messages if m["customer_id"] == cid], default=0)} for cid, c in s.customers.items()]}

    def start_scenario(self, key: str) -> dict:
        s, spec = self.store, BY_KEY[key]
        cid = self._customer_by_phone(spec["phone"])
        if cid is None:
            cid = s.new_customer_id()
            s.customers[cid] = {"phone": spec["phone"], "name": spec["name"], "language": self.language, "finished": spec["finished"], "rto": spec["rto"]}
        place = PINCODES[spec["pincode"]]
        order_id = s.new_order_id()
        s.orders[order_id] = {"id": order_id, "customer_id": cid, "status": "PLACED", "payment_method": "COD", "item": spec["item"], "qty": 1, "price": spec["price"],
                              "cost": spec["cost"], "discount": 0, "pincode": spec["pincode"], "address": f"{spec['house']}, {place['city']} {spec['pincode']}"}
        sent = self.flows.start(order_id, s.now)
        s.now += timedelta(seconds=2)                                # the confirmation goes out first, then the offer is decided
        sent += self.offers.consider(order_id, s.now)
        return {"phone": spec["phone"], "order_id": order_id, "messages": len(sent)}

    def send(self, phone: str, text: str | None = None, button_id: str | None = None, button_title: str = "") -> dict:
        s = self.store
        cid = self._customer_by_phone(phone)
        if cid is None:
            return {"handled": "none"}
        s.now += timedelta(seconds=HUMAN_PAUSE_SECONDS)
        s.messages.append({"seq": s.next_seq(), "dir": "in", "at": s.now, "customer_id": cid, "order_id": None, "text": button_title or text or "", "buttons": [],
                           "kind": "session", "template": "", "source": ""})
        event = ButtonClick(button_id) if button_id is not None else TextMessage(text or "")
        result = route(cid, event, s.now, self.flows.on_event, self.offers.on_event)
        if result is None:
            language = "english" if s.customers[cid]["language"] == "english" else "hinglish"
            s.add_outbox(customer_id=cid, order_id=None, created_at=s.now, kind="session", template="agent.reply", text=AGENT_TEXT[language], buttons=[], source="agent")
            return {"handled": "agent"}
        return {"handled": "offer" if isinstance(result, OfferResult) else "flow"}

    def pay(self, order_id: int, amount_inr: int | None = None, reference: str | None = None) -> dict:
        s = self.store
        facts, offer = s.facts(order_id), s.offers.get(order_id)
        if facts is None:
            return {"status": "unknown_order"}
        s.now += timedelta(seconds=HUMAN_PAUSE_SECONDS)
        amount = amount_inr if amount_inr is not None else facts.cart_inr - (offer.amount_inr if offer else 0)
        result = self.offers.on_payment(order_id, reference or f"pay_demo_{len(s.payments) + 1}", amount, s.now)
        return {"status": result.status}

    def advance(self, hours: float) -> dict:
        s = self.store
        s.now = s.now + timedelta(hours=hours)
        sent = self.flows.tick(s.now) + self.offers.tick(s.now)
        return {"now": s.now.isoformat(), "messages": len(sent)}

    def set_language(self, language: str) -> dict:
        self.language = language
        for c in self.store.customers.values():
            c["language"] = language
        return {"language": language}

    def conversation(self, phone: str) -> dict:
        s = self.store
        cid = self._customer_by_phone(phone)
        if cid is None:
            return {"lines": [], "orders": []}
        lines = []
        for m in sorted((m for m in s.messages if m["customer_id"] == cid), key=lambda m: m["seq"]):
            line = {"seq": m["seq"], "dir": m["dir"], "at": m["at"].isoformat(), "text": m["text"], "buttons": m["buttons"], "template": m["template"]}
            if m["template"] == "offer.payment_link" and m["order_id"] in s.offers:
                offer, facts = s.offers[m["order_id"]], s.facts(m["order_id"])
                line["pay"] = {"order_id": m["order_id"], "amount_inr": facts.cart_inr - offer.amount_inr, "state": offer.state}
            lines.append(line)
        orders = [{"id": o["id"], "item": o["item"], "status": o["status"], "payment_method": o["payment_method"], "total_inr": o["price"] * o["qty"] - o["discount"],
                   "address": o["address"]} for o in s.orders.values() if o["customer_id"] == cid]
        return {"lines": lines, "orders": orders}

    # ------------------------------------------------------------------ the shop console (same shapes as the backend's /shop endpoints)

    def _phone_of(self, order_id: int) -> str:
        return self.store.customers[self.store.orders[order_id]["customer_id"]]["phone"]

    def _name_of(self, order_id: int) -> str:
        return self.store.customers[self.store.orders[order_id]["customer_id"]]["name"]

    def _non_approval_alerts(self, resolved: bool = False):
        return [a for a in self.store.alerts if a["resolved"] == resolved and views.alert_kind(a["reason"]) != "approval"]

    def api(self, method: str, path: str, body: dict) -> tuple:
        s, now = self.store, self.store.now
        if method == "GET":
            if path == "/shop/summary":
                events = [SimpleNamespace(order_id=o, kind=k) for o, _, k, _ in s.events]
                decisions = [SimpleNamespace(outcome=d.outcome.value) for _, _, d in s.decisions]
                return 200, views.summarize(list(s.offers.values()), decisions, events, len(self._non_approval_alerts()))
            if path == "/shop/approvals":
                cards = [views.approval_card(o, s.snapshots[o.order_id], phone=self._phone_of(o.order_id), name=self._name_of(o.order_id), item=s.orders[o.order_id]["item"],
                                             cart_inr=s.facts(o.order_id).cart_inr, now=now, min_offer_inr=self.cfg.min_offer_inr)
                         for o in sorted(s.offers.values(), key=lambda o: o.created_at) if o.state == PENDING_APPROVAL]
                return 200, {"approvals": cards}
            if path == "/shop/offers":
                rows = [views.offer_row(o, phone=self._phone_of(o.order_id), item=s.orders[o.order_id]["item"], cart_inr=s.facts(o.order_id).cart_inr, now=now,
                                        decided_by=s.decided_by.get(o.order_id, "")) for o in sorted(s.offers.values(), key=lambda o: (o.created_at, o.order_id), reverse=True)]
                return 200, {"offers": rows}
            if path == "/shop/decisions":
                rows = []
                for n, (order_id, at, d) in reversed(list(enumerate(s.decisions, 1))):
                    row = SimpleNamespace(id=n, order_id=order_id, created_at=at, outcome=d.outcome.value, reason=d.reason.value, detail=d.detail, discount_inr=d.discount_inr,
                                          rate_pct=d.rate_pct, snapshot=d.snapshot)
                    rows.append(views.decision_row(row, s.offers[order_id].state if order_id in s.offers else None))
                return 200, {"decisions": rows}
            if path == "/shop/alerts":
                cards = [views.alert_card(a["id"], a["order_id"], a["reason"], a["at"], a["resolved"], phone=self._phone_of(a["order_id"]), item=s.orders[a["order_id"]]["item"],
                                          order_status=s.orders[a["order_id"]]["status"], payment_method=s.orders[a["order_id"]]["payment_method"])
                         for a in reversed(self._non_approval_alerts())]
                return 200, {"alerts": cards}
            if path.startswith("/shop/orders/") and path.endswith("/timeline"):
                order_id = int(path.split("/")[3])
                if order_id not in s.orders:
                    return 404, {}
                o = s.orders[order_id]
                decision = next((SimpleNamespace(created_at=at, outcome=d.outcome.value, reason=d.reason.value, detail=d.detail, snapshot=d.snapshot)
                                 for oid, at, d in s.decisions if oid == order_id), None)
                events = [SimpleNamespace(at=at, kind=k, detail=d) for oid, at, k, d in s.events if oid == order_id]
                outbox = [SimpleNamespace(created_at=m["at"], template=m["template"], text=m["text"]) for m in s.messages if m["dir"] == "out" and m["order_id"] == order_id]
                payments = [SimpleNamespace(received_at=at, reference=ref, amount_inr=amount) for ref, (oid, amount, at) in s.payments.items() if oid == order_id]
                alerts = [SimpleNamespace(created_at=a["at"], reason=a["reason"], resolved=a["resolved"]) for a in s.alerts if a["order_id"] == order_id]
                return 200, {"order": {"item": o["item"], "total_inr": o["price"] * o["qty"] - o["discount"], "payment_method": o["payment_method"], "status": o["status"]},
                             "timeline": views.build_timeline(decision, events, outbox, payments, alerts)}
        if method == "POST":
            parts = path.strip("/").split("/")
            if len(parts) == 4 and parts[:2] == ["shop", "approvals"] and parts[3] in ("approve", "reject"):
                order_id, approve = int(parts[2]), parts[3] == "approve"
                s.now += timedelta(seconds=HUMAN_PAUSE_SECONDS)
                now = s.now
                try:
                    result = self.offers.decide(order_id, ShopDecision(approve, (body or {}).get("amount_inr") if approve else None, (body or {}).get("by", "")), now)
                except InvalidShopDecision as exc:
                    return 409, {"detail": str(exc)}
                for a in s.alerts:
                    if a["order_id"] == order_id and a["reason"] == ALERT_TEXT["discount_approval"]:
                        a["resolved"] = True
                return 200, {"state": result.state, "sent": []}
            if len(parts) == 4 and parts[:2] == ["shop", "alerts"] and parts[3] == "resolve":
                alert = next((a for a in s.alerts if a["id"] == int(parts[2])), None)
                if alert is None:
                    return 404, {}
                if alert["resolved"]:
                    return 409, {"detail": "this alert is already handled"}
                alert["resolved"] = True
                return 200, {"id": alert["id"], "resolved": True}
        return 404, {}


_ENGINE: Engine | None = None


def handle(request: str) -> str:
    """The single door between the page and the engine: a JSON request in, a JSON response out."""
    global _ENGINE
    try:
        req = json.loads(request)
        op = req["op"]
        if op == "init":
            _ENGINE = Engine(req["now"], req.get("language", "english"))
            return json.dumps(_ENGINE.snapshot())
        e = _ENGINE
        if e is None:
            return json.dumps({"error": "the engine has not been started"})
        if op == "snapshot":
            out = e.snapshot()
        elif op == "start_scenario":
            out = e.start_scenario(req["key"])
        elif op == "send":
            out = e.send(req["phone"], req.get("text"), req.get("button_id"), req.get("button_title", ""))
        elif op == "pay":
            out = e.pay(req["order_id"], req.get("amount_inr"))
        elif op == "advance":
            out = e.advance(float(req["hours"]))
        elif op == "language":
            out = e.set_language(req["language"])
        elif op == "conversation":
            out = e.conversation(req["phone"])
        elif op == "api":
            status, body = e.api(req["method"], req["path"], req.get("body") or {})
            out = {"status": status, "body": body}
        else:
            out = {"error": f"unknown operation {op!r}"}
        return json.dumps(out)
    except Exception as exc:                      # a mistake in one request must never stop the demo
        return json.dumps({"error": f"{type(exc).__name__}: {exc}"})
