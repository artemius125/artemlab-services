#!/bin/bash
# Compatibility entry point: build the single application, including its agent.
set -euo pipefail
src=$(cd -- "$(dirname -- "$0")" && pwd)
exec bash "$src/build-unified.sh" "$@"
