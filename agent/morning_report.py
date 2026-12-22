#!/usr/bin/env python3
"""Morning report for the owner's Amazon store.

Reads data/orders.csv, data/inventory.csv and data/messages.csv and writes
report.md and report.json next to this script. Read-only: it never sends, buys, or changes
anything. Every number in the report is computed here.

Usage: python3 morning_report.py [--date YYYY-MM-DD]
"""
import argparse
import csv
import json
import re
from collections import defaultdict
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
CENT = Decimal("0.01")
CANCELLED = {"cancelled", "canceled"}
RISK_STATUSES = {"chargeback", "fraud_review", "flagged"}
SAFETY_WORDS = re.compile(
    r"\b(fire|smoke|smoking|burn|burned|burnt|melted|sparks?|overheat\w*|shock|"
    r"electrocut\w*|injur\w*|hurt|allergic|choking|recall\w*|counterfeit|fake|scam|"
    r"fraud\w*|chargeback|lawsuit|lawyer|attorney|a-to-z|unauthori[sz]ed|hacked)\b",
    re.I,
)


def money(value):
    return "$" + format(value.quantize(CENT, ROUND_HALF_UP), ",.2f")


def load(name, columns, issues):
    """Return [(line_number, row_dict)] or [] (with an issue noted) if unreadable."""
    path = DATA / name
    if not path.exists():
        issues.append(f"{name} is missing.")
        return []
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        missing = [c for c in columns if c not in (reader.fieldnames or [])]
        if missing:
            issues.append(f"{name} is missing column(s): {', '.join(missing)}.")
            return []
        return [(n, row) for n, row in enumerate(reader, start=2)]


def read_orders(issues):
    cols = ["order_id", "order_date", "sku", "quantity", "unit_price", "status"]
    out = []
    for n, r in load("orders.csv", cols, issues):
        try:
            out.append({
                "id": r["order_id"].strip(),
                "date": date.fromisoformat(r["order_date"].strip()),
                "sku": r["sku"].strip(),
                "qty": int(r["quantity"]),
                "price": Decimal(r["unit_price"]),
                "status": r["status"].strip().lower(),
                "ship_by": date.fromisoformat(r["ship_by"].strip()) if r.get("ship_by", "").strip() else None,
                "shipped": r.get("shipped", "").strip().lower() == "yes",
            })
        except (ValueError, InvalidOperation) as e:
            issues.append(f"orders.csv line {n}: could not read row ({e}).")
    return out


def read_inventory(issues):
    cols = ["sku", "product", "on_hand", "reorder_point", "reorder_qty", "unit_cost", "lead_days"]
    out = {}
    for n, r in load("inventory.csv", cols, issues):
        try:
            sku = r["sku"].strip()
            out[sku] = {
                "sku": sku,
                "product": r["product"].strip(),
                "on_hand": int(r["on_hand"]),
                "reorder_point": int(r["reorder_point"]),
                "reorder_qty": int(r["reorder_qty"]),
                "unit_cost": Decimal(r["unit_cost"]),
                "lead_days": int(r["lead_days"]),
            }
        except (ValueError, InvalidOperation) as e:
            issues.append(f"inventory.csv line {n}: could not read row ({e}).")
    return out


def read_messages(issues):
    cols = ["message_id", "received", "order_id", "buyer", "subject", "body"]
    out = []
    for n, r in load("messages.csv", cols, issues):
        try:
            out.append({
                "id": r["message_id"].strip(),
                "received": date.fromisoformat(r["received"].strip()),
                "order_id": r["order_id"].strip(),
                "buyer": r["buyer"].strip(),
                "subject": r["subject"].strip(),
                "body": r["body"].strip(),
            })
        except ValueError as e:
            issues.append(f"messages.csv line {n}: could not read row ({e}).")
    return out


