#!/bin/bash
# Native, read-only UI review on the real Snow Leopard desktop.
# A separate bundle ID keeps review geometry out of the installed app's defaults.
set -euo pipefail
src=$(cd -- "$(dirname -- "$0")/.." && pwd)
out=$(mktemp -d /tmp/artemlab-ui-review.XXXXXX)
app="$out/ArtemLab Review.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
/usr/bin/clang -arch x86_64 -mmacosx-version-min=10.6 -isysroot /Developer/SDKs/MacOSX10.6.sdk -fobjc-exceptions -Wall -framework Cocoa -framework Security -framework ApplicationServices "$src/tests/maintenance-ui-test.m" "$src/metrics_client.m" "$src/event_source.m" "$src/workspace.m" "$src/tunnels.m" "$src/status_cell.m" "$src/flow-chart.m" "$src/control_shared.m" "$src/machine_keychain.m" -o "$app/Contents/MacOS/MacServers"
cp "$src/tunnel_readout.py" "$app/Contents/Resources/"
/opt/local/bin/python3.12 - "$app" <<'PY'
from pathlib import Path
import plistlib,sys
(Path(sys.argv[1])/'Contents/Info.plist').write_bytes(plistlib.dumps({'CFBundleExecutable':'MacServers','CFBundleIdentifier':'home.artemlab.ServiceDesk.Review','CFBundleName':'ArtemLab Review','CFBundlePackageType':'APPL','LSMinimumSystemVersion':'10.6'}))
PY
"$app/Contents/MacOS/MacServers" "$@"
