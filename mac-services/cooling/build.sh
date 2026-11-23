#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
output="${1:-$PWD/artemlab-cooling}"
compiler="${CC:-/Developer/usr/bin/gcc}"
"$compiler" -std=gnu99 -Wall -Wextra -Werror -mmacosx-version-min=10.6 -isysroot /Developer/SDKs/MacOSX10.6.sdk \
    -framework IOKit cooling.c smc.c -o "$output"