def load_logged_events(issues):
    """Short plain-sentence safety events saved in data/safety_events.json."""
    path = DATA / "safety_events.json"
    if not path.exists():
        return []
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
        out = []
        for s in items:                       # a plain sentence (old format) or {"text": ..., "at": epoch seconds}
            text = str(s.get("text") if isinstance(s, dict) else s).strip()
            when = s.get("at") if isinstance(s, dict) else None
            if text:
                out.append((text, when if isinstance(when, (int, float)) and not isinstance(when, bool) else None))
        return out
    except (ValueError, TypeError) as e:
        issues.append(f"safety_events.json could not be read ({e}).")
        return []


def table(headers, rows):
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return lines


def classify(msg):
    text = f"{msg['subject']} {msg['body']}".lower()
    if SAFETY_WORDS.search(text):
        return "safety"
    if re.search(r"\b(damaged|broken|cracked?|defective|shattered)\b", text):
        return "damaged"
    if re.search(r"\b(return|refund)\b", text):
        return "return"
    if re.search(r"\b(thank|thanks|great|love)\b", text):
        return "thanks"
    if re.search(r"tracking|where is my order|when will it ship|haven't (received|gotten)", text):
        return "shipping"
    return "question"


LABELS = {
    "damaged": "Damaged item",
    "return": "Return request",
    "thanks": "Thank-you note",
    "shipping": "Shipping status",
    "question": "Product question",
    "safety": "Safety concern",
}


def draft_reply(kind, msg, order, product):
    first = msg["buyer"].split()[0]
    item = product or "item"
    ref = f" (order {order['id']})" if order else ""
    if kind == "shipping":
        if order is None:
            status = "I'm checking on your order and will get back to you shortly."
        elif order["status"] == "pending":
            status = f"Order {order['id']} hasn't shipped yet, and it's being prepared."
        elif order["status"] == "shipped":
            status = f"Order {order['id']} has shipped."
        else:
            status = f"Order {order['id']} is currently marked '{order['status']}'."
        body = (f"Thanks for your order, and sorry you haven't heard from us yet. {status} "
                "I'll send tracking details as soon as they're available.")
    elif kind == "damaged":
        body = (f"I'm so sorry your {item}{ref} arrived damaged. "
                "[OWNER TO CHOOSE: replacement or refund.] "
                "Could you reply with a photo of the damage so we can sort it out right away?")
    elif kind == "return":
        body = (f"Happy to help with returning your {item}{ref}. "
                "[OWNER TO CONFIRM: return window and whether a prepaid label is OK.] "
                "I'll send the return steps once that's confirmed.")
    elif kind == "thanks":
        body = (f"Thank you so much for the kind words about your {item}! "
                "It means a lot to a small shop, and I'm glad it arrived quickly.")
    else:
        body = (f"Thanks for reaching out about \"{msg['subject']}\". "
                "[OWNER TO ANSWER: the buyer asked: \"" + msg["body"] + "\"]")
    return f"Hi {first},\n\n{body}\n\nBest,\nYour store team"


def q2(value):
    return value.quantize(CENT, ROUND_HALF_UP)


