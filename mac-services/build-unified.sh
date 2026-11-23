#!/bin/bash
set -euo pipefail
umask 022
src=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd "$src/.." && pwd)
mkdir -p "$1"
out=$(cd "$1" && pwd)
app="$out/Сервисы ArtemLab.app"
agent="$app/Contents/Helpers/ArtemLab Tunnel Agent.app"
if [ -e "$app" ]; then
  echo "Choose a fresh build output directory." >&2
  exit 1
fi
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" "$agent/Contents/MacOS" "$agent/Contents/Resources"
/usr/bin/clang -arch x86_64 -mmacosx-version-min=10.6 -isysroot /Developer/SDKs/MacOSX10.6.sdk -fobjc-exceptions -fstack-protector-all -Wl,-pie -Wall -framework Cocoa -framework Security "$src/event_source.m" "$src/metrics_client.m" "$src/manager.m" "$src/workspace.m" "$src/tunnels.m" "$src/status_cell.m" "$src/flow-chart.m" "$src/control_shared.m" "$src/machine_keychain.m" -o "$app/Contents/MacOS/MacServers"
/usr/bin/clang -DARTEMLAB_TUNNEL_DAEMON=1 -arch x86_64 -mmacosx-version-min=10.6 -isysroot /Developer/SDKs/MacOSX10.6.sdk -fobjc-exceptions -fstack-protector-all -Wl,-pie -Wall -framework Foundation -framework Security "$src/event_source.m" "$root/native/tunnel_service.m" "$src/control_shared.m" "$src/machine_keychain.m" -o "$agent/Contents/MacOS/TunnelAgent"
/usr/bin/clang -DARTEMLAB_TUNNEL_DAEMON=1 -arch x86_64 -mmacosx-version-min=10.6 -isysroot /Developer/SDKs/MacOSX10.6.sdk -fobjc-exceptions -fstack-protector-all -Wl,-pie -Wall -framework Foundation -framework Security "$root/native/tunnel_credentials.m" "$src/control_shared.m" "$src/machine_keychain.m" -o "$app/Contents/Helpers/TunnelCredentials"
/usr/bin/clang -arch x86_64 -mmacosx-version-min=10.6 -isysroot /Developer/SDKs/MacOSX10.6.sdk -fobjc-exceptions -fstack-protector-all -Wl,-pie -Wall -framework Foundation -framework Security "$root/native/keychain_upgrade.m" "$src/control_shared.m" "$src/machine_keychain.m" -DARTEMLAB_TUNNEL_DAEMON=1 -o "$app/Contents/Helpers/KeychainUpgrade"
/usr/bin/clang -arch x86_64 -mmacosx-version-min=10.6 -isysroot /Developer/SDKs/MacOSX10.6.sdk -fstack-protector-all -Wl,-pie -Wall -framework Foundation "$src/service-status.m" -o "$out/artemlab-service-status"
"$src/cooling/build.sh" "$out/artemlab-cooling"
/usr/bin/codesign -s - --force "$app/Contents/Helpers/TunnelCredentials"
/usr/bin/codesign -s - --force "$app/Contents/Helpers/KeychainUpgrade"
cp "$src/remove_publication.py" "$root/legacy_client.py" "$app/Contents/Resources/"
/usr/bin/rsync -rlt --exclude='__pycache__' --exclude='*.pyc' --exclude='*.pyo' \
  --exclude='.DS_Store' "$root/vendor/" "$app/Contents/Resources/vendor/"
cp "$root/native/"{gui_worker.py,repovault_bridge.py,repovault-cert.pem,migrated_apps.py,traffic_stats.py} "$root/LICENSE" "$root/NOTICE" "$agent/Contents/Resources/"
ln -s ../../../../Resources/legacy_client.py "$agent/Contents/Resources/legacy_client.py"
ln -s ../../../../Resources/vendor "$agent/Contents/Resources/vendor"

/opt/local/bin/python3.12 - "$app" "$agent" "$src/assets/ServiceDesk-512.png" <<'PY'
from pathlib import Path
import sys,plistlib,struct
app,agent=map(Path,sys.argv[1:3])
for path,exe,ident,name in[(app,'MacServers','home.artemlab.ServiceDesk','Сервисы ArtemLab'),(agent,'TunnelAgent','home.artemlab.TunnelAgent','ArtemLab Tunnel Agent')]:
 d={'CFBundleExecutable':exe,'CFBundleIdentifier':ident,'CFBundleName':name,'CFBundleDisplayName':name,'CFBundlePackageType':'APPL','CFBundleShortVersionString':'5.4','CFBundleVersion':'15','LSMinimumSystemVersion':'10.6','NSHighResolutionCapable':False}
 if path==agent:d['LSUIElement']=True
 else:d.update(CFBundleIconFile='AppIcon.icns',CFBundleShortVersionString='5.6.0',CFBundleVersion='19')
 (path/'Contents/Info.plist').write_bytes(plistlib.dumps(d))
png=Path(sys.argv[3]).read_bytes();(app/'Contents/Resources/AppIcon.icns').write_bytes(b'icns'+struct.pack('>I',16+len(png))+b'ic09'+struct.pack('>I',8+len(png))+png)
PY
# Source archives can be unpacked under umask 077 on the build host.
# Resources are public application files and must be readable by launchd's user.
find "$app" -type f -exec chmod a+r {} \;
/usr/bin/codesign -s - --force "$agent"
/usr/bin/codesign -s - --force "$app"
/usr/bin/codesign -v "$agent"
/usr/bin/codesign -v "$app"
