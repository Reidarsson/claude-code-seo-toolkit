#!/bin/bash
# set_key.sh — store your DataForSEO login + password OUTSIDE the project, without showing them.
# From "AI SEO In Detail", Episode 6 (youtube.com/@AISEOInDetail).
#
# Run it yourself, in your own terminal - never paste a key into a chat with an AI assistant:
#   bash scripts/set_key.sh
# It writes ~/.seo-secrets/dataforseo.env (folder 700, file 600). Load it before you run a script:
#   set -a; source ~/.seo-secrets/dataforseo.env; set +a
set -eu
DIR="$HOME/.seo-secrets"; FILE="$DIR/dataforseo.env"
mkdir -p "$DIR"; chmod 700 "$DIR"
read -r -p "DataForSEO API login (e-mail): " LOGIN
read -r -s -p "DataForSEO API password (not shown): " PASS; echo
[ -n "$LOGIN" ] && [ -n "$PASS" ] || { echo "empty - nothing written"; exit 1; }
umask 077
printf 'DATAFORSEO_LOGIN=%q\nDATAFORSEO_PASSWORD=%q\n' "$LOGIN" "$PASS" > "$FILE"
chmod 600 "$FILE"
echo "written: $FILE (600). Nothing was printed, and nothing was written inside the project."
