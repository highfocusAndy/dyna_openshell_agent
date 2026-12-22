"""Dyna's own product list: the owner's catalog export (catalog.csv, hundreds of thousands of products) turned into a small
local database. Read-only for the agent: it only lists product numbers to check. Prices in the file are old and never used;
Dyna still reads the live Buy Box, fees and restrictions from Amazon for every product.
The database lives in data/private/ (never published)."""
import os, re, sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "data", "private", "catalog.db")
ASIN = re.compile(r"[A-Z0-9]{10}")


def available():
    try:
        return os.path.getsize(DB) > 100_000
    except OSError:
        return False


def _open():
    con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def _parts(label):
    """'Best Sellers > Beauty & Personal Care > Body Lotion' -> ('Beauty & Personal Care', 'Body Lotion').
    'Body Lotion (from lotion)' -> (None, 'Body Lotion'). A plain word -> (None, None, words)."""
    t = re.sub(r"\s*\(from .*\)$", "", str(label or "")).strip()
    bits = [b.strip() for b in t.split(">") if b.strip()]
    if bits and bits[0].lower() == "best sellers":
        bits = bits[1:]
    if len(bits) >= 2:
        return bits[0], bits[1], None
    if len(bits) == 1:
        return None, bits[0], bits[0]
    return None, None, None


def _queries(label, words):
    """Ways to match the category in the file, most exact first. Each is (where text, parameters)."""
    if re.sub(r"\s+", " ", str(label or "")).strip().lower() == "best sellers":
        return [("1 = 1", [])]          # Best Sellers = the whole catalog, best sales rank first (no category filter)
    main, sub, plain = _parts(label)
    out = []
    if main and sub:
        out.append(("(rankcat = ? OR path LIKE ?) AND (path LIKE ? OR title LIKE ?)", [main, "%>" + main, "%" + sub + "%", "%" + sub + "%"]))
        out.append(("(path LIKE ? OR title LIKE ?)", ["%" + sub + "%", "%" + sub + "%"]))
    elif sub:
        out.append(("(path LIKE ? OR title LIKE ? OR rankcat = ?)", ["%" + sub + "%", "%" + sub + "%", sub]))
    toks = [w for w in re.split(r"[^A-Za-z0-9]+", str(words or plain or "")) if len(w) > 1][:5]
    if toks:
        out.append((" AND ".join(["title LIKE ?"] * len(toks)), ["%" + w + "%" for w in toks]))
    return out


def count(label, words):
    """How many products of this category are in the catalog file (0 when the file is not there or has none)."""
    if not available():
        return 0
    try:
        con = _open()
    except sqlite3.Error:
        return 0
    try:
        for where, params in _queries(label, words):
            n = con.execute("SELECT COUNT(*) FROM products WHERE (" + where + ") AND rank IS NOT NULL", params).fetchone()[0]
            if n:
                return int(n)
        return 0
    except sqlite3.Error:
        return 0
    finally:
        con.close()


def candidates(label, words, after_rank, limit, recent, min_rank=None):
    """Products of one category from the catalog file, best sales rank first, starting at after_rank.
    recent(asin) -> True for products she looked at lately (skipped). Returns (list in the same shape as an Amazon search result,
    last rank reached or None when the category has nothing left)."""
    if not available():
        return [], None
    try:
        con = _open()
    except sqlite3.Error:
        return [], None
    try:
        for where, params in _queries(label, words):
            sql = ("SELECT asin,title,brand,rank,rankcat,variation FROM products WHERE (" + where + ") AND rank IS NOT NULL AND rank >= ? "
                   + ("AND rank <= ? " if min_rank else "") + "ORDER BY rank, asin")
            args = list(params) + [int(after_rank or 0)] + ([int(min_rank)] if min_rank else [])
            cur = con.execute(sql, args)
            out, last = [], None
            for r in cur:
                last = r["rank"]
                if recent(r["asin"]):
                    continue
                out.append({"asin": r["asin"], "title": str(r["title"] or r["asin"])[:90], "brand": str(r["brand"] or "")[:40],
                            "rank": r["rank"], "category": str(r["rankcat"] or "")[:40],
                            "variation": bool(r["variation"]) if r["variation"] is not None else None, "browse": ("", "")})
                if len(out) >= limit:
                    return out, last
            if out:
                return out, last
            if last is not None or after_rank:     # this match exists but nothing new is left in it: the category is done
                return [], None
        return [], None
    except sqlite3.Error:
        return [], None
    finally:
        con.close()
