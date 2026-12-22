#!/usr/bin/env bash
# Opens Dyna in her own Edge window: no address bar, voice allowed without a click.
# The private key is read from the secrets folder here and is never printed.
KEY="$(cat "$HOME/.dyna-secrets/dashboard.key")"
powershell.exe -NoProfile -Command "Start-Process msedge -ArgumentList '--app=http://127.0.0.1:8765/?key=$KEY','--autoplay-policy=no-user-gesture-required','--no-first-run','--start-maximized',('--user-data-dir=\"' + \$env:LOCALAPPDATA + '\\DynaEdge\"')" >/dev/null 2>&1
echo "Dyna's window is open (no address bar)."
