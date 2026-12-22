#!/usr/bin/env python3
"""Read-only: reads this store's own orders (90 days), FBA stock and account status from Amazon and prints ONE small JSON.
It runs inside Dyna's OpenShell sandbox (the token lives there) and only does GET requests. No buyer names, no addresses, no order numbers."""
import datetime, json, os, sys, time
import urllib.error, urllib.parse, urllib.request

BASE = "https://sellingpartnerapi-na.amazon.com"
MARKET = "ATVPDKIKX0DER"
AGENT = "Dyna/0.1 (automated agent; Language=Python)"
TOKEN = os.environ.get("SPAPI_ACCESS_TOKEN")


def get(path, query, tries=3):
    url = BASE + path + "?" + urllib.parse.urlencode(query)
    for n in range(tries):
        req = urllib.request.Request(url, headers={"x-amz-access-token": TOKEN, "User-Agent": AGENT})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and n < tries - 1:
                time.sleep(2 ** (n + 1))
                continue
            raise RuntimeError("%s answered %s" % (path, e.code))
        except urllib.error.URLError as e:
            raise RuntimeError("cannot connect (%s)" % e.reason)


def amount(node):
    """First money amount found inside a proceeds block (the shape differs a little between API versions)."""
    if isinstance(node, dict):
        for k in ("amount", "Amount"):
            if k in node:
                try:
                    return float(node[k])
                except (TypeError, ValueError):
                    pass
        for k in ("proceedsTotal", "grandTotal", "total", "itemTotal"):
            if k in node:
                v = amount(node[k])
                if v is not None:
                    return v
        for v in node.values():
            a = amount(v)
            if a is not None:
                return a
    return None


def orders():
    since = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=90)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out, token = [], None
    for _ in range(12):
        q = {"marketplaceIds": MARKET, "createdAfter": since, "includedData": "FULFILLMENT,PROCEEDS", "maxResultsPerPage": 100}
        if token:
            q["paginationToken"] = token
        data = get("/orders/2026-01-01/orders", q)
        for o in data.get("orders") or []:
            f = o.get("fulfillment") or {}
            items = []
            for i in o.get("orderItems") or []:
                p = i.get("product") or {}
                items.append({"sku": p.get("sellerSku"), "product": (p.get("title") or "")[:80], "qty": int(i.get("quantityOrdered") or 0),
                              "amount": amount(i.get("proceeds"))})
            try:
                t = datetime.datetime.fromisoformat(str(o.get("createdTime")).replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
            out.append({"t": t, "status": f.get("fulfillmentStatus", "UNKNOWN"), "by": f.get("fulfilledBy"),
                        "ship_by": (f.get("shipByWindow") or {}).get("latestDateTime"), "items": items})
        token = (data.get("pagination") or {}).get("nextToken")
        if not token:
            break
        time.sleep(1)
    return out


def inventory():
    out, token = [], None
    for _ in range(10):
        q = {"details": "true", "granularityType": "Marketplace", "granularityId": MARKET, "marketplaceIds": MARKET}
        if token:
            q["nextToken"] = token
        data = get("/fba/inventory/v1/summaries", q)
        for r in (data.get("payload") or {}).get("inventorySummaries") or []:
            d = r.get("inventoryDetails") or {}
            out.append({"sku": r.get("sellerSku"), "asin": r.get("asin"), "product": (r.get("productName") or "")[:80],
                        "fulfillable": int(d.get("fulfillableQuantity") or 0),
                        "inbound": int((d.get("inboundWorkingQuantity") or 0) + (d.get("inboundShippedQuantity") or 0) + (d.get("inboundReceivingQuantity") or 0)),
                        "reserved": int((d.get("reservedQuantity") or {}).get("totalReservedQuantity") or 0),
                        "total": int(r.get("totalQuantity") or 0)})
        token = (data.get("pagination") or {}).get("nextToken") or (data.get("payload") or {}).get("nextToken")
        if not token:
            break
        time.sleep(1)
    return out


def health():
    data = get("/sellers/v1/marketplaceParticipations", {})
    for row in data.get("payload") or []:
        m, p = row.get("marketplace") or {}, row.get("participation") or {}
        if m.get("id") == MARKET:
            return {"participating": bool(p.get("isParticipating")), "suspended_listings": bool(p.get("hasSuspendedListings")),
                    "store": str(row.get("storeName") or "")[:60]}
    return {"participating": None, "suspended_listings": None, "store": ""}


def main():
    if not TOKEN:
        sys.exit("FAILED: this sandbox has no Amazon access.")
    result, problems = {"read_at": time.time()}, []
    for name, fn in (("orders", orders), ("inventory", inventory), ("health", health)):
        try:
            result[name] = fn()
        except RuntimeError as e:
            problems.append(str(e))
    result["problems"] = problems
    print(json.dumps(result))


if __name__ == "__main__":
    main()
