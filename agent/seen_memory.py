#!/usr/bin/env python3
"""Dyna's memory of what she has already looked at, so each morning brings NEW products, not the same ones.

- seen.json: every product (ASIN) she checked, when, and what came of it. Seen products are skipped for SEEN_DAYS days.
- cursors.json: where she stopped in each search, so the next scan carries on with the next page of results.
Both files are private (data/private/, never in the public repo). Read-only agent: this only remembers; it changes nothing on Amazon."""
import json, os, time

HERE = os.path.dirname(os.path.abspath(__file__))
PRIVATE = os.path.join(HERE, "data", "private")
SEEN_DAYS = 7
KEEP_DAYS = 45
MAX_ENTRIES = 20000


def _load(name):
    try:
        with open(os.path.join(PRIVATE, name), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(name, data):
    os.makedirs(PRIVATE, exist_ok=True)
    path = os.path.join(PRIVATE, name)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(path + ".tmp", path)


class Memory:
    def __init__(self):
        now = time.time()
        self.seen = {a: v for a, v in _load("seen.json").items() if isinstance(v, dict) and now - v.get("ts", 0) < KEEP_DAYS * 86400}
        self.cursors = _load("cursors.json")
        self.dirty = 0

    def recent(self, asin):
        v = self.seen.get(asin)
        return bool(v) and time.time() - v.get("ts", 0) < SEEN_DAYS * 86400

    def mark(self, asin, result):
        self.seen[asin] = {"ts": time.time(), "r": result}
        self.dirty += 1
        if self.dirty >= 8:
            self.flush()

    def cursor(self, key):
        c = self.cursors.get(key)
        return c.get("token") if isinstance(c, dict) else None

    def set_cursor(self, key, token):
        if token:
            self.cursors[key] = {"token": token, "ts": time.time()}
        else:
            self.cursors.pop(key, None)
        self.dirty += 1

    def flush(self):
        if len(self.seen) > MAX_ENTRIES:
            keep = sorted(self.seen.items(), key=lambda kv: kv[1].get("ts", 0), reverse=True)[:MAX_ENTRIES]
            self.seen = dict(keep)
        _save("seen.json", self.seen)
        _save("cursors.json", self.cursors)
        self.dirty = 0

    def counts(self):
        return {"seen": len(self.seen)}
