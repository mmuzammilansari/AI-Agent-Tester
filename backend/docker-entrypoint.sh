#!/bin/sh
# Starts as root only to make the data volume writable (Railway and Docker mount
# volumes owned by root), then drops to the unprivileged "app" user.
set -e
if [ "$(id -u)" = "0" ]; then
  mkdir -p "${DATA_DIR:-/data}"
  chown -R app:app "${DATA_DIR:-/data}"
  exec setpriv --reuid=app --regid=app --init-groups "$@"
fi
exec "$@"
