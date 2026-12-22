#!/usr/bin/env python3
"""Dyna's ungated check: can this store sell an ASIN as new, or does Amazon want an approval first?

Read-only. Asks one public Amazon endpoint (Selling Partner API, Listings Restrictions, 2021-08-01):
    GET /listings/2021-08-01/restrictions?asin=...&sellerId=...&marketplaceIds=...&conditionType=new_new
An empty "restrictions" list means UNGATED. Anything else means GATED, with Amazon's own reasons
and, when Amazon gives one, the link where the seller can ask for approval.

Written for this challenge from Amazon's public API documentation (builds on check_gated.py).
Nothing here lists, prices, orders or changes anything on Amazon.

Speed and safety:
- One lane: calls start at least GAP seconds apart (Amazon allows 5 a second for this call; we use ~4).
- Amazon says "too fast" (429) or has a hiccup (5xx): wait 1, 2, 4, 8 seconds, then give up on that product.
- Answers are remembered for TTL_DAYS in data/private/ungated.json, so a product is never asked twice.
- A failed check is never remembered, so the next scan tries it again.
"""
import json, os, re, sys, threading, time
import urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PRIVATE = os.path.join(HERE, "data", "private")
CACHE_FILE = os.path.join(PRIVATE, "ungated.json")
HOST = "https://sellingpartnerapi-na.amazon.com"
PATH = "/listings/2021-08-01/restrictions"
MARKET = "ATVPDKIKX0DER"
UA = "Dyna/0.1 (automated agent; Language=Python)"
GAP = 0.25            # seconds between the starts of two Amazon calls
RETRY_WAITS = (1, 2, 4, 8)
TTL_DAYS = 7
MAX_ENTRIES = 50000

_LOCK = threading.Lock()
_LAST = [0.0]
_CACHE = None


class UngatedError(Exception):
    """Amazon gave no usable answer for this product. The caller skips it and carries on."""


def _pace():
    with _LOCK:
        wait = GAP - (time.time() - _LAST[0])
        if wait > 0:
            time.sleep(wait)
        _LAST[0] = time.time()


def _load():
    global _CACHE
    if _CACHE is None:
        try:
            with open(CACHE_FILE, encoding="utf-8") as f:
                data = json.load(f)
            _CACHE = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            _CACHE = {}
    return _CACHE


def flush():
    cache = _load()
    if len(cache) > MAX_ENTRIES:
        keep = sorted(cache.items(), key=lambda kv: kv[1].get("ts", 0), reverse=True)[:MAX_ENTRIES]
        cache.clear()
        cache.update(keep)
    os.makedirs(PRIVATE, exist_ok=True)
    with open(CACHE_FILE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(cache, f)
    os.replace(CACHE_FILE + ".tmp", CACHE_FILE)


def seller_id():
    with open(os.path.join(HERE, "data", "seller_id.txt")) as f:
        return f.read().strip()


def parse(data):
    """Turns Amazon's answer into a small verdict. Pure function: no network, easy to test.

    gated:  False = ungated, True = gated, None = the ASIN is not sold in this store.
    """
    found = data.get("restrictions") if isinstance(data, dict) else None
    if not isinstance(found, list):
        raise UngatedError("unexpected answer from Amazon")
    reasons = [r for item in found if isinstance(item, dict) for r in (item.get("reasons") or []) if isinstance(r, dict)]
    codes = sorted({str(r.get("reasonCode", "")).upper() for r in reasons if r.get("reasonCode")})
    messages = []
    for r in reasons:
        text = str(r.get("message", "")).strip()
        if text and text not in messages:
            messages.append(text)
    link = None
    for r in reasons:
        for l in r.get("links") or []:
            if isinstance(l, dict) and l.get("resource"):
                link = str(l["resource"])
                break
        if link:
            break
    if not found:
        gated = False
    elif "ASIN_NOT_FOUND" in codes:
        gated = None
    else:
        gated = True
    return {"gated": gated, "codes": codes, "messages": messages[:3], "approval_url": link}


def _fetch(asin, token, seller):
    query = urllib.parse.urlencode({"asin": asin, "sellerId": seller, "marketplaceIds": MARKET,
                                    "conditionType": "new_new", "reasonLocale": "en_US"})
    request = urllib.request.Request(HOST + PATH + "?" + query,
                                     headers={"x-amz-access-token": token, "User-Agent": UA})
    for attempt in range(len(RETRY_WAITS) + 1):
        _pace()
        try:
            with urllib.request.urlopen(request, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 403:
                raise UngatedError("Amazon said no (403): no permission for the restrictions check")
            if (e.code == 429 or e.code >= 500) and attempt < len(RETRY_WAITS):
                time.sleep(RETRY_WAITS[attempt])
                continue
            raise UngatedError(f"Amazon error {e.code} on the restrictions check")
        except urllib.error.URLError as e:
            raise UngatedError(f"cannot connect ({e.reason})")
        except ValueError:
            raise UngatedError("unexpected answer from Amazon")


def check(asin, token=None, seller=None, fetch=None, now=None):
    """Verdict for one ASIN: {"asin", "gated", "codes", "messages", "approval_url", "ts", "cached"}.
    Raises UngatedError when Amazon gives no answer. `fetch` is only for tests."""
    asin = str(asin).strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{10}", asin):
        raise UngatedError("not a valid ASIN")
    now = now if now is not None else time.time()
    cache = _load()
    hit = cache.get(asin)
    if isinstance(hit, dict) and now - hit.get("ts", 0) < TTL_DAYS * 86400:
        return dict(hit, asin=asin, cached=True)
    token = token or os.environ.get("SPAPI_ACCESS_TOKEN")
    if fetch is None and not token:
        raise UngatedError("this sandbox has no Amazon access")
    data = (fetch or _fetch)(asin, token, seller or seller_id())
    verdict = dict(parse(data), ts=now)
    cache[asin] = verdict
    return dict(verdict, asin=asin, cached=False)


def label(v):
    """One plain sentence for the dashboard and the morning report."""
    if v["gated"] is False:
        return "Ungated: you can list it new."
    if v["gated"] is None:
        return "Not sold in the US store."
    return "Gated: Amazon wants approval first." + (" You can ask here: " + v["approval_url"] if v.get("approval_url") else "")


def main():
    asin = sys.argv[1] if len(sys.argv) == 2 else ""
    try:
        v = check(asin)
        flush()
    except UngatedError as e:
        sys.exit(f"FAILED: {e}")
    print(f"{v['asin']}: {label(v)}" + ("  (saved answer)" if v["cached"] else ""))
    for m in v["messages"]:
        print(" -", m)


if __name__ == "__main__":
    main()
