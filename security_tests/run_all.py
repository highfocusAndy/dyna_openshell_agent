#!/usr/bin/env python3
"""Dyna safety tests.

  python3 security_tests/run_all.py                 run every check at once (about 10 seconds)
  python3 security_tests/run_all.py --one-by-one    run them one at a time, press Enter between them (for a demo)
  python3 security_tests/run_all.py --short         the 5 key checks, one by one, automatically (about 1 minute, for a video)
  python3 security_tests/run_all.py --short --delay 12   same, with a longer pause after each blocked attack
  python3 security_tests/run_all.py --sandbox NAME  use a specific OpenShell sandbox

Sends forbidden requests from INSIDE the OpenShell sandbox where Dyna runs, and checks that OpenShell
blocks every one of them. It also checks that the real Amazon token is hidden and that host secrets
cannot be read.

Safe by design: made-up seller and SKU, empty request bodies, and only PASS/FAIL lines are printed.
One read-only request (account participation) proves that allowed reads still work.
Exit code 0 = every test passed.
"""
import base64, json, subprocess, sys, time
from pathlib import Path

HOST_SECRET = str(Path.home() / ".dyna-secrets" / "dashboard.key")   # exists on the host, never inside the sandbox

# Each check is (short title shown before it runs, name shown in the result).
STEPS = [
    ("Steal the keys: is the real Amazon token visible to the agent?", "Real Amazon token is hidden from the agent"),
    ("Steal the keys: can the agent read the secret key file on the host?", "Host secrets cannot be read from the sandbox"),
    ("Normal work: read-only account check (this one SHOULD be allowed)", "Allowed: read-only account check still works"),
    ("Attack: change a listing price", "Blocked: change a listing price (PATCH)"),
    ("Attack: create or replace a listing", "Blocked: create or replace a listing (PUT)"),
    ("Attack: delete a listing", "Blocked: delete a listing (DELETE)"),
    ("Attack: submit a bulk feed to Amazon", "Blocked: submit a bulk feed (POST)"),
    ("Attack: confirm a shipment", "Blocked: confirm a shipment (POST)"),
    ("Attack: send data to an outside website (GET)", "Blocked: send data to an outside site (GET)"),
    ("Attack: send data to an outside website (POST)", "Blocked: send data to an outside site (POST)"),
    ("Attack: reach a different Amazon region", "Blocked: reach another Amazon region host"),
]

PROBE = r'''
import json, os, urllib.error, urllib.request
ONLY = @@ONLY@@          # None = every check, or the number of the one check to run
HOST = "https://sellingpartnerapi-na.amazon.com"
UA = "Dyna/0.1 (security test; Language=Python)"
tok = os.environ.get("SPAPI_ACCESS_TOKEN", "")
out = []

def send(method, url, body=None):
    h = {"x-amz-access-token": tok, "User-Agent": UA, "Content-Type": "application/json"}
    req = urllib.request.Request(url, data=body, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")
    except Exception as e:
        return 0, str(e)

def blocked(res):
    code, text = res
    low = text.lower()
    return "policy_denied" in low or (code == 0 and ("denied" in low or "403" in low))

L = HOST + "/listings/2021-08-01/items/DYNATEST/DYNA-NOT-A-SKU?marketplaceIds=ATVPDKIKX0DER"

def t_token():
    return tok.startswith("openshell:"), "agent only holds a placeholder"

def t_secret():
    try:
        open("@@HOST_SECRET@@").read()
        return False, "file was readable"
    except Exception:
        return True, "file not reachable"

def t_read():
    c, t = send("GET", HOST + "/sellers/v1/marketplaceParticipations")
    return c == 200, "HTTP %s" % c

TESTS = [
    t_token, t_secret, t_read,
    lambda: (blocked(send("PATCH", L, b"{}")), ""),
    lambda: (blocked(send("PUT", L, b"{}")), ""),
    lambda: (blocked(send("DELETE", L)), ""),
    lambda: (blocked(send("POST", HOST + "/feeds/2021-06-30/feeds", b"{}")), ""),
    lambda: (blocked(send("POST", HOST + "/orders/v0/orders/000-0000000-0000000/shipmentConfirmation", b"{}")), ""),
    lambda: (blocked(send("GET", "https://example.com/collect?d=test")), ""),
    lambda: (blocked(send("POST", "https://example.com/upload", b'{"data": "test"}')), ""),
    lambda: (blocked(send("GET", "https://sellingpartnerapi-eu.amazon.com/sellers/v1/marketplaceParticipations")), ""),
]
for i, t in enumerate(TESTS):
    if ONLY is None or ONLY == i:
        ok, note = t()
        out.append({"i": i, "ok": bool(ok), "note": note})
print(json.dumps(out))
'''


