#!/usr/bin/env bash
# Start the test inbox and the scheduler. The daily email goes out when nobody is
# there to answer, so its address is asked for now (nothing is saved in a file):
#   make up                      asks "Send the daily email to which address?"
#   make up TO=you@example.com   no question
# Pressing Enter, or running without a terminal, starts with the daily email off.
# The address stays with the scheduler container until `make up` or `make down`.

set -eu
cd "$(dirname "$0")/.."

to="${TO:-}"
if [ -z "$to" ] && [ -t 0 ]; then
  read -r -p "Send the daily email to which address? (Enter = no daily email) " to || true
fi
export DAILY_TO="$to"

docker compose build
# Check the address and settings first: a bad one would leave the scheduler restarting.
docker compose run --rm --no-deps -T scheduler python -m weather_app.scheduler --check
docker compose up -d

if [ -n "$to" ]; then
  echo "Started. Daily email: on, to $to. If today's is still due, it goes out now."
else
  echo "Started. Daily email: off. Turn it on with: make up TO=you@example.com"
fi
echo "Test inbox: http://localhost:8025"
