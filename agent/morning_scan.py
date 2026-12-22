#!/usr/bin/env python3
"""Dyna's own morning deal scan. Nobody has to ask her.

Topics = the categories the owner picked + the owner's keyword list (data/watchlist.txt, one per line); with nothing picked, Best Sellers.
For each topic she runs the read-only deal finder, keeps products that leave room for the profit target
and have more than one seller, and saves the best to data/deals.json
for the dashboard. Read-only: it never lists, prices, orders or changes anything.

Use: python3 morning_scan.py [profit target, like 5 or 30%]"""
import json, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import find_deals
try:
    import category_map          # the private store map; only used if the owner's category file is there
except ImportError:
    category_map = None
import seen_memory

MAX_TOPICS = 5       # owner keywords + store topics
MAX_CATEGORIES = 3   # open subcategories shown as "now working on"; she goes on to the next one until she has enough
WANT = 10            # ungated worth-it products kept in stock per scan (3 are shown, the rest are stored for the next searches; gated ones are saved too but do not count)
MINUTES = 60         # time one scan may take (she digs a whole category until she has 3, it is empty, or this runs out)
BEST_MINUTES = 120   # the Best Sellers pick may go longer: it moves through every category
BEST_NAME = "best sellers"
BEST_WORDS = {"best sellers", "best seller", "bestsellers", "bestseller", "best-sellers", "best-seller", "top sellers", "top seller"}
PER_TOPIC = 14
SLICE_SECONDS = 3000  # one run works up to 50 min in one piece; progress is saved every 20 s, so if the sandbox ever kills it the dashboard restarts it from there.
TICK_SECONDS = 20     # while working she saves where she is this often
                     # (A run that goes on for 8 minutes was being cut off, so no single run is allowed to get near that.)
MAX_SLICES = 40
STATE = os.path.join(HERE, "data", "scan_state.json")
OK_WORDS = re.compile(r"[A-Za-z0-9 ,'&-]{2,60}")


def store_topics():
    """Up to 2 topics from what the store is running low on (names only, no numbers)."""
    try:
        with open(os.path.join(HERE, "report.json")) as f:
            report = json.load(f)
        names = [p.get("product") for p in (report.get("inventory") or {}).get("low_stock") or []]
    except (OSError, ValueError):
        return []
    return [n for n in names if isinstance(n, str) and OK_WORDS.fullmatch(n)][:2]


def watchlist():
    try:
        with open(os.path.join(HERE, "data", "watchlist.txt")) as f:
            lines = [l.strip() for l in f if l.strip()]
    except OSError:
        return []
    return [l for l in lines if OK_WORDS.fullmatch(l)][:8]


LAST_NOW = {}


