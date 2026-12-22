#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
compose=(docker compose --profile local-ai)
"${compose[@]}" up -d ollama
for attempt in {1..30}; do
  if "${compose[@]}" exec -T ollama ollama list >/dev/null 2>&1; then
    "${compose[@]}" exec -T ollama sh -c 'ollama pull "$OLLAMA_MODEL"'
    exec "${compose[@]}" up --build
  fi
  sleep 2
done
echo "Ollama did not start. Check docker compose --profile local-ai logs ollama." >&2
exit 1
