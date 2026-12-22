#!/usr/bin/env bash
# Clean slate for recording: bash ~/dyna_clear_demo.sh [demo|real]
# Hides the blocked-attack rows and the flags older than now ON THIS DASHBOARD'S SCREEN only.
# OpenShell's own log is never touched, so nothing is erased from the real record.
mode="${1:-demo}"
if [ "$mode" = "demo" ]; then dir="$HOME/dyna-demo/home"; else dir="$HOME/dyna-dashboard"; fi
mkdir -p "$dir"
printf '{"t": %s}\n' "$(date +%s)" > "$dir/blocks_cleared.json"
echo "Cleared the $mode Safety list on screen (OpenShell's log is untouched)."
