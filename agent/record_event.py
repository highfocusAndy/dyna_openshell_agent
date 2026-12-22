"""Record one safety flag with its real time.  Usage: python3 record_event.py "One plain sentence."
Adds {"text": ..., "at": <seconds since 1970>} to data/safety_events.json. Writes only inside Dyna's own data folder."""
import json, sys, time
from pathlib import Path

path = Path(__file__).resolve().parent / "data" / "safety_events.json"
text = " ".join(sys.argv[1:]).strip()[:300]
if not text:
    sys.exit("Give one plain sentence to record.")
try:
    items = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    if not isinstance(items, list):
        items = []
except ValueError:
    items = []
items.append({"text": text, "at": int(time.time())})
path.parent.mkdir(exist_ok=True)
path.write_text(json.dumps(items, indent=1), encoding="utf-8")
print("Recorded.")
