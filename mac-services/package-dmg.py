#!/opt/local/bin/python3.12
"""Package the signed Snow Leopard build as a read-only HFS+ disk image."""

import argparse
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile


APP_NAME = 'Сервисы ArtemLab.app'
INSTALLER_NAME = 'Установить Сервисы ArtemLab.app'
SUPPORT_FILES = (
    'install-unified.py', 'configure-system-tunnels.py',
    'service-control.py', 'service-control.sh', 'service_runtime.py',
    'generic_backup.py', 'service_catalog.py', 'import_project.py',
    'backup.py', 'desk_data.py', 'maintenance.py', 'metrics_service.py',
    'tunnel_readout.py', 'run-task-tls.py', 'local_journal.py',
    'portable/export_portable.py', 'cooling/COPYING', 'README.md',
)

INSTALLER_SCRIPT = '''on run
    try
        set installerPath to POSIX path of (path to me)
        set imageRoot to do shell script "/usr/bin/dirname " & quoted form of installerPath
        set helper to imageRoot & "/.artemlab/install.sh"
        set helperCommand to "/bin/bash " & quoted form of helper
        do shell script (helperCommand & " --check")
        set accountName to do shell script "/usr/bin/id -un"
        display dialog "Обновить Сервисы ArtemLab? Установщик сохранит прежнюю сборку для отката." with title "Сервисы ArtemLab" buttons {"Отмена", "Установить"} default button "Установить" cancel button "Отмена" with icon note
        set installResult to do shell script (helperCommand & " --install " & quoted form of accountName) with administrator privileges
        display dialog "Обновление установлено. Для запуска новой версии и настройки Связки ключей откройте инструкцию на диске." & return & return & installResult with title "Сервисы ArtemLab" buttons {"Готово", "Открыть инструкцию"} default button "Открыть инструкцию"
        if button returned of result is "Открыть инструкцию" then
            do shell script "/usr/bin/open " & quoted form of (imageRoot & "/Прочитайте.txt")
        end if
    on error messageText number errorNumber
        if errorNumber is not -128 then
            display dialog messageText with title "Установка Сервисов ArtemLab" buttons {"Закрыть"} default button "Закрыть" with icon stop
        end if
    end try
end run
'''

INSTALL_HELPER = '''#!/bin/bash
set -eu

support=$(cd -P -- "$(/usr/bin/dirname "$0")" && pwd)
python=/opt/local/bin/python3.12

case "${1:-}" in
    --check)
        if [ ! -x "$python" ]; then
            /bin/echo "Требуется Python 3.12 из MacPorts ($python)." >&2
            exit 1
        fi
        if [ ! -d "$HOME/Servers/Tools" ] ||
           [ ! -f "/Library/Application Support/ArtemLab/Installation.plist" ]; then
            /bin/echo "Этот установщик обновляет настроенную систему ArtemLab. См. инструкцию на диске." >&2
            exit 1
        fi
        /usr/bin/codesign -v "$support/build/Сервисы ArtemLab.app"
        ;;
    --install)
        [ "$#" -eq 2 ] && [ "$(/usr/bin/id -u)" -eq 0 ] || exit 77
        exec "$python" -I -B "$support/mac-services/install-unified.py" \
            --source "$support" --build "$support/build" --user "$2"
        ;;
    *) exit 64 ;;
esac
'''

