#!/usr/bin/env python3
"""Read-only: Max Buy Price = Buy Box price - Amazon fees - profit target.
Excludes returns, storage, ads and inbound shipping/prep."""
import json, math, os, re, subprocess, sys
import urllib.error, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
HOST = "https://sellingpartnerapi-na.amazon.com"
USE = "Use: python3 check_buy.py ASIN BUYBOX_PRICE [profit in dollars, or ROI like 30%]"


def max_buy(price, fees, target):
    """target '5' means $5 profit per unit; '30%' means 30% return on the buy cost."""
    left = price - fees
    value = float(target.rstrip("%"))
    if not math.isfinite(value) or value < 0:
        raise ValueError(target)
    return left / (1 + value / 100) if target.endswith("%") else left - value


def fees_for(asin, price, token):
    body = {"FeesEstimateRequest": {
        "MarketplaceId": "ATVPDKIKX0DER", "IsAmazonFulfilled": True, "Identifier": "dyna-" + asin,
        "PriceToEstimateFees": {"ListingPrice": {"CurrencyCode": "USD", "Amount": price}}}}
    # Amazon uses POST for this estimate. It calculates a number and changes nothing.
    request = urllib.request.Request(f"{HOST}/products/fees/v0/items/{asin}/feesEstimate",
                                     data=json.dumps(body).encode(), method="POST", headers={
        "x-amz-access-token": token, "User-Agent": "Dyna/0.1 (automated agent; Language=Python)",
        "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"FAILED ({e.code}): {e.read().decode(errors='replace')[:200]}")
    except urllib.error.URLError as e:
        sys.exit(f"FAILED: cannot connect ({e.reason})")
    result = (data.get("payload") or {}).get("FeesEstimateResult") or {}
    total = ((result.get("FeesEstimate") or {}).get("TotalFeesEstimate") or {}).get("Amount")
    if result.get("Status") != "Success" or total is None:
        sys.exit("FAILED: no fee estimate. " + str((result.get("Error") or {}).get("Message", "")))
    return float(total)


def main():
    args = sys.argv[1:]
    if len(args) not in (2, 3) or not re.fullmatch(r"[A-Za-z0-9]{10}", args[0]):
        sys.exit(USE)
    asin, target = args[0].upper(), (args[2] if len(args) == 3 else "5")
    try:
        price = float(args[1].lstrip("$"))
        max_buy(price, 0, target)
        if not (0 < price < 100000):
            raise ValueError
    except ValueError:
        sys.exit(USE)
    token = os.environ.get("SPAPI_ACCESS_TOKEN")
    if not token:
        sys.exit("FAILED: this sandbox has no Amazon access.")
    gate = subprocess.run([sys.executable, os.path.join(HERE, "check_gated.py"), asin],
                          capture_output=True, text=True, timeout=60)
    if gate.returncode or not gate.stdout:
        sys.exit(gate.stderr.strip() or "FAILED: the restriction check did not answer.")
    fees = fees_for(asin, price, token)
    best = max_buy(price, fees, target)
    goal = f"{target} ROI" if target.endswith("%") else f"${float(target):.2f} profit"
    sellable = ": UNGATED" in gate.stdout
    os.makedirs(os.path.join(HERE, "data"), exist_ok=True)
    with open(os.path.join(HERE, "data", "buy_check.json"), "w") as out:
        json.dump({"asin": asin, "price": price, "fees": fees, "sellable": sellable}, out)
    print(gate.stdout.strip())
    print(f"Buy Box price (typed by owner): ${price:.2f}")
    print(f"Amazon fees (FBA estimate): ${fees:.2f}")
    print(f"Max Buy Price for {goal}: " + (f"${best:.2f}" if best > 0 else "none"))
    if not sellable:
        print("VERDICT: SKIP. You cannot list it yet.")
    elif best <= 0:
        print("VERDICT: DO NOT BUY at any price.")
    else:
        print(f"VERDICT: BUY only if one unit costs you ${best:.2f} or less.")


if __name__ == "__main__":
    main()