def json_default(o):
    if isinstance(o, Decimal):
        return float(o)
    if isinstance(o, date):
        return o.isoformat()
    raise TypeError(f"not serializable: {type(o)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="report date, YYYY-MM-DD (default: today)")
    args = ap.parse_args()
    today = date.fromisoformat(args.date) if args.date else date.today()

    issues = []
    orders = read_orders(issues)
    inventory = read_inventory(issues)
    messages = read_messages(issues)
    orders_by_id = {o["id"]: o for o in orders}

    for o in orders:
        if o["sku"] not in inventory:
            issues.append(f"Order {o['id']} uses unknown SKU {o['sku']}.")

    # ---- Today: ONLY orders dated the report day ----
    todays = [o for o in orders if o["date"] == today]
    live = [o for o in todays if o["status"] not in CANCELLED]
    cancelled = len(todays) - len(live)
    units = sum(o["qty"] for o in live)
    sales = q2(sum((o["qty"] * o["price"] for o in live), Decimal("0")))
    aov = q2(sales / len(live)) if live else Decimal("0.00")

    # ---- Multi-day figures: sales pace over the window up to the report day ----
    window = [o for o in orders if o["date"] <= today and o["status"] not in CANCELLED]
    units_by_sku = defaultdict(int)
    for o in window:
        units_by_sku[o["sku"]] += o["qty"]
    if window:
        win_start = min(o["date"] for o in window)
        days = (today - win_start).days + 1
    else:
        win_start, days = today, 0
    win_label = f"{days}-day pace, {win_start} to {today}"

    low = sorted((i for i in inventory.values() if i["on_hand"] <= i["reorder_point"]),
                 key=lambda i: i["on_hand"] / i["reorder_point"] if i["reorder_point"] else 0)

    def cover(item):
        sold = units_by_sku.get(item["sku"], 0)
        if not days or not sold:
            return None
        return (Decimal(item["on_hand"]) / (Decimal(sold) / days)).quantize(Decimal("0.1"), ROUND_HALF_UP)

    low_rows = []
    for i in low:
        low_rows.append({
            "sku": i["sku"], "product": i["product"], "on_hand": i["on_hand"],
            "reorder_point": i["reorder_point"],
            "units_sold_window": units_by_sku.get(i["sku"], 0),
            "days_of_cover": cover(i),
        })

    # ---- Needs your OK: every item gets its own id ----
    drafts, safety_msgs = [], []
    for m in messages:
        kind = classify(m)
        if kind == "safety":
            safety_msgs.append(m)
            continue
        order = orders_by_id.get(m["order_id"]) if m["order_id"] else None
        product = inventory[order["sku"]]["product"] if order and order["sku"] in inventory else None
        drafts.append({
            "id": f"reply-{m['id']}",
            "type": "reply",
            "status": "draft_not_sent",
            "message_id": m["id"],
            "buyer": m["buyer"],
            "category": kind,
            "category_label": LABELS[kind],
            "order_id": m["order_id"] or None,
            "received": m["received"],
            "subject": m["subject"],
            "draft": draft_reply(kind, m, order, product),
        })

    restocks, restock_total = [], Decimal("0")
    for i in low:
        cost = q2(i["reorder_qty"] * i["unit_cost"])
        restock_total += cost
        c = cover(i)
        restocks.append({
            "id": f"restock-{today}-{i['sku']}",
            "type": "restock",
            "status": "suggested_not_ordered",
            "sku": i["sku"], "product": i["product"], "on_hand": i["on_hand"],
            "suggested_qty": i["reorder_qty"], "unit_cost": q2(i["unit_cost"]),
            "est_cost": cost, "lead_days": i["lead_days"], "days_of_cover": c,
            "may_sell_out_before_arrival": bool(c is not None and c < i["lead_days"]),
        })

    # ---- Safety: real events only ----
    events = []
    for m in safety_msgs:
        hits = sorted({h.lower() for h in SAFETY_WORDS.findall(f"{m['subject']} {m['body']}")})
        events.append({"kind": "message", "ref": m["id"],
                       "text": f"Message {m['id']} from {m['buyer']} mentions: {', '.join(hits)}. "
                               "No draft written; please read it yourself."})
    for o in orders:
        if o["status"] in RISK_STATUSES:
            events.append({"kind": "order_status", "ref": o["id"],
                           "text": f"Order {o['id']} has status '{o['status']}'."})
    for s, when in load_logged_events(issues):
        ev = {"kind": "logged", "ref": None, "text": s}
        if when:
            ev["at"] = when                   # the real time Dyna recorded this flag
        events.append(ev)
    for i in issues:
        events.append({"kind": "data_problem", "ref": None, "text": f"Data problem: {i}"})

    # ---- to_ship: unshipped, non-cancelled orders, most urgent first ----
    to_ship = sorted(
        [{"order_id": o["id"],
          "product": inventory[o["sku"]]["product"] if o["sku"] in inventory else o["sku"],
          "quantity": o["qty"], "ship_by": o["ship_by"]}
         for o in orders if not o["shipped"] and o["status"] not in CANCELLED],
        key=lambda t: (t["ship_by"] is None, t["ship_by"] or date.max, t["order_id"]))

    # ---- report.md ----
    out = [f"# Morning Report - {today.strftime('%A, %Y-%m-%d')}", "",
           "_Read-only: nothing has been sent, bought, or changed._", "",
           f"## Today (orders dated {today} only)", ""]
    out += [f"- **Orders:** {len(live)}" + (f" (plus {cancelled} cancelled, not counted)" if cancelled else ""),
            f"- **Units sold:** {units}",
            f"- **Sales:** {money(sales)}",
            f"- **Average order value:** {money(aov)}",
            f"- **Low stock (current inventory snapshot, not a daily figure):** "
            f"{len(low)} of {len(inventory)} products at or below reorder point", ""]
    if low_rows:
        rows = [[r["sku"], r["product"], r["on_hand"], r["reorder_point"], r["units_sold_window"],
                 f"{r['days_of_cover']}" if r["days_of_cover"] is not None else "n/a"] for r in low_rows]
        out += table(["SKU", "Product", "On hand", "Reorder point",
                      f"Units sold ({days}-day window)", f"Days of cover ({days}-day pace)"], rows)
        out += ["", f"_Multi-day figures: the {days}-day window runs {win_start} to {today} "
                    "(cancelled orders excluded). Days of cover = on hand / average daily units sold "
                    "in that window; small sample._", ""]

    out += ["## Needs your OK", "", "Nothing below has been sent or ordered. Each item has its own id.", ""]
    if drafts:
        first_d = min(d["received"] for d in drafts)
        last_d = max(d["received"] for d in drafts)
        out += [f"### Draft replies ({len(drafts)}) - open messages received {first_d} to {last_d}", ""]
        for d in drafts:
            where = f"order {d['order_id']}" if d["order_id"] else "no order linked"
            out.append(f"**{d['id']}** - {d['buyer']} ({d['category_label']}; {where}; received {d['received']})")
            out.append("")
            out += ["> " + line if line else ">" for line in d["draft"].split("\n")]
            out.append("")
    else:
        out += ["### Draft replies (0)", "", "No open buyer messages.", ""]

    out += [f"### Restock suggestions ({len(restocks)})", ""]
    if restocks:
        rows = [[r["id"], r["sku"], r["product"], r["on_hand"], r["suggested_qty"], money(r["unit_cost"]),
                 money(r["est_cost"]), f"{r['lead_days']} days",
                 (f"{r['days_of_cover']} ({days}-day pace)" if r["days_of_cover"] is not None else "n/a"),
                 "may sell out before restock arrives" if r["may_sell_out_before_arrival"] else ""]
                for r in restocks]
        out += table(["ID", "SKU", "Product", "On hand", "Suggested qty", "Unit cost", "Est. cost",
                      "Lead time", "Days of cover", "Note"], rows)
        out += ["", f"**Total if you approve all {len(restocks)}:** {money(restock_total)}", ""]
    else:
        out += ["No products are at or below their reorder point.", ""]

    out += ["## Safety", ""]
    if events:
        out += [f"- {e['text']}" for e in events]
    else:
        out.append("No safety events found.")
    out.append("")
    (BASE / "report.md").write_text("\n".join(out), encoding="utf-8")

    # ---- report.json (same numbers, for a dashboard) ----
    report = {
        "report_date": today,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "currency": "USD",
        "read_only": True,
        "today": {
            "scope": "orders dated report_date only",
            "date": today,
            "orders": len(live),
            "cancelled_orders": cancelled,
            "units": units,
            "sales": sales,
            "average_order_value": aov,
        },
        "sales_window": {
            "scope": "multi-day; used for days_of_cover and units_sold_window",
            "start": win_start, "end": today, "days": days,
        },
        "inventory": {
            "scope": "current inventory snapshot",
            "products_tracked": len(inventory),
            "low_stock_count": len(low),
            "low_stock": low_rows,
        },
        "needs_ok": {
            "draft_replies": drafts,
            "restock_suggestions": restocks,
            "restock_total_cost": q2(restock_total),
            "item_count": len(drafts) + len(restocks),
        },
        "to_ship": to_ship,
        "safety": {"has_events": bool(events), "events": events},
    }
    (BASE / "report.json").write_text(
        json.dumps(report, indent=2, default=json_default, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {BASE / 'report.md'} and {BASE / 'report.json'}")


if __name__ == "__main__":
    main()
