#!/usr/bin/env python3
"""Read-only: one ASIN, UPC or EAN in, one verdict out: what is it, the Buy Box,
Amazon's fees and the number of sellers. It only reads from Amazon.

Use: python3 check_item.py ASIN-or-UPC
Last line printed: DYNA_RESULT {json} (the dashboard reads it)."""
import json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import find_deals as fd


def lookup(code, token):
    """Returns the catalog entry for an ASIN, UPC or EAN, or None."""
    if re.fullmatch(r"\d{12}", code):
        kind = "UPC"
    elif re.fullmatch(r"\d{13}|\d{8}", code):
        kind = "EAN"
    elif re.fullmatch(r"[A-Z0-9]{10}", code):
        kind = "ASIN"
    else:
        raise fd.Problem("That is not an ASIN, UPC or EAN.")
    data = fd.get("/catalog/2022-04-01/items", {
        "identifiers": code, "identifiersType": kind, "marketplaceIds": fd.MARKET,
        "includedData": "summaries,salesRanks,relationships", "locale": "en_US"}, token)
    found = [i for i in data.get("items") or [] if re.fullmatch(r"[A-Z0-9]{10}", str(i.get("asin") or ""))]
    return (found[0], kind) if found else (None, kind)


def main():
    code = (sys.argv[1] if len(sys.argv) == 2 else "").strip().upper()
    token = os.environ.get("SPAPI_ACCESS_TOKEN")
    if not token:
        sys.exit("FAILED: this sandbox has no Amazon access.")
    out = {"input": code}
    try:
        with open(os.path.join(HERE, "data", "seller_id.txt")) as f:
            seller = f.read().strip()
        item, kind = lookup(code, token)
        out["kind"] = kind
        if item is None:
            out["error"] = "Amazon has no product with that code in the US store."
        else:
            asin = item["asin"]
            summary = (item.get("summaries") or [{}])[0]
            rank = None
            try:
                ranks = (item.get("salesRanks") or [{}])[0].get("classificationRanks") or []
                rank = int(ranks[0]["rank"]) if ranks else int(item["salesRanks"][0]["displayGroupRanks"][0]["rank"])
            except (KeyError, IndexError, TypeError, ValueError):
                pass
            out.update(asin=asin, title=str(summary.get("itemName") or asin)[:120], brand=str(summary.get("brand") or "")[:40],
                       category=str(summary.get("websiteDisplayGroupName") or "")[:40], rank=rank)
            time.sleep(1.2)
            price, fba, fbm = fd.offers(asin, token)
            out.update(price=price, sellers_fba=fba, sellers_fbm=fbm)
            if price:
                time.sleep(1.2)
                split = fd.fee_split(asin, price, token)
                if split:
                    out.update(fees=split["total"], fee_referral=split["referral"], fee_fba=split["fba"])
    except fd.Problem as p:
        out["error"] = str(p)
    print("DYNA_RESULT " + json.dumps(out))


if __name__ == "__main__":
    main()
