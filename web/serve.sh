#!/usr/bin/env sh
# WebHID needs a secure context; http://localhost qualifies.
cd "$(dirname "$0")" || exit 1
echo "Open http://localhost:8080 in Chrome or Edge"
exec python3 -m http.server 8080 --bind 127.0.0.1
