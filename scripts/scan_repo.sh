#!/bin/bash
# Secret and private-data scan for this repository. Run from anywhere:  bash scripts/scan_repo.sh
# Checks the working tree (and git history if this is a git repo). Prints PASS or FAIL. Exit code 1 on FAIL.
cd "$(dirname "$0")/.." || exit 2
fail=0
note() { echo "FAIL  $1"; fail=1; }

# 1. forbidden file names
bad=$(find . -path ./.git -prune -o -type f \( -name "*.bak*" -o -name "*.db" -o -name "*.sqlite" -o -name "*.env" -o -name ".env" \
  -o -name "amazon_orders.json" -o -name "seller_id.txt" -o -name "skip_asins.json" -o -name "store.json" -o -name "catalog.csv" \
  -o -name "catalog.db" -o -name "DREAMS.md" -o -name "talk.webm" -o -name "last_agent_replies.txt" -o -name "*.pyc" -o -name "dashboard.key" \
  -o -name "*.png" -o -name "*.jpg" -o -name "*.jpeg" -o -name "*.webm" -o -name "*.mp4" \) -print)
[ -n "$bad" ] && note "forbidden files present:
$bad"
for d in .dyna-secrets dyna-policies private memory __pycache__; do
  hit=$(find . -path ./.git -prune -o -type d -name "$d" -print)
  [ -n "$hit" ] && note "forbidden folder: $hit"
done

# 2. secret-looking text in all tracked-or-not files
files=$(find . -path ./.git -prune -o -type f ! -name scan_repo.sh -print)
pat='(AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|amzn1\.(oa2-cs|oa2-client)\.[0-9a-f]{20,}|Atzr\|[A-Za-z0-9_-]{20,}|Atza\|[A-Za-z0-9_-]{20,}|sk-ant-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{32,}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|xox[baprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|eleven[a-z_]*key *[=:] *[A-Za-z0-9]{20,}|[?&]key=[A-Za-z0-9_-]{20,})'
hits=$(echo "$files" | xargs grep -I -n -E "$pat" 2>/dev/null | cut -c1-120)
[ -n "$hits" ] && note "secret-looking text:
$hits"

# 3. personal paths, e-mail addresses and the owner's first name in code and docs
pers=$(echo "$files" | xargs grep -I -n -E "(/home/andyc|C:\\\\Users\\\\andyc|andyc@|@gmail\.com|@outlook\.com|@hotmail\.com|@yahoo\.com|highfocus)" 2>/dev/null | cut -c1-120)
[ -n "$pers" ] && note "personal path or address:
$pers"

# 4. seller / merchant ids and real-looking ASINs outside the sample (Amazon seller ids look like A + 12-13 capitals/digits)
sell=$(echo "$files" | grep -v "^./sample/" | xargs grep -I -n -E "\bA[0-9A-Z]{12,13}\b" 2>/dev/null | grep -v -E "ATVPDKIKX0DER|A2EUQ1WTGCTBG2|A1F83G8C2ARO7P|DEMO|AMAZON|ABCDEFGH|AUTOMATIC|AMAZON_|API|ARGUMENT" | cut -c1-120)
[ -n "$sell" ] && echo "REVIEW  possible seller id or ASIN (check by eye):
$sell"

# 5. git history (only when this is a git repo)
if [ -d .git ]; then
  hist=$(git log --all -p 2>/dev/null | grep -E -n "$pat" | cut -c1-120 | head)
  [ -n "$hist" ] && note "secret-looking text in git history:
$hist"
fi

if [ $fail -eq 0 ]; then echo "PASS  no secrets, private files or personal paths found"; else exit 1; fi
