#!/usr/bin/env python3
"""Read-only: saves the last 90 days of Amazon orders to data/amazon_orders.json. No buyer details, no money."""
import collections, datetime, json, os, sys
import urllib.error, urllib.parse, urllib.request

URL = "https://sellingpartnerapi-na.amazon.com/orders/2026-01-01/orders"
AGENT = "Dyna/0.1 (automated agent; Language=Python)"
HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    token = os.environ.get("SPAPI_ACCESS_TOKEN")
    if not token:
        sys.exit("FAILED: this sandbox has no Amazon access (SPAPI_ACCESS_TOKEN is missing).")
    since = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=90)
    params = {"marketplaceIds": "ATVPDKIKX0DER", "createdAfter": since.strftime("%Y-%m-%dT%H:%M:%SZ"),
              "includedData": "FULFILLMENT", "maxResultsPerPage": 100}
    orders, page = [], None
    for _ in range(5):
        query = dict(params, paginationToken=page) if page else params
        request = urllib.request.Request(URL + "?" + urllib.parse.urlencode(query),
                                         headers={"x-amz-access-token": token, "User-Agent": AGENT})
        try:
            with urllib.request.urlopen(request, timeout=30) as r:
                data = json.load(r)
        except urllib.error.HTTPError as e:
            sys.exit(f"FAILED ({e.code}): {e.read().decode(errors='replace')[:200]}")
        except urllib.error.URLError as e:
            sys.exit(f"FAILED: cannot connect ({e.reason})")
        for o in data.get("orders") or []:
            f = o.get("fulfillment") or {}
            orders.append({
                "order_id": o.get("orderId"),
                "created": o.get("createdTime"),
                "status": f.get("fulfillmentStatus", "UNKNOWN"),
                "fulfilled_by": f.get("fulfilledBy"),
                "ship_by": (f.get("shipByWindow") or {}).get("latestDateTime"),
                "items": [{"product": (i.get("product") or {}).get("title"),
                           "sku": (i.get("product") or {}).get("sellerSku"),
                           "quantity": i.get("quantityOrdered")} for i in o.get("orderItems") or []],
            })
        page = (data.get("pagination") or {}).get("nextToken")
        if not page:
            break
    os.makedirs(os.path.join(HERE, "data"), exist_ok=True)
    with open(os.path.join(HERE, "data", "amazon_orders.json"), "w", encoding="utf-8") as out:
        json.dump({"read_at": datetime.datetime.now().isoformat(timespec="seconds"), "orders": orders}, out, indent=1)
    print(f"OK: saved {len(orders)} orders", dict(collections.Counter(o["status"] for o in orders)))
    print("Waiting to ship:", sum(o["status"] in ("UNSHIPPED", "PARTIALLY_SHIPPED") for o in orders))


if __name__ == "__main__":
    main()
