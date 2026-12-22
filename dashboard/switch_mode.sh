#!/bin/bash
# Usage:  bash switch_mode.sh demo   -> the dashboard with made-up data only (for recording)
#         bash switch_mode.sh real   -> the real dashboard (your store)
mode="$1"
case "$mode" in
  demo) flags="--demo --no-window" ;;
  real) flags="--no-window" ;;
  *) echo "Use: bash switch_mode.sh demo   or   bash switch_mode.sh real"; exit 1 ;;
esac
DASH="$(cd "$(dirname "$0")" && pwd)/dyna_dashboard.py"
for p in $(pgrep -f "^python3 $DASH"); do kill "$p"; done
sleep 2
cd ~ && (setsid nohup python3 "$DASH" $flags >/dev/null 2>&1 &)
sleep 3
if pgrep -f "^python3 $DASH" >/dev/null; then echo "Dashboard started in $mode mode."; else echo "It did not start."; fi