def status(state, topics, done=0, now=None):
    """now = what she is doing this second: {topic, n, of, item, found, checked}. The dashboard shows it."""
    if now and state == "running":
        LAST_NOW.update(now)
    os.makedirs(os.path.join(HERE, "data"), exist_ok=True)
    with open(os.path.join(HERE, "data", "scan_status.json"), "w") as out:
        # ts = a heartbeat the dashboard uses to tell "still working" from "stopped"
        json.dump({"state": state, "topics": topics, "done": done, "now": now or {}, "ts": time.time(),
                   "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, out)


REQUEST = os.path.join(HERE, "data", "scan_request.json")
SAFE_TEXT = re.compile(r"[A-Za-z0-9 ,'&>/.-]{2,80}")


def read_request():
    """A manual search written by the dashboard (outside the sandbox). Read once, then removed."""
    try:
        with open(REQUEST) as f:
            info = json.load(f)
            text = "@picks" if info.get("picks") is True else str(info.get("text") or "").strip()
    except (OSError, ValueError, AttributeError):
        return None
    try:
        os.remove(REQUEST)
    except OSError:
        pass
    return text if text == "@picks" or SAFE_TEXT.fullmatch(text) else None


def why_text(skipped):
    """What happened to the products she checked, in plain words (counts only)."""
    return ", ".join(f"{v} {k}" for k, v in skipped.items() if v)[:150]


def picked_categories():
    try:
        with open(os.path.join(HERE, "data", "pick_categories.txt"), encoding="utf-8") as f:
            return [l.strip() for l in f.read(6000).splitlines() if SAFE_TEXT.fullmatch(l.strip())][:8]
    except OSError:
        return []


def resolve(text, token, use_map):
    """What the owner typed -> categories to dig through. A category name (or "Category > Sub") from her private list is used as it is;
    a product name is looked up on Amazon and the category the product belongs to is searched."""
    t = text.lower().strip()
    t = BEST_NAME if t in BEST_WORDS else t      # any spelling of Best Sellers means Best Sellers
    if t == BEST_NAME and find_deals.catalog_db is not None and find_deals.catalog_db.available():
        return [("Best Sellers", "Best Sellers", None)]    # one search over the whole catalog by sales rank (BSR), best first
    if use_map and t == BEST_NAME:        # no catalog file: the old way, top sellers of every category one by one
        rows = category_map.load_categories()
        out = []
        for c, sub in rows:
            label = f"Best Sellers > {c} > {sub['name']}"
            out.append((label, sub["name"], sub["nodes"]))
        return out
    if use_map:
        rows = category_map.load_categories()          # [(category, {"name", "nodes"})]
        exact = [(c, s) for c, s in rows if t in (f"{c} > {s['name']}".lower(), s["name"].lower())]
        whole = [(c, s) for c, s in rows if c.lower() == t]
        if exact or whole:
            picked = exact or whole
            return [(f"{c} > {s['name']}", s["name"], s["nodes"]) for c, s in picked]
    try:
        items, _ = find_deals.search_page(text, token)
    except find_deals.Problem:
        return []
    for it in items[:5]:
        node, name = it.get("browse") or ("", "")
        if node and name:
            return [(f"{name} (from {text[:30]})", name, [node])]
    return []


class Preempt(Exception):
    """A new manual search was typed while this one runs: stop at once and let the new one start."""


STOP_FILE = os.path.join(HERE, "data", "scan_stop.json")
T0 = time.time()


def check_preempt():
    if os.path.exists(REQUEST):
        raise Preempt()
    try:                                   # the Stop button on the dashboard: stop for good (only a stop asked for after this run began counts)
        with open(STOP_FILE) as f:
            asked = float(json.load(f).get("ts") or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        asked = 0
    if asked > T0:
        try:
            os.remove(STATE)
        except OSError:
            pass
        status("done", ["Stopped by you"], 0)
        print("Stopped by you.")
        sys.exit(0)


def load_state():
    try:
        with open(STATE) as f:
            st = json.load(f)
        if isinstance(st, dict) and time.time() - float(st.get("saved") or 0) < 3 * 3600 and int(st.get("slices") or 0) < MAX_SLICES:
            return st
    except (OSError, ValueError, TypeError):
        pass
    return None


def save_state(st):
    st["saved"] = time.time()
    os.makedirs(os.path.join(HERE, "data"), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f)
    os.replace(tmp, STATE)


def drop_state():
    try:
        os.remove(STATE)
    except OSError:
        pass


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    target = args[0] if args else "5"
    token, seller = find_deals.read_setup(target)
    if "--here" not in sys.argv:
        try:                           # a scan is already alive (the 7 AM job and the dashboard both ask): do not start a second one
            with open(os.path.join(HERE, "data", "scan_status.json")) as f:
                old = json.load(f)
            if old.get("state") == "running" and 0 <= time.time() - float(old.get("ts") or 0) < 70:
                print("A scan is already running. Not starting another.")
                return
        except (OSError, ValueError, TypeError):
            pass
        # A first scan takes longer than an agent is willing to wait for one command, so she hands the work to
        # a background process inside the sandbox and returns at once. The dashboard follows the status file.
        status("running", ["Starting"], 0, {"topic": "Starting", "item": ""})
        log = open(os.path.join(HERE, "data", "scan.log"), "w")
        subprocess.Popen([sys.executable, "-u", os.path.abspath(__file__), target, "--here"], stdin=subprocess.DEVNULL,
                         stdout=log, stderr=log, start_new_session=True, close_fds=True)
        print("Morning scan started in the background. Progress is in data/scan_status.json; the dashboard shows it.")
        return
    slice_end = time.time() + SLICE_SECONDS
    status("running", ["Starting"], 0, {"topic": "Starting", "item": "Reading your settings and category list…"})
    use_map = category_map is not None and category_map.available()
    request = read_request()           # a manual search typed on the dashboard (category or product name), or None
    st = None if request else load_state()     # a new manual search always starts fresh; otherwise go on where the last slice stopped
    picks = picked_categories()
    if not picks and not watchlist() and (not request or request == "@picks"):
        picks = ["Best Sellers"]       # nothing picked: the search is Best Sellers (top sellers of every category)
    # Morning (automatic) and manual are the SAME search: the same code, the same 3-product hunt, the same memory.
    # Morning = the owner's picks (every day, 3 NEW ones, never a product she saw in the last 7 days); manual = anything typed, or the picks.
    # Only when nothing is picked does the morning scan fall back to Best Sellers.
    if st:
        manual = bool(st.get("manual"))
        cat_topics = [tuple(t) for t in st["cat_topics"]]
        kw_topics = [tuple(t) for t in st["kw_topics"]]
        all_deals, searches, notes, cats = st["deals"], [tuple(x) for x in st["searches"]], st["notes"], st["cats"]
        total_checked, deadline, part = st["total_checked"], st["deadline"], st.get("part")
        st["slices"] = int(st.get("slices") or 0) + 1
    else:
        manual = bool(request)
        cat_topics, kw_topics, seen = [], [], set()      # each topic: (label, search words, browse nodes)
        if request or picks:
            status("running", ["Starting"], 0, {"topic": "Finding the category", "item": "Looking up the category on Amazon…"})
            if request and request != "@picks":
                cat_topics = resolve(request, token, use_map)
            else:                                  # the picks, never all of Amazon
                for label in picks:
                    cat_topics += [t for t in resolve(label, token, use_map) if t[0] not in [c[0] for c in cat_topics]]
            if request and not cat_topics:
                status("done", ["Nothing found for that search"], 0)
                sys.exit("Could not find a category for: " + request)
        if not request:                            # the owner's own keywords belong to the morning run only
            for t in watchlist():
                if t.lower() not in seen:
                    seen.add(t.lower())
                    kw_topics.append((t, t, None))
            kw_topics = kw_topics[:MAX_TOPICS]
        all_deals, searches, notes, cats, total_checked, part = [], [], [], [], 0, None
        best = any(c[0].startswith("Best Sellers") for c in cat_topics)
        deadline = time.time() + 60 * (BEST_MINUTES if best else MINUTES)
        st = {"slices": 1}
    st.update(manual=manual)

    LIVE = {"label": "", "base": [], "deals": []}

    def snapshot(part_now=None):
        """Where she is, written to disk. If this scan is ever killed, the next one goes on from here."""
        st.update(cat_topics=cat_topics, kw_topics=kw_topics, deals=all_deals, searches=searches, notes=notes, cats=cats,
                  total_checked=total_checked, deadline=deadline, part=part_now)
        save_state(st)
        try:
            memory.flush()      # what she already looked at is saved too, so a restart never checks the same product again
        except Exception:
            pass

    TICK = [0.0]
    def tick(p=None):
        """Every 20 seconds while she works (and at once at the start): save where she is."""
        if time.time() - TICK[0] < TICK_SECONDS:
            return
        TICK[0] = time.time()
        try:
            snapshot(dict(p, deals=p["deals"] + LIVE["deals"]) if p else None)
        except Exception:
            pass

    def checkpoint(part_now=None):
        snapshot(part_now)
        # What she found so far goes to the dashboard right away, so a long search shows its finds while it goes on.
        try:
            so_far = all_deals + list((part_now or {}).get("deals") or [])
            if manual:
                for d in so_far:
                    d["manual"] = True
            find_deals.save(so_far, searches, target, None, cats)
        except Exception:
            pass

    def pause(labels, why):
        status("paused", labels, len(searches), dict(LAST_NOW, topic=LAST_NOW.get("topic") or why, item="Short break, continuing by itself…"))
        print("Paused (a long search is done in short parts). It continues by itself.")
        sys.exit(0)

    if not cat_topics and not kw_topics:
        drop_state()
        status("done", ["Nothing to search"], 0)
        sys.exit("Nothing to search yet: pick a category or add a keyword on the dashboard.")
    labels = [t[0] for t in cat_topics[:MAX_CATEGORIES]] + [t[0] for t in kw_topics]
    memory = seen_memory.Memory()      # what she has already looked at, and where each search stopped
    if st.get("slices") == 1:          # a NEW scan starts again from the top (prices change); only what the owner already has is skipped (data/skip_asins.json)
        memory.cursors = {}
        memory.seen = {}
    status("running", labels)
    stop = False
    snapshot(part)          # the plan is on disk from the very first second
    def on_find(kind, item):
        """Every worth-it find is saved at once, so Home shows it while the search goes on."""
        item["search"] = LIVE["label"]
        if kind == "deal":
            LIVE["deals"].append(item)
        if manual:
            item["manual"] = True
        find_deals.save(all_deals + LIVE["base"] + LIVE["deals"], searches, target, None, cats)
        pp = LIVE.get("p")
        snapshot(dict(pp, deals=pp["deals"] + LIVE["deals"]) if pp else None)      # the find is also in the 'go on from here' file
    find_deals.ON_FIND = on_find
    # 1) Categories: dig through each one until 3 worth-it products are found; if a category has none, go to the next one.
    for label, words, nodes in cat_topics:
        if find_deals.ungated_count(all_deals) >= WANT or time.time() > deadline or stop:
            break
        if label[:70] in [c["label"] for c in cats]:
            continue                       # finished in an earlier slice
        if time.time() > slice_end:
            checkpoint(part)
            pause(labels, label)
        p = part if part and part.get("label") == label else {"label": label, "checked": 0, "skipped": {}, "deals": []}
        part = None
        LIVE.update(label=label, base=p["deals"], deals=[], p=p)
        done_so_far = len(searches)
        try:
            ctotal = find_deals.catalog_db.count(label, words)
        except Exception:
            ctotal = 0
        def tell(n, of, item, found, label=label, base=total_checked, got=len(all_deals) + len(p["deals"]), i=done_so_far + 1, pc=p["checked"], p=p, ctotal=ctotal):
            check_preempt()
            tick(p)
            status("running", labels, i - 1, {"topic": label, "n": base + pc + n, "of": of, "item": item, "found": got + found, "checked": base + pc + n,
                                              "cat_checked": pc + n, "cat_total": ctotal, "cat_i": i, "cat_of": len(cat_topics), "want": WANT,
                                              "line": find_deals.progress_line(label, pc + n, ctotal or of)})
        try:
            deals, skipped, checked, error = find_deals.sweep(words, target, token, seller, nodes, memory, label,
                                                              WANT - find_deals.ungated_count(all_deals) - find_deals.ungated_count(p["deals"]), 10**9, tell, None, min(deadline, slice_end))
        except Preempt:
            memory.flush()
            pause(labels, "A new search was asked for")
        p["deals"] += deals
        p["checked"] += checked
        for k, v in skipped.items():
            p["skipped"][k] = p["skipped"].get(k, 0) + v
        if find_deals.PAUSED:              # only the slice clock stopped it: save where it was and go on in the next slice
            checkpoint(p)
            pause(labels, label)
        for d in p["deals"]:
            d["search"] = label
        total_checked += p["checked"]
        all_deals += p["deals"]
        searches.append((label, p["checked"]))
        why = why_text(p["skipped"])
        cats.append({"label": label[:70], "checked": p["checked"], "found": len(p["deals"]), "why": why})
        notes.append(f'"{label}": {p["checked"]} checked, {len(p["deals"])} worth it' + (f" (skipped: {why})" if why else "") + (f" (stopped: {error})" if error else ""))
        status("running", labels, len(searches))
        checkpoint()
        if error and "403" in error:
            stop = True
    # 2) The owner's own keywords and store topics, one normal search each.
    for label, words, nodes in kw_topics:
        if stop or time.time() > deadline:
            break
        if label[:70] in [c["label"] for c in cats]:
            continue
        if time.time() > slice_end:
            checkpoint()
            pause(labels, label)
        def tell(n, of, item, found, label=label, base=total_checked, got=len(all_deals), i=len(searches) + 1):
            check_preempt()
            status("running", labels, i - 1, {"topic": label, "n": n, "of": of, "item": item, "found": got + found, "checked": base + n,
                                              "line": find_deals.progress_line(label, n, of)})
        LIVE.update(label=label, base=[], deals=[], p=None)
        try:
            deals, skipped, checked, error = find_deals.scan(words, target, token, seller, PER_TOPIC, tell, nodes=nodes, memory=memory, key=label)
        except Preempt:
            memory.flush()
            pause(labels, "A new search was asked for")
        total_checked += checked
        all_deals += deals
        searches.append((label, checked))
        why = why_text(skipped)
        cats.append({"label": label[:70], "checked": checked, "found": len(deals), "why": why})
        notes.append(f'"{label}": {checked} checked, {len(deals)} deals' + (f" (skipped: {why})" if why else "") + (f" (stopped: {error})" if error else ""))
        status("running", labels, len(searches))
        checkpoint()
        if error and "403" in error:
            break
    if manual:                         # the dashboard hands a manual search's finds out first
        for d in all_deals:
            d["manual"] = True
    best = find_deals.save(all_deals, searches, target, None, cats)
    drop_state()
    status("done", labels, len(searches))
    print("Manual search finished." if manual else "Morning scan finished.")
    for n in notes:
        print(" -", n)
    for d in best[:5]:
        print(f"* {d['title'][:60]} ({d['asin']}): Buy Box ${d['price']:.2f}, BUY ONLY AT ${d['max_buy']:.2f} OR LESS")
    if not best:
        print("No NEW product left room for the profit target (products seen in the last %d days are skipped)." % seen_memory.SEEN_DAYS)
    print("Read-only suggestions. The owner decides and buys.")


if __name__ == "__main__":
    main()
