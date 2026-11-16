#!/bin/bash
set -euo pipefail
src=$(cd -- "$(dirname -- "$0")" && pwd)
app="$1/Сервисы ArtemLab.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
/usr/bin/clang -arch x86_64 -mmacosx-version-min=10.6 -isysroot /Developer/SDKs/MacOSX10.6.sdk -fobjc-exceptions -fstack-protector-all -Wl,-pie -Wall -framework Cocoa -framework Security "$src/manager.m" "$src/workspace.m" "$src/flow-chart.m" "$src/control_shared.m" -o "$app/Contents/MacOS/MacServers"
/opt/local/bin/python3.12 - "$app" <<'PY'
from pathlib import Path
import plistlib,sys
p=Path(sys.argv[1]);d={'CFBundleExecutable':'MacServers','CFBundleIdentifier':'home.artemlab.ServiceDesk','CFBundleName':'Сервисы ArtemLab','CFBundleDisplayName':'Сервисы ArtemLab','CFBundlePackageType':'APPL','CFBundleShortVersionString':'3.1','CFBundleVersion':'4','LSMinimumSystemVersion':'10.6','NSHighResolutionCapable':False,'CFBundleIconFile':'AppIcon.icns'}
(p/'Contents/Info.plist').write_bytes(plistlib.dumps(d))
PY
/opt/local/bin/python3.12 - "$src/assets/ServiceDesk-512.png" "$app/Contents/Resources/AppIcon.icns" <<'PY'
from pathlib import Path
import struct,sys
p=Path(sys.argv[1]).read_bytes()
Path(sys.argv[2]).write_bytes(b'icns'+struct.pack('>I',16+len(p))+b'ic09'+struct.pack('>I',8+len(p))+p)
PY
/usr/bin/codesign -s - --force "$app"
/usr/bin/codesign -v "$app"
