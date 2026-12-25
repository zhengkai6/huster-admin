#!/bin/sh
# Local rehearsal certificate for the step 08 HTTPS overlay.
# Production must mount a real certificate issued for the public host name.
set -eu

dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
host=${1:-localhost}

openssl req -x509 -newkey rsa:2048 -nodes -days 30 \
    -keyout "$dir/server.key" -out "$dir/server.crt" \
    -subj "/CN=$host" \
    -addext "subjectAltName=DNS:$host,DNS:localhost,IP:127.0.0.1"
chmod 600 "$dir/server.key"
echo "wrote $dir/server.crt and $dir/server.key (valid 30 days, CN=$host)"
