#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
compiler="${CC:-/Developer/usr/bin/gcc}"
output="$(mktemp -d "${TMPDIR:-/tmp}/artemlab-cooling-ipc.XXXXXXXX")"
trap 'rm -rf "$output"' EXIT
./build.sh "$output/artemlab-cooling"
"$output/artemlab-cooling" --self-test
"$compiler" -std=gnu99 -Wall -Wextra -Werror -mmacosx-version-min=10.6 -isysroot /Developer/SDKs/MacOSX10.6.sdk \
    -framework IOKit status_test.c smc.c -o "$output/status-test"
"$output/status-test" | /usr/bin/grep '"state":"write-error".*"floor_rpm":2100'
