#!/usr/bin/env python3
"""Read-only: asks Amazon whether this store may sell an ASIN as new."""
import json, os, re, sys
import urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
URL = "https://sellingpartnerapi-na.amazon.com/listings/2021-08-01/restrictions"


def main():
    asin = sys.argv[1].strip().upper() if len(sys.argv) == 2 else ""
    if not re.fullmatch(r"[A-Z0-9]{10}", asin):
        sys.exit("Use: python3 check_gated.py ASIN")
    token = os.environ.get("SPAPI_ACCESS_TOKEN")
    if not token:
        sys.exit("FAILED: this sandbox has no Amazon access.")
    with open(os.path.join(HERE, "data", "seller_id.txt")) as f:
        seller = f.read().strip()
    query = urllib.parse.urlencode({"asin": asin, "sellerId": seller, "marketplaceIds": "ATVPDKIKX0DER",
                                    "conditionType": "new_new", "reasonLocale": "en_US"})
    request = urllib.request.Request(URL + "?" + query, headers={
        "x-amz-access-token": token, "User-Agent": "Dyna/0.1 (automated agent; Language=Python)"})
    try:
        with urllib.request.urlopen(request, timeout=30) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"FAILED ({e.code}): {e.read().decode(errors='replace')[:200]}")
    except urllib.error.URLError as e:
        sys.exit(f"FAILED: cannot connect ({e.reason})")
    found = data.get("restrictions")
    if found is None:
        sys.exit("FAILED: unexpected answer from Amazon.")
    reasons = [x for item in found for x in item.get("reasons") or []]
    if not found:
        print(f"{asin}: UNGATED. No restriction for selling it new.")
    elif any(x.get("reasonCode") == "ASIN_NOT_FOUND" for x in reasons):
        print(f"{asin}: NOT FOUND in the US store.")
    else:
        print(f"{asin}: GATED. You cannot list it as new yet.")
        for x in reasons:
            print(" -", x.get("reasonCode", ""), x.get("message", ""))


if __name__ == "__main__":
    main()
