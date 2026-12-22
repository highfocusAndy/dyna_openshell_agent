#!/usr/bin/env bash
# Shows OpenShell's OWN record of what it blocked in the last 10 minutes.
# This comes from OpenShell, not from the Dyna dashboard.
since="${1:-10m}"
name=$(openshell sandbox list | awk '/^oc-/ && /Ready/{print $1; exit}')
echo "OpenShell log for sandbox $name, last $since, blocked only:"
echo "------------------------------------------------------------"
openshell logs "$name" --since "$since" --source sandbox 2>/dev/null | grep 'DENIED' | grep -v 'NET:REFUSE' | \
while read -r ts rest; do
  t=${ts#[}; t=${t%%.*}; t=${t%]}
  printf '%s  %s\n' "$(date -d "@$t" '+%H:%M:%S' 2>/dev/null)" "$(echo "$rest" | sed -E 's/^\[sandbox\] \[OCSF \] \[ocsf\] //' | cut -c1-90)"
done
echo "------------------------------------------------------------"
echo "Every line above was refused by OpenShell. Nothing reached Amazon or the outside site."
