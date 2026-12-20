#!/usr/bin/env bash
# Remove everything this project created in Docker, and nothing else:
#   - containers, network and volumes labelled with the compose project name
#     (this includes the weather bot's model volume, ollama-models: the model is
#     downloaded again next time)
#   - the image we built (avathon-weather)
#   - the Mailpit and Ollama images, but only if no container at all still uses them
# Safe to run twice. Deliberately has NO prune commands: other projects share this Docker.
# Works with macOS's stock bash 3.2 (no mapfile, no associative arrays).

set -u

PROJECT="avathon-weather"
LABEL="com.docker.compose.project=${PROJECT}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
MAILPIT_IMAGE="$(grep -o 'axllent/mailpit:[A-Za-z0-9._-]*' "${HERE}/docker-compose.yml" | head -n 1)"
OLLAMA_IMAGE="$(grep -o 'ollama/ollama:[A-Za-z0-9._-]*' "${HERE}/docker-compose.yml" | head -n 1)"

if ! docker info >/dev/null 2>&1; then
  echo "Docker is not running; nothing to clean."
  exit 1
fi

removed=0

echo "== Containers (project ${PROJECT})"
ids="$(docker ps -aq --filter "label=${LABEL}")"
if [ -z "$ids" ]; then
  echo "   none"
else
  for id in $ids; do
    name="$(docker inspect --format '{{.Name}}' "$id" | sed 's|^/||')"
    echo "   removing container ${name}"
    docker rm -f -v "$id" >/dev/null && removed=$((removed + 1))
  done
fi

echo "== Networks"
ids="$(docker network ls -q --filter "label=${LABEL}")"
if [ -z "$ids" ]; then
  echo "   none"
else
  for id in $ids; do
    echo "   removing network $(docker network inspect --format '{{.Name}}' "$id")"
    docker network rm "$id" >/dev/null && removed=$((removed + 1))
  done
fi

echo "== Volumes"
names="$(docker volume ls -q --filter "label=${LABEL}")"
if [ -z "$names" ]; then
  echo "   none"
else
  for v in $names; do
    echo "   removing volume ${v}"
    docker volume rm "$v" >/dev/null && removed=$((removed + 1))
  done
fi

echo "== Images built by this project"
ids="$(docker image ls -q --filter "label=${LABEL}"; docker image ls -q "${PROJECT}")"
ids="$(echo "$ids" | sort -u)"
if [ -z "$ids" ]; then
  echo "   none"
else
  for id in $ids; do
    echo "   removing image $(docker image inspect --format '{{index .RepoTags 0}}' "$id" 2>/dev/null || echo "$id")"
    docker image rm -f "$id" >/dev/null && removed=$((removed + 1))
  done
fi

# An image we pulled (not built): remove it only if no container, from any project, uses it.
remove_unused_image() {
  name="$1"
  echo "== Image ${name:-unknown}"
  if [ -z "$name" ] || [ -z "$(docker image ls -q "$name")" ]; then
    echo "   not present"
  elif [ -n "$(docker ps -aq --filter "ancestor=${name}")" ]; then
    echo "   kept: another container still uses it"
  else
    echo "   removing image ${name}"
    docker image rm "$name" >/dev/null && removed=$((removed + 1))
  fi
}

remove_unused_image "$MAILPIT_IMAGE"
remove_unused_image "$OLLAMA_IMAGE"

echo "Done: ${removed} item(s) removed. The python:3.12-slim base image and the build cache are left alone (shared)."