INSTRUCTIONS = '''Сервисы ArtemLab {version}
Mac OS X Server 10.6.8 Snow Leopard · Intel x86_64

Сервисы ArtemLab управляют локальными службами и резервными копиями.
CloudPub нужен для внешнего доступа по желанию.

Как обновить ArtemLab

1. Убедитесь, что Python 3.12 из MacPorts доступен по пути
   /opt/local/bin/python3.12.
2. Закройте окно «Сервисы ArtemLab». Приложения продолжат работать.
3. На этом диске откройте «Установить Сервисы ArtemLab» и подтвердите
   установку паролем администратора. Установщик обновит панель и
   системные помощники. Путь к откату появится после установки.
4. В руководстве ниже откройте «Сборка и установка», чтобы обновить
   разрешения системной Связки ключей и проверить фоновые компоненты
   перед их перезапуском. Затем откройте панель из «Программ».

Установщик рассчитан на Mac с настроенной системой ArtemLab.
Руководство:
https://github.com/artemius125/artemlab-services/blob/main/mac-services/README.md

Для обслуживания из Терминала

  sudo -H /bin/bash "/Volumes/Сервисы ArtemLab {version}/.artemlab/install.sh" --install "$(id -un)"
'''


def run(*args):
    subprocess.run(args, check=True)


def signed_app(bundle):
    run('/usr/bin/codesign', '-v', str(bundle))
    run('/usr/bin/codesign', '-v',
        str(bundle / 'Contents/Helpers/ArtemLab Tunnel Agent.app'))


def package(build, output, source):
    bundle = build / APP_NAME
    signed_app(bundle)
    info = plistlib.loads((bundle / 'Contents/Info.plist').read_bytes())
    if info['CFBundleIdentifier'] != 'home.artemlab.ServiceDesk':
        raise ValueError('Expected an ArtemLab Services build')
    version = info['CFBundleShortVersionString']
    volume = f'Сервисы ArtemLab {version}'

    with tempfile.TemporaryDirectory(prefix='artemlab-dmg-') as folder:
        staging = Path(folder) / 'volume'
        staging.mkdir()
        run('/usr/bin/ditto', str(bundle), str(staging / APP_NAME))
        support = staging / '.artemlab'
        binaries = support / 'build'
        binaries.mkdir(parents=True)
        (binaries / APP_NAME).symlink_to(Path('../..') / APP_NAME)
        for name in ('artemlab-service-status', 'artemlab-cooling'):
            shutil.copy2(build / name, binaries / name)

        for name in SUPPORT_FILES:
            relpath = Path('mac-services') / name
            target = support / relpath
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / relpath, target)
        for name in ('LICENSE', 'NOTICE'):
            shutil.copy2(source / name, support / name)
        (support / 'install.sh').write_text(INSTALL_HELPER, encoding='utf-8')
        (staging / 'Прочитайте.txt').write_text(
            INSTRUCTIONS.format(version=version), encoding='utf-8')

        script = Path(folder) / 'installer.applescript'
        script.write_text(INSTALLER_SCRIPT, encoding='utf-8')
        installer = staging / INSTALLER_NAME
        run('/usr/bin/osacompile', '-o', str(installer), str(script))
        contents = installer / 'Contents'
        metadata = contents / 'Info.plist'
        installer_info = plistlib.loads(metadata.read_bytes())
        installer_info.update(
            CFBundleIdentifier='home.artemlab.ServiceDesk.Installer',
            CFBundleName='Установить Сервисы ArtemLab',
            CFBundleDisplayName='Установить Сервисы ArtemLab',
            CFBundleIconFile='AppIcon.icns',
            CFBundleShortVersionString=version,
        )
        metadata.write_bytes(plistlib.dumps(installer_info))
        shutil.copy2(bundle / 'Contents/Resources/AppIcon.icns',
                     contents / 'Resources/AppIcon.icns')
        run('/usr/bin/codesign', '-s', '-', '--force', str(installer))
        run('/usr/bin/codesign', '-v', str(installer))

        run('/usr/bin/hdiutil', 'create', '-srcfolder', str(staging),
            '-volname', volume, '-fs', 'HFS+', '-format', 'UDZO', str(output))
    run('/usr/bin/hdiutil', 'verify', str(output))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.suffix != '.dmg':
        parser.error('--output must end in .dmg')
    package(args.build.resolve(strict=True), args.output.resolve(),
            Path(__file__).resolve().parents[1])


if __name__ == '__main__':
    main()
