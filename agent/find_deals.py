#!/usr/bin/env python3
"""Read-only deal finder: searches Amazon's catalog for a keyword, keeps the products this
store searches, and for each one works out the most you should pay to still make
your profit target:  Max Buy Price = Buy Box price - Amazon fees - profit target.

Use: python3 find_deals.py "keywords" [profit target: dollars like 5, or ROI like 30%]
Only reads from Amazon. It never lists, prices, orders or changes anything."""
import json, os, re, sys, threading, time
import urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    import catalog_db   # the owner's product file, if it was imported
except ImportError:
    catalog_db = None
import check_buy  # fees_for() and max_buy() live there; importing it runs nothing
import ungated    # can this store sell it new? (read-only restrictions check, answers kept 7 days)

HOST = "https://sellingpartnerapi-na.amazon.com"
MARKET = "ATVPDKIKX0DER"
UA = "Dyna/0.1 (automated agent; Language=Python)"
CANDIDATES = 15   # products checked per search (keeps within Amazon's rate limits)
KEEP = 6          # deals shown
PAUSE = 2.2       # seconds between Amazon calls


class Problem(Exception):
    pass


# Amazon allows each kind of call its own speed: catalog search 2, fee estimate 1, offers (Buy Box) only 1 every 2 seconds.
# Waiting 2.2 seconds before EVERY call made her about 3 times slower than needed. Now each kind waits only for its own limit.
GAP = {"catalog": 0.55, "fees": 1.1, "offers": 2.1, "pricing": 2.1, "feesbatch": 2.1}   # pricing + feesbatch: 20 products per call, 0.5 calls a second
_LAST = {}
_LOCK = threading.Lock()


def pace(path):
    """One lane per kind of call: each call may only START GAP seconds after the one before it. Safe to use from several threads."""
    kind = "catalog" if "/catalog/" in path else "pricing" if "competitivePrice" in path else "feesbatch" if path.endswith("/feesEstimate") and "/items/" not in path else "fees" if "feesEstimate" in path else "offers" if "offers" in path else None
    if kind:
        with _LOCK:
            wait = GAP[kind] - (time.time() - _LAST.get(kind, 0))
            if wait > 0:
                time.sleep(wait)
            _LAST[kind] = time.time()


