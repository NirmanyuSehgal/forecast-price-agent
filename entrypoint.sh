#!/bin/sh
set -e

# Run the main process as the unprivileged "fpa" user. When started as root
# (e.g. via `docker compose up` where the named volume may be root-owned),
# fix ownership of the data dir first, then drop privileges via setpriv.
if [ "$(id -u)" = "0" ]; then
    mkdir -p /app/data/runs /app/data/checkpoints
    chown -R fpa:fpa /app/data
    exec setpriv --reuid fpa --regid fpa --clear-groups "$@"
fi

exec "$@"
