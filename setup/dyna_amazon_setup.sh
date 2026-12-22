#!/usr/bin/env bash
# Gives OpenShell the Amazon keys and a read-only rule. Keys stay with the OpenShell gateway, not in the sandbox.
set -euo pipefail

KEYS="$HOME/.dyna-secrets/spapi.env"
PROFILE="$HOME/.dyna-secrets/dyna-amazon.yaml"

value() { grep -m1 "^$1=" "$KEYS" | cut -d= -f2- | tr -d '\r"'"'" ; }

export SP_API_CLIENT_ID="$(value SP_API_CLIENT_ID)"
export SP_API_CLIENT_SECRET="$(value SP_API_CLIENT_SECRET)"
export SP_API_REFRESH_TOKEN="$(value SP_API_REFRESH_TOKEN)"

cat > "$PROFILE" <<'YAML'
id: dyna-amazon
display_name: Dyna Amazon read-only
description: Read-only Amazon SP-API access for the Dyna agent
category: data
credentials:
  - name: access_token
    description: Amazon SP-API access token, refreshed by the gateway
    env_vars: [SPAPI_ACCESS_TOKEN]
    required: true
    auth_style: header
    header_name: x-amz-access-token
    refresh:
      strategy: oauth2_refresh_token
      token_url: https://api.amazon.com/auth/o2/token
      refresh_before: "600s"
      max_lifetime: "3600s"
      material:
        - name: client_id
          description: LWA client ID
          required: true
        - name: client_secret
          description: LWA client secret
          required: true
          secret: true
        - name: refresh_token
          description: LWA refresh token
          required: true
          secret: true
endpoints:
  - host: sellingpartnerapi-na.amazon.com
    port: 443
    protocol: rest
    enforcement: enforce
    rules:
      - allow: { method: GET, path: "/orders/2026-01-01/orders" }
      - allow: { method: GET, path: "/orders/2026-01-01/orders/*" }
      - allow: { method: GET, path: "/listings/2021-08-01/restrictions" }
      - allow: { method: GET, path: "/products/pricing/v0/competitivePrice" }
      - allow: { method: POST, path: "/products/fees/v0/feesEstimate" }
      - allow: { method: POST, path: "/products/fees/v0/items/*/feesEstimate" }
      - allow: { method: GET, path: "/catalog/2022-04-01/items" }
      - allow: { method: GET, path: "/products/pricing/v0/items/*/offers" }
      - allow: { method: GET, path: "/fba/inventory/v1/summaries" }
      - allow: { method: GET, path: "/sellers/v1/marketplaceParticipations" }
binaries:
  - /usr/local/bin/python3
  - /usr/local/bin/python3.12
YAML

# Safe to run again: remove only what this script made before.
openshell provider delete dyna-amazon >/dev/null 2>&1 || true
openshell profile delete dyna-amazon  >/dev/null 2>&1 || true

echo "1. Checking the rule file";  openshell profile lint -f "$PROFILE"


echo "2. Saving the rule";         openshell profile import -f "$PROFILE"
echo "3. Creating the provider";   openshell provider create --name dyna-amazon --type dyna-amazon --credential SPAPI_ACCESS_TOKEN=pending
echo "4. Giving it the keys"
openshell provider refresh configure dyna-amazon \
  --credential-key SPAPI_ACCESS_TOKEN \
  --strategy oauth2-refresh-token \
  --material client_id="$SP_API_CLIENT_ID" \
  --secret-material-env client_secret=SP_API_CLIENT_SECRET \
  --secret-material-env refresh_token=SP_API_REFRESH_TOKEN
echo "5. Getting the first token";  openshell provider refresh rotate dyna-amazon --credential-key SPAPI_ACCESS_TOKEN
echo "6. Status";                   openshell provider refresh status dyna-amazon
