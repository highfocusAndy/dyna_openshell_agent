#!/usr/bin/env python3
"""Dyna's category list: the owner's private list (data/private/categories.json: names and Amazon browse-node ids only)
tells her where to look when the Best Sellers search or a typed category name is used. Read-only; the file stays on this computer
and is never part of the public code."""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))

PRIVATE = os.path.join(HERE, "data", "private")
CAT_FILE = os.path.join(PRIVATE, "categories.json")


def available():
    return os.path.isfile(CAT_FILE)


def load_categories():
    """[(category name, {"name":..., "nodes":[...]}), ...] for every subcategory."""
    with open(CAT_FILE, encoding="utf-8") as f:
        data = json.load(f)
    out = []
    for c in data.get("categories") or []:
        for s in c.get("subs") or []:
            name = str(s.get("name") or "").strip()
            if name:
                out.append((str(c.get("name") or "")[:40], {"name": name[:60], "nodes": [str(n) for n in (s.get("nodes") or c.get("nodes") or [])[:3]]}))
    return out
