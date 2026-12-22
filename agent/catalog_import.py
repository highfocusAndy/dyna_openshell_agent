"""Turns the owner's catalog export (catalog.csv) into data/private/catalog.db for Dyna.
Run it on your computer in the Ubuntu window:   python3 catalog_import.py
It only reads the csv. Nothing is sent anywhere. The database stays in data/private/ (never published)."""
import csv, glob, os, re, sqlite3, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data", "private", "catalog.db")
ASIN = re.compile(r"[A-Z0-9]{10}")


def find_csv(argv):
    if len(argv) > 1:
        return argv[1]
    hits = glob.glob("/mnt/c/Users/*/catalog-export/catalog.csv")
    if not hits:
        sys.exit("catalog.csv not found. Run: python3 catalog_import.py /path/to/catalog.csv")
    return hits[0]


def num(text, kind):
    try:
        return kind(float(text))
    except (TypeError, ValueError):
        return None


def main():
    src = find_csv(sys.argv)
    os.makedirs(os.path.dirname(OUT), mode=0o700, exist_ok=True)
    tmp = OUT + ".new"
    if os.path.exists(tmp):
        os.remove(tmp)
    con = sqlite3.connect(tmp)
    con.execute("CREATE TABLE products (asin TEXT PRIMARY KEY, title TEXT, brand TEXT, rank INTEGER, rankcat TEXT, path TEXT, variation INTEGER)")
    csv.field_size_limit(10_000_000)
    rows, kept, batch, t0 = 0, 0, [], time.time()
    with open(src, newline="", encoding="utf-8", errors="replace") as f:
        for r in csv.DictReader(f):
            rows += 1
            asin = (r.get("asin") or "").strip().upper()
            if not ASIN.fullmatch(asin) or (r.get("removedAt") or "").strip():
                continue
            batch.append((asin, (r.get("title") or "")[:200], (r.get("brand") or "")[:60], num(r.get("salesRank"), int),
                          (r.get("salesRankCategory") or "")[:60], (r.get("categoryPath") or "")[:400],
                          1 if str(r.get("hasVariationFamily") or "").strip() in ("1", "true", "True") else 0))
            kept += 1
            if len(batch) >= 20000:
                con.executemany("INSERT OR REPLACE INTO products VALUES (?,?,?,?,?,?,?)", batch)
                batch = []
                print(f"  {rows:,} rows read ({time.time() - t0:.0f} s)", flush=True)
    if batch:
        con.executemany("INSERT OR REPLACE INTO products VALUES (?,?,?,?,?,?,?)", batch)
    con.execute("CREATE INDEX idx_rank ON products(rank)")
    con.execute("CREATE INDEX idx_cat ON products(rankcat, rank)")
    con.commit()
    top = con.execute("SELECT rankcat, COUNT(*) FROM products GROUP BY rankcat ORDER BY 2 DESC LIMIT 8").fetchall()
    con.execute("VACUUM")
    con.close()
    os.replace(tmp, OUT)
    os.chmod(OUT, 0o600)
    print(f"Done. {kept:,} products kept out of {rows:,} rows ({os.path.getsize(OUT) // 1_000_000} MB). Biggest categories:")
    for name, n in top:
        print(f"  {n:>8,}  {name}")
    print("Dyna reads it from the next search on.")


if __name__ == "__main__":
    main()
