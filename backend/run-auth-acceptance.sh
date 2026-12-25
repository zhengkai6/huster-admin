#!/bin/sh
set -eu
cd "$(dirname "$0")"
project="aems-auth-$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
compose() { docker compose -p "$project" -f compose.test.yaml "$@"; }
trap 'compose down --volumes --remove-orphans' EXIT
trap 'exit 130' INT TERM
compose build tests
compose up -d --wait db
compose run --rm --no-deps -e AUTH_HTTP_DISPOSABLE=1 tests \
    python -m pytest -q -p no:cacheprovider tests/auth_http_acceptance.py
