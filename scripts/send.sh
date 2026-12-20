#!/usr/bin/env bash
# Send one weather email now. Asks for the address unless TO is given:
#   make send                                        asks "Send to which email address?"
#   make send TO=you@example.com                     no question (for scripts and AI assistants)
#   make send TO=you@example.com LAT=51.5 LON=-0.12  another place
# The address is checked by weather_app before anything is fetched or sent.
# Works with macOS's stock bash 3.2.

set -eu
cd "$(dirname "$0")/.."

to="${TO:-}"
lat="${LAT:-}"
lon="${LON:-}"

if [ -z "$to" ]; then
  if [ ! -t 0 ]; then  # nobody is there to answer
    echo "No address given. Use: make send TO=you@example.com" >&2
    exit 2
  fi
  read -r -p "Send to which email address? " to
fi
if [ -z "$to" ]; then
  echo "No address given, nothing was sent." >&2
  exit 2
fi

if [ -n "$lat" ] || [ -n "$lon" ]; then
  # --lat=VALUE, not "--lat VALUE": a negative number could be read as an option.
  # If only one is given, the job itself explains that both are needed.
  set -- ${lat:+"--lat=$lat"} ${lon:+"--lon=$lon"}
else
  set --
fi

docker compose run --rm --build job --to="$to" "$@"
echo "Done. If the line above says 'via mailpit', read the email at http://localhost:8025. Otherwise check the real inbox, and Spam."
