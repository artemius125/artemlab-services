#!/bin/bash
set -euo pipefail
src=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd "$src/.." && pwd)
out="$1"
app="$out/Сервисы ArtemLab.app"
agent="$app/Contents/Helpers/ArtemLab Tunnel Agent.app"
if [ -e "$app" ]; then
  echo "Choose a fresh build output directory." >&2
  exit 1
fi
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" "$agent/Contents/MacOS" "$agent/Contents/Resources"
/usr/bin/clang -arch x86_64 -mmacosx-version-min=10.6 -isysroot /Developer/SDKs/MacOSX10.6.sdk -fobjc-exceptions -fstack-protector-all -Wl,-pie -Wall -framework Cocoa -framework Security "$src/manager.m" "$src/workspace.m" "$src/tunnels.m" "$src/status_cell.m" "$src/flow-chart.m" "$src/control_shared.m" -o "$app/Contents/MacOS/MacServers"
/usr/bin/clang -DARTEMLAB_TUNNEL_AGENT=1 -arch x86_64 -mmacosx-version-min=10.6 -isysroot /Developer/SDKs/MacOSX10.6.sdk -fobjc-exceptions -fstack-protector-all -Wl,-pie -Wall -framework Cocoa -framework Security "$root/native/main.m" "$src/control_shared.m" -o "$agent/Contents/MacOS/TunnelAgent"
cp "$src/"{tunnel_readout.py,remove_publication.py} "$root/legacy_client.py" "$app/Contents/Resources/"
cp -R "$root/vendor" "$app/Contents/Resources/vendor"
cp "$root/native/"{gui_worker.py,repovault_bridge.py,repovault-cert.pem,migrated_apps.py,traffic_stats.py,cloudpub-identity.json} "$root/legacy_client.py" "$root/LICENSE" "$root/NOTICE" "$agent/Contents/Resources/"
cp -R "$root/vendor" "$agent/Contents/Resources/vendor"
cp "$root/native/home.artemlab.tunnel-agent.plist" "$app/Contents/Resources/"
/opt/local/bin/python3.12 - "$app" "$agent" "$src/assets/ServiceDesk-512.png" <<'PY'
from pathlib import Path
import sys,plistlib,struct
app,agent=map(Path,sys.argv[1:3])
for path,exe,ident,name in[(app,'MacServers','home.artemlab.ServiceDesk','Сервисы ArtemLab'),(agent,'TunnelAgent','home.artemlab.TunnelAgent','ArtemLab Tunnel Agent')]:
 d={'CFBundleExecutable':exe,'CFBundleIdentifier':ident,'CFBundleName':name,'CFBundleDisplayName':name,'CFBundlePackageType':'APPL','CFBundleShortVersionString':'5.1','CFBundleVersion':'11','LSMinimumSystemVersion':'10.6','NSHighResolutionCapable':False}
 if path==agent:d['LSUIElement']=True
 else:d['CFBundleIconFile']='AppIcon.icns'
 (path/'Contents/Info.plist').write_bytes(plistlib.dumps(d))
png=Path(sys.argv[3]).read_bytes();(app/'Contents/Resources/AppIcon.icns').write_bytes(b'icns'+struct.pack('>I',16+len(png))+b'ic09'+struct.pack('>I',8+len(png))+png)
PY
# A layout-only revision may reuse the exact installed agent, including its
# Keychain trust. Omit this variable whenever agent/runtime sources changed.
if [ -n "${ARTEMLAB_REUSE_AGENT:-}" ]; then
 /usr/bin/codesign -v "$ARTEMLAB_REUSE_AGENT"
 rm -rf "$agent"
 cp -R "$ARTEMLAB_REUSE_AGENT" "$agent"
else
 /usr/bin/codesign -s - --force "$agent"
fi
/usr/bin/codesign -s - --force "$app"
/usr/bin/codesign -v "$agent"
/usr/bin/codesign -v "$app"
