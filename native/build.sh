#!/bin/bash
# Run on the target Mac with Xcode 3.2.6 and the existing MacPorts Python 3.12.
set -euo pipefail
native_dir=$(cd -- "$(dirname -- "$0")" && pwd)
source_dir=$(cd -- "$native_dir/.." && pwd)
build_dir=${1:-"$native_dir/build"}
app="$build_dir/CloudPub Desk.app"
if [ -e "$app" ]; then
  echo 'Choose a fresh output directory; this build does not overwrite an app.' >&2
  exit 1
fi
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
/usr/bin/clang -arch x86_64 -mmacosx-version-min=10.6 \
  -isysroot /Developer/SDKs/MacOSX10.6.sdk -fobjc-exceptions -Wall \
  -fstack-protector-all -Wl,-pie -framework Cocoa -framework Security \
  "$native_dir/main.m" "$source_dir/mac-services/control_shared.m" -o "$app/Contents/MacOS/CloudPubDesk"
cp "$native_dir/Info.plist" "$app/Contents/Info.plist"
cp "$native_dir/gui_worker.py" "$native_dir/repovault_bridge.py" "$native_dir/repovault-cert.pem" "$native_dir/migrated_apps.py" "$native_dir/traffic_stats.py" "$native_dir/cloudpub-identity.json" "$source_dir/legacy_client.py" "$source_dir/LICENSE" "$source_dir/NOTICE" "$app/Contents/Resources/"
cp -R "$source_dir/vendor" "$app/Contents/Resources/vendor"
cp "$native_dir/assets/CloudPub-512.png" "$build_dir/icon.png"
/opt/local/bin/python3.12 - "$build_dir/icon.png" "$app/Contents/Resources/AppIcon.icns" <<'PY'
from pathlib import Path
import struct,sys
p=Path(sys.argv[1]).read_bytes()
Path(sys.argv[2]).write_bytes(b'icns'+struct.pack('>I',16+len(p))+b'ic09'+struct.pack('>I',8+len(p))+p)
PY
/usr/bin/codesign -s - --force "$app"
/usr/bin/codesign -v "$app"
if /usr/bin/strings "$app/Contents/MacOS/CloudPubDesk" | /usr/bin/grep -q -- '--integration-test'; then
  echo 'Refusing a build containing integration-test code.' >&2
  exit 1
fi
printf 'Built: %s\n' "$app"