def get(path, params, token):
    pace(path)
    url = HOST + path + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"x-amz-access-token": token, "User-Agent": UA})
    for attempt in (1, 2, 3):
        try:
            with urllib.request.urlopen(request, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 3:
                time.sleep(6 * attempt)     # Amazon says "too fast": wait, then try again
                continue
            if e.code == 403:
                raise Problem("Amazon said no (403). This app may not have the permission for: " + path.split("/")[1])
            raise Problem(f"Amazon error {e.code} on {path.split('/')[1]}")
        except urllib.error.URLError as e:
            raise Problem(f"cannot connect ({e.reason})")
        except ValueError:
            raise Problem("unexpected answer from Amazon")


def search(words, token, nodes=None):
    return search_page(words, token, nodes)[0]


def search_page(words, token, nodes=None, page=None):
    """Catalog search. nodes = Amazon browse-node ids that narrow it to one category; page = the token for the next page.
    Returns (products, token for the following page or None)."""
    query = {"keywords": words, "marketplaceIds": MARKET, "includedData": "summaries,salesRanks,relationships",
             "pageSize": 20, "locale": "en_US"}
    ids = ",".join(str(n) for n in (nodes or [])[:3] if re.fullmatch(r"\d{1,15}", str(n)))
    if ids:
        query["classificationIds"] = ids
    if page and re.fullmatch(r"[A-Za-z0-9_=+/.-]{1,2000}", page):
        query["pageToken"] = page
    try:
        data = get("/catalog/2022-04-01/items", query, token)
    except Problem as p:
        if ids and "error 400" in str(p):   # a node id Amazon does not accept: search by words alone
            query.pop("classificationIds", None)
            data = get("/catalog/2022-04-01/items", query, token)
        else:
            raise
    nxt = (data.get("pagination") or {}).get("nextToken")
    nxt = nxt if isinstance(nxt, str) else None
    found = []
    for item in data.get("items") or []:
        asin = str(item.get("asin") or "")
        if not re.fullmatch(r"[A-Z0-9]{10}", asin):
            continue
        summary = (item.get("summaries") or [{}])[0]
        rank = None
        try:
            rank = int(item["salesRanks"][0]["displayGroupRanks"][0]["rank"])
        except (KeyError, IndexError, TypeError, ValueError):
            pass
        variation = any(r.get("type") == "VARIATION" for group in (item.get("relationships") or [])
                        for r in (group.get("relationships") or [])) if "relationships" in item else None
        found.append({"asin": asin, "title": str(summary.get("itemName") or asin)[:90],
                      "brand": str(summary.get("brand") or "")[:40], "rank": rank,
                      "category": str(summary.get("websiteDisplayGroupName") or "")[:40], "variation": variation,
                      "browse": (str((summary.get("browseClassification") or {}).get("classificationId") or ""),
                                 str((summary.get("browseClassification") or {}).get("displayName") or "")[:60])})
    return found, nxt


def offers(asin, token):
    """Returns (Buy Box price or None, FBA seller count, FBM seller count)."""
    data = get(f"/products/pricing/v0/items/{asin}/offers", {
        "MarketplaceId": MARKET, "ItemCondition": "New", "CustomerType": "Consumer"}, token)
    summary = (data.get("payload") or {}).get("Summary") or {}
    price = None
    for b in summary.get("BuyBoxPrices") or []:
        amount = (b.get("ListingPrice") or b.get("LandedPrice") or {}).get("Amount")
        if amount:
            price = float(amount)
            break
    fba = fbm = 0
    for n in summary.get("NumberOfOffers") or []:
        if str(n.get("condition", "")).lower() != "new":
            continue
        if n.get("fulfillmentChannel") == "Amazon":
            fba += int(n.get("OfferCount") or 0)
        else:
            fbm += int(n.get("OfferCount") or 0)
    return price, fba, fbm


def fee_split(asin, price, token):
    """Amazon's FBA fee estimate with the referral and FBA parts. Calculates a number, changes nothing."""
    body = {"FeesEstimateRequest": {
        "MarketplaceId": MARKET, "IsAmazonFulfilled": True, "Identifier": "dyna-" + asin,
        "PriceToEstimateFees": {"ListingPrice": {"CurrencyCode": "USD", "Amount": price}}}}
    pace("/products/fees/v0/items/x/feesEstimate")
    request = urllib.request.Request(f"{HOST}/products/fees/v0/items/{asin}/feesEstimate",
                                     data=json.dumps(body).encode(), method="POST", headers={
        "x-amz-access-token": token, "User-Agent": UA, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as r:
            data = json.load(r)
    except (urllib.error.HTTPError, urllib.error.URLError, ValueError):
        return None
    result = (data.get("payload") or {}).get("FeesEstimateResult") or {}
    estimate = result.get("FeesEstimate") or {}
    total = (estimate.get("TotalFeesEstimate") or {}).get("Amount")
    if result.get("Status") != "Success" or total is None:
        return None
    parts = {d.get("FeeType"): float((d.get("FinalFee") or {}).get("Amount") or 0) for d in estimate.get("FeeDetailList") or []}
    return {"total": float(total), "referral": parts.get("ReferralFee"), "fba": parts.get("FBAFees")}


def _post(path, body, token):
    """POST that only asks Amazon to calculate something (fees); same patience rules as get()."""
    pace(path)
    for attempt in (1, 2, 3):
        request = urllib.request.Request(HOST + path, data=json.dumps(body).encode(), method="POST", headers={
            "x-amz-access-token": token, "User-Agent": UA, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 3:
                time.sleep(6 * attempt)
                continue
            if e.code == 403:
                raise Problem("Amazon said no (403). This app may not have the permission for: " + path.split("/")[1])
            raise Problem(f"Amazon error {e.code} on {path.split('/')[1]}")
        except urllib.error.URLError as e:
            raise Problem(f"cannot connect ({e.reason})")
        except ValueError:
            raise Problem("unexpected answer from Amazon")


BATCH = 20     # products per price call and per fee call (Amazon's limit)


def batch_prices(asins, token):
    """Buy Box price and number of NEW offers for up to 20 products in ONE call (Amazon's batch offers request).
    Returns {asin: (Buy Box price or None, new offers count)}."""
    data = get("/products/pricing/v0/competitivePrice", {"MarketplaceId": MARKET, "Asins": ",".join(asins), "ItemType": "Asin",
                                                          "CustomerType": "Consumer"}, token)
    out = {}
    for row in data.get("payload") or []:
        asin = row.get("ASIN") or ((row.get("Product") or {}).get("Identifiers") or {}).get("MarketplaceASIN", {}).get("ASIN")
        if not asin:
            continue
        info = (row.get("Product") or {}).get("CompetitivePricing") or {}
        price = None
        for p in info.get("CompetitivePrices") or []:
            if str(p.get("CompetitivePriceId")) == "1" and str(p.get("condition", "New")).lower() == "new":
                amount = ((p.get("Price") or {}).get("ListingPrice") or (p.get("Price") or {}).get("LandedPrice") or {}).get("Amount")
                if amount:
                    price = float(amount)
                    break
        count = 0
        for n in info.get("NumberOfOfferListings") or []:
            if str(n.get("condition", "")).lower() == "new":
                count = max(count, int(n.get("Count") or 0))
        out[asin] = (price, count)
    return out


def batch_fees(items, token):
    """Amazon's FBA fee estimate for up to 20 (asin, price) pairs in ONE call. Returns {asin: {total, referral, fba} or None}."""
    body = [{"IdType": "ASIN", "IdValue": a, "FeesEstimateRequest": {
        "MarketplaceId": MARKET, "IsAmazonFulfilled": True, "Identifier": "dyna-" + a,
        "PriceToEstimateFees": {"ListingPrice": {"CurrencyCode": "USD", "Amount": price}}}} for a, price in items]
    data = _post("/products/fees/v0/feesEstimate", body, token)
    rows = data if isinstance(data, list) else (data.get("payload") or data.get("FeesEstimateResult") or [])
    out = {}
    for row in rows:
        row = row.get("FeesEstimateResult", row) if isinstance(row, dict) else {}
        ident = row.get("FeesEstimateIdentifier") or {}
        asin = ident.get("IdValue") or str(ident.get("SellerInputIdentifier") or "").replace("dyna-", "")
        estimate = row.get("FeesEstimate") or {}
        total = (estimate.get("TotalFeesEstimate") or {}).get("Amount")
        if not asin:
            continue
        if row.get("Status") != "Success" or total is None:
            out[asin] = None
            continue
        parts = {d.get("FeeType"): float((d.get("FinalFee") or {}).get("Amount") or 0) for d in estimate.get("FeeDetailList") or []}
        out[asin] = {"total": float(total), "referral": parts.get("ReferralFee"), "fba": parts.get("FBAFees")}
    return out


WORTH_SELLERS = 2      # "worth it" = profit room AND at least this many sellers on the listing (one seller usually means a private label)
ON_FIND = None          # optional hook(kind, item): called the moment a worth-it product is found, so the dashboard shows it at once
MAX_PAGES = 3          # result pages read per search to find products she has not seen yet


def fresh_candidates(words, token, nodes, limit, memory, key, min_rank=None):
    """Products from the search that Dyna has not looked at recently. Carries on from where the last scan stopped."""
    def keep(c):                       # "Best Sellers" picks: only products that sell well (a good sales rank)
        return min_rank is None or (isinstance(c.get("rank"), int) and c["rank"] <= min_rank)
    if catalog_db is not None and catalog_db.available():     # the owner's own product file first: far more products than the catalog search
        ckey = (key or words) + "|file"
        last = int(memory.cursor(ckey) or 0) if memory is not None else 0
        got, reached = catalog_db.candidates(key or words, words, last, limit, memory.recent if memory is not None else (lambda a: False), min_rank)
        if memory is not None:
            memory.set_cursor(ckey, str(reached) if reached else None)
        if got:
            return got
    if memory is None:
        return [c for c in search(words, token, nodes) if keep(c)][:limit]
    out, page = [], memory.cursor(key)
    after = None
    for _ in range(MAX_PAGES):
        try:
            items, after = search_page(words, token, nodes, page)
        except Problem as p:
            if page and "error 400" in str(p):    # the saved place expired: start the search again
                page, after = None, None
                memory.set_cursor(key, None)
                continue
            raise
        out += [c for c in items if keep(c) and not memory.recent(c["asin"])]
        if len(out) >= limit or not after:
            break
        page = after
        time.sleep(0.6)
    # if this page still holds products she has not reached, come back to it next time; else move on
    memory.set_cursor(key, page if len(out) > limit else after)
    return out[:limit]


# Running totals for the progress line (one scan = one process, so they start at zero each scan).
# ungated = products this store can sell new; new = the ones Amazon had to be asked about just now (not saved answers).
STATS = {"ungated": 0, "new": 0, "gated": 0, "unknown": 0}


def _gate(asin, token, seller):
    """Ungated check for one product that already has a Buy Box and enough sellers.
    Never stops a scan: if Amazon gives no answer the product is kept and shown as "not checked yet"."""
    try:
        v = ungated.check(asin, token, seller)
    except ungated.UngatedError:
        STATS["unknown"] += 1
        return None
    if v["gated"] is False:
        STATS["ungated"] += 1
        if not v["cached"]:
            STATS["new"] += 1
    elif v["gated"] is True:
        STATS["gated"] += 1
    return v


def _gate_fields(v):
    """What the dashboard needs to file a find under "ungated" or "gated"."""
    if v is None:
        return {"gated": None, "gate_note": "Ungated check not done yet."}
    return {"gated": v["gated"], "gate_codes": v["codes"], "approval_url": v["approval_url"], "gate_note": ungated.label(v)}


def ungated_count(deals):
    """Finds Dyna can act on: ungated (or not checked yet). Gated finds are saved too, but they do not end a search."""
    return sum(1 for d in deals if d.get("gated") is not True)


def progress_line(topic, checked, total):
    """One line for the dashboard: Checked 3,480 of 478,548 in Best Sellers, 59 ungated (7 new)"""
    n = lambda x: f"{int(x):,}"
    return f"Checked {n(checked)} of {n(max(total, checked))} in {topic}, {n(STATS['ungated'])} ungated ({n(STATS['new'])} new)"


def _found(kind, item):
    if ON_FIND:
        try:
            ON_FIND(kind, item)
        except Exception:
            pass


def _skip_asins():
    """Products the owner already has (list, today's finds, waiting stock, removed). The dashboard writes this file before each scan.
    They are not checked again, so a scan only spends its checks on new products."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "skip_asins.json")) as f:
            return set(a for a in (json.load(f).get("asins") or []) if isinstance(a, str))
    except (OSError, ValueError, AttributeError):
        return set()


def scan(words, target, token, seller, limit=BATCH, progress=None, nodes=None, memory=None, key=None, min_rank=None):
    """Searches one keyword (optionally inside one category). Returns (deals, skipped counts, products checked, error text or None).
    Fast way: prices and fees come 20 products per call. If Amazon refuses a batch call, she falls back to one product at a time."""
    deals, skipped, candidates, error = [], {"no Buy Box": 0, "no profit room": 0, "other": 0}, [], None
    try:
        if progress:
            progress(0, 0, "Searching Amazon", len(deals))
        candidates = fresh_candidates(words, token, nodes, limit, memory, key or words, min_rank)
        if progress and candidates:
            progress(0, len(candidates), "Reading prices for %d products at once" % len(candidates), len(deals))
        try:
            prices = batch_prices([c["asin"] for c in candidates[:BATCH]], token) if candidates else {}
        except Problem:
            prices = None                 # batch refused (even a 403): one by one below
        if candidates and not prices:     # an answer she cannot read counts as refused too: never report "no deals" because of that
            prices = None
        if prices is None:
            return _scan_one_by_one(words, target, token, candidates, progress, memory, skipped, deals, seller)
        keep = []
        skip = _skip_asins()
        for n, c in enumerate(candidates, 1):
            if memory is not None:
                memory.mark(c["asin"], "seen")
            price, count = prices.get(c["asin"], (None, 0))
            if price is None:
                skipped["no Buy Box"] += 1
            elif c["asin"] in skip:
                skipped["already found before"] = skipped.get("already found before", 0) + 1
            elif count < WORTH_SELLERS:
                skipped["one seller (private label?)"] = skipped.get("one seller (private label?)", 0) + 1
            else:
                keep.append((c, price, count))
            if progress:
                progress(n, len(candidates), str(c.get("title") or c.get("asin") or "")[:70], len(deals))
        gate = {}                          # ungated check: only for products that passed the price and seller checks
        for g, (c, _, _) in enumerate(keep, 1):
            if progress:
                progress(len(candidates), len(candidates), "Can you sell it? Check %d of %d" % (g, len(keep)), len(deals))
            gate[c["asin"]] = _gate(c["asin"], token, seller)
        ungated.flush()
        if keep:
            try:
                fees = batch_fees([(c["asin"], price) for c, price, _ in keep], token)
            except Problem:
                fees = {c["asin"]: fee_split(c["asin"], price, token) for c, price, _ in keep}     # batch refused: one by one
            if not fees:
                fees = {c["asin"]: fee_split(c["asin"], price, token) for c, price, _ in keep}
            for c, price, count in keep:
                split = fees.get(c["asin"])
                if split is None:
                    skipped["other"] += 1
                    continue
                best = check_buy.max_buy(price, split["total"], target)
                if best <= 0:
                    skipped["no profit room"] += 1
                    continue
                deals.append(dict(c, search=words, price=price, fees=split["total"], fee_referral=split["referral"], fee_fba=split["fba"],
                                  sellers=count, sellers_fba=None, sellers_fbm=None, max_buy=round(best, 2), found=time.time(),
                                  **_gate_fields(gate.get(c["asin"]))))
                _found("deal", deals[-1])
    except Problem as p:
        error = str(p)
    if memory is not None:
        memory.flush()
    return deals, skipped, len(candidates), error


def _scan_one_by_one(words, target, token, candidates, progress, memory, skipped, deals, seller=None):
    """The slow, careful way (one price call and one fee call per product). Used only if Amazon refuses the batch calls."""
    error = None
    try:
        for n, c in enumerate(candidates, 1):
            if progress:
                progress(n, len(candidates), str(c.get("title") or c.get("asin") or "")[:70], len(deals))
            if memory is not None:
                memory.mark(c["asin"], "seen")
            price, fba, fbm = offers(c["asin"], token)
            if price is None:
                skipped["no Buy Box"] += 1
                continue
            if (fba or 0) + (fbm or 0) < WORTH_SELLERS:
                skipped["one seller (private label?)"] = skipped.get("one seller (private label?)", 0) + 1
                continue
            verdict = _gate(c["asin"], token, seller)
            split = fee_split(c["asin"], price, token)
            if split is None:
                skipped["other"] += 1
                continue
            best = check_buy.max_buy(price, split["total"], target)
            if best <= 0:
                skipped["no profit room"] += 1
                continue
            deals.append(dict(c, search=words, price=price, fees=split["total"], fee_referral=split["referral"], fee_fba=split["fba"],
                              sellers=(fba or 0) + (fbm or 0), sellers_fba=fba, sellers_fbm=fbm, max_buy=round(best, 2), found=time.time(),
                              **_gate_fields(verdict)))
            _found("deal", deals[-1])
    except Problem as p:
        error = str(p)
    ungated.flush()
    if memory is not None:
        memory.flush()
    return deals, skipped, len(candidates), error


PAUSED = False


def sweep(words, target, token, seller, nodes, memory, key, want=3, cap=10**9, progress=None, min_rank=None, deadline=None):
    """Works through one category, page after page (never re-checking what she has seen), until `want` worth-it
    products are found or `cap` products were checked or the category has nothing new left.
    Returns (deals, skipped counts, products checked, error text or None)."""
    global PAUSED
    PAUSED = False
    deals, skipped, checked, error = [], {}, 0, None
    n = 1
    while ungated_count(deals) < want and checked < cap and not (deadline and time.time() > deadline):
        def tell(n, of, item, found, base=checked, got=len(deals)):
            if progress:
                progress(base + n, base + of, item, got + found)
        got, sk, n, error = scan(words, target, token, seller, BATCH, tell, nodes=nodes, memory=memory, key=key, min_rank=min_rank)
        deals += got
        checked += n
        for k, v in sk.items():
            skipped[k] = skipped.get(k, 0) + v
        if error or n == 0:
            break
    PAUSED = bool(deadline and time.time() > deadline and ungated_count(deals) < want and not error and n > 0)   # stopped only by the clock: can go on later
    return deals, skipped, checked, error


STORE = 120      # finds kept in deals.json (ungated first; the dashboard hands them out and keeps the rest waiting)
KEEP_DAYS = 7   # finds stay on the dashboard this long, newest first


def _merge(new, old):
    """New finds first, then earlier finds that are still fresh. Newest day first, best room first inside a day."""
    cutoff, seen, out = time.time() - KEEP_DAYS * 86400, set(), []
    for d in list(new) + [o for o in old if isinstance(o, dict) and o.get("found", 0) > cutoff]:
        if d.get("asin") in seen or not d.get("price"):
            continue
        seen.add(d.get("asin"))
        out.append(d)
    out.sort(key=lambda d: (-int(d.get("found", 0) // 86400), -(d["max_buy"] / d["price"])))
    # Ungated finds are what the owner can act on today: they go first, so the many gated finds cannot push them out of the stored list.
    return [d for d in out if d.get("gated") is False] + [d for d in out if d.get("gated") is not False]


def save(deals, searches, target, learned=None, cats=None):
    """Keeps the finds for the dashboard: today's new ones first, earlier ones (up to a week) after them."""
    seen, best = set(), []
    for d in sorted(deals, key=lambda d: d["max_buy"] / d["price"], reverse=True):
        if d["asin"] not in seen:
            seen.add(d["asin"])
            best.append(d)
    path = os.path.join(HERE, "data", "deals.json")
    try:
        with open(path) as f:
            before = json.load(f)
    except (OSError, ValueError):
        before = {}
    os.makedirs(os.path.join(HERE, "data"), exist_ok=True)
    with open(path, "w") as out:
        json.dump({"updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "target": target,
                   "search": ", ".join(w for w, _ in searches), "checked": sum(n for _, n in searches),
                   "deals": _merge(best, before.get("deals") or [])[:STORE],
                   "learned": learned or {}, "cats": cats or [], "new": {"deals": len(best)}}, out)
    return best


def read_setup(args_target):
    try:
        check_buy.max_buy(10, 0, args_target)
    except ValueError:
        sys.exit("The profit target must look like 5 (dollars) or 30% (ROI).")
    token = os.environ.get("SPAPI_ACCESS_TOKEN")
    if not token:
        sys.exit("FAILED: this sandbox has no Amazon access.")
    with open(os.path.join(HERE, "data", "seller_id.txt")) as f:
        return token, f.read().strip()


def show(words, target, deals, skipped, checked, error):
    goal = f"{target} ROI" if target.endswith("%") else f"${float(target):.2f} profit"
    print(f'Search: "{words}"   Goal: {goal}   Checked: {checked} products')
    if error:
        print("Stopped early:", error)
    if not deals:
        print("No deals: nothing with room for your profit. Skipped:", skipped)
        return
    for d in deals[:KEEP]:
        rank = f"rank #{d['rank']:,}" if d["rank"] else "no rank"
        print(f"- {d['asin']} {d['title']} ({rank}; {d['sellers_fba']} FBA / {d['sellers_fbm']} FBM sellers)")
        print(f"    Buy Box ${d['price']:.2f} | fees ${d['fees']:.2f} | BUY ONLY AT ${d['max_buy']:.2f} OR LESS")
    print("Not checked by Dyna: hazmat and brand/IP risk. Fees are an FBA estimate. Buy Box can change.")
    print("This is a read-only suggestion; you decide.")


def main():
    args = sys.argv[1:]
    if not 1 <= len(args) <= 2 or not re.fullmatch(r"[A-Za-z0-9 ,'&-]{2,60}", args[0]):
        sys.exit('Use: python3 find_deals.py "keywords" [profit like 5 or 30%]')
    words, target = args[0], (args[1] if len(args) == 2 else "5")
    token, seller = read_setup(target)
    deals, skipped, checked, error = scan(words, target, token, seller)
    if error and not deals:
        sys.exit("FAILED: " + error)
    best = save(deals, [(words, checked)], target)
    show(words, target, best, skipped, checked, error)


if __name__ == "__main__":
    main()
