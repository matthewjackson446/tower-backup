#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -f .env ]; then
  echo 'Copy .env.example to .env, set paths and private binding, then create APPDATA_DIR/state and APPDATA_DIR/restores.' >&2
  exit 1
fi
docker compose config --quiet
docker compose pull
docker compose up -d