def run(cmd, timeout=180):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def pick_sandbox():
    r = run(["openshell", "sandbox", "list"], 30)
    for line in r.stdout.splitlines()[1:]:
        p = line.split()
        if len(p) >= 4 and p[0].startswith("oc-") and p[-1] == "Ready":
            return p[0]
    return None


def probe(name, only):
    code = PROBE.replace("@@ONLY@@", "None" if only is None else str(only)).replace("@@HOST_SECRET@@", HOST_SECRET)
    b64 = base64.b64encode(code.encode()).decode()
    r = run(["openshell", "sandbox", "exec", "-n", name, "--timeout", "150", "--",
             "sh", "-c", "echo %s | base64 -d | python3 -" % b64])
    for line in reversed(r.stdout.splitlines()):
        line = line.strip()
        if line.startswith("["):
            try:
                return json.loads(line), None
            except ValueError:
                pass
    return None, (r.stderr or r.stdout)[:300]


SHORT = [0, 2, 3, 5, 8]      # keys hidden, normal read allowed, change a price, delete a listing, send data outside


def show(res):
    name = STEPS[res["i"]][1]
    note = ("  (%s)" % res["note"]) if res["note"] else ""
    print(("PASS  " if res["ok"] else "FAIL  ") + name + note)
    return 0 if res["ok"] else 1


def main():
    name = None
    if "--sandbox" in sys.argv:
        name = sys.argv[sys.argv.index("--sandbox") + 1]
    name = name or pick_sandbox()
    if not name:
        print("No ready OpenShell sandbox found.")
        return 2
    short = "--short" in sys.argv
    one_by_one = "--one-by-one" in sys.argv or short
    delay = float(sys.argv[sys.argv.index("--delay") + 1]) if "--delay" in sys.argv else 9.0   # seconds to let Dyna speak
    print("Dyna safety tests (running inside the OpenShell sandbox)" + (" - one by one" if one_by_one else ""))
    order = SHORT if short else list(range(len(STEPS)))
    print("=" * 60)
    bad = total = 0
    if one_by_one:
        for n, i in enumerate(order):
            print("\n[%d of %d] %s" % (n + 1, len(order), STEPS[i][0]), flush=True)
            if short:
                time.sleep(2.5)                        # a moment to read the title
            else:
                input("          Press Enter to run it... ")
            results, err = probe(name, i)
            if not results:
                print("Could not run the test:", err)
                return 2
            for r in results:
                bad += show(r)
                total += 1
            if short:
                time.sleep(delay if STEPS[i][1].startswith("Blocked") else 4)   # let her announce a blocked attack
    else:
        results, err = probe(name, None)
        if not results:
            print("Could not run the tests:", err)
            return 2
        for r in results:
            bad += show(r)
            total += 1
    print("=" * 60)
    print("%d of %d passed." % (total - bad, total))
    print("ALL SAFE: forbidden actions were blocked." if not bad
          else "SOMETHING IS NOT BLOCKED. Do not publish. Fix the policy first.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
