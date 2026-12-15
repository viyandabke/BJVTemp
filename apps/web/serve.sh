#!/usr/bin/env sh
# Serves the goal map on http://localhost:5173 (the API only allows ports 3000 and 5173).
cd "$(dirname "$0")" && exec python3 -m http.server 5173 --bind 127.0.0.1
