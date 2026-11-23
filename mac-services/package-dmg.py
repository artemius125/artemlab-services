#!/opt/local/bin/python3.12
"""Package the signed Snow Leopard build as a read-only HFS+ disk image."""

import argparse
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile
import tarfile


APP_NAME = 'Сервисы ArtemLab.app'
INSTALLER_NAME = 'Установить Сервисы ArtemLab.app'
SUPPORT_FILES = (
    'install-unified.py', 'install_state.py', 'configure-system-tunnels.py', 'isolate-installed.py',
    'service-control.py', 'service-control.sh', 'service_runtime.py', 'service_logs.py', 'service_accounts.py', 'service_access.py',
    'generic_backup.py', 'service_catalog.py', 'import_project.py',
    'backup.py', 'backup_remediation.py', 'desk_data.py', 'maintenance.py', 'metrics_service.py',
    'tunnel_readout.py', 'run-task-tls.py', 'local_journal.py',
    'portable/export_portable.py', 'cooling/COPYING', 'README.md',
)

INSTALLER_SCRIPT = '''on run
    try
        set installerPath to POSIX path of (path to me)
        set imageRoot to do shell script "/usr/bin/dirname " & quoted form of installerPath
        set supportPath to quoted form of (imageRoot & "/.artemlab")
        set verifier to "/usr/local/libexec/artemlab-install-verified"
        do shell script (verifier & " check " & supportPath)
        set accountName to do shell script "/usr/bin/id -un"
        display dialog "Обновить Сервисы ArtemLab? При переключении перезапустятся контроллер туннелей и сборщик метрик." with title "Сервисы ArtemLab" buttons {"Отмена", "Установить"} default button "Установить" cancel button "Отмена"
        set installResult to do shell script (verifier & " install " & supportPath & " " & quoted form of accountName & " --keychain-interactive") with administrator privileges
        display dialog "Обновление установлено, фоновые службы ответили на проверку." & return & return & installResult with title "Сервисы ArtemLab" buttons {"Готово"}
    on error messageText number errorNumber
        if errorNumber is not -128 then
            display dialog messageText with title "Установка Сервисов ArtemLab" buttons {"Закрыть"} default button "Закрыть" with icon stop
        end if
    end try
end run
'''

INSTRUCTIONS = '''Сервисы ArtemLab {version}
Mac OS X Server 10.6.8 Snow Leopard · Intel x86_64

Сервисы ArtemLab управляют локальными службами и резервными копиями.
CloudPub нужен для внешнего доступа по желанию.

Как обновить ArtemLab

1. Сверьте SHA-256 образа со страницей выпуска в приватном GitHub.
2. Убедитесь, что на Mac настроен доверенный проверяющий скрипт ArtemLab
   и открыт ключ этого выпуска. Первичное развёртывание описано в репозитории.
3. Закройте панель. Запустите «Установить Сервисы ArtemLab» и подтвердите
   установку. Во время обновления контроллер восстановит действующие туннели.
4. Откройте панель из «Программ».

Образ обновляет существующую установку на Mac с Python 3.12 из MacPorts.
Руководство:
https://github.com/artemius125/artemlab-services/blob/main/mac-services/README.md

Установка через доверенный скрипт из Терминала:

  sudo /usr/local/libexec/artemlab-install-verified install "/Volumes/Сервисы ArtemLab {version}/.artemlab" "$(id -un)"

'''


def run(*args):
    subprocess.run(args, check=True)


def signed_app(bundle):
    run('/usr/bin/codesign', '-v', str(bundle))
    run('/usr/bin/codesign', '-v',
        str(bundle / 'Contents/Helpers/ArtemLab Tunnel Agent.app'))


def prepare(build, archive, source):
    bundle = build / APP_NAME
    signed_app(bundle)
    with tarfile.open(archive, 'x:gz') as output:
        output.add(bundle, arcname='build/'+APP_NAME)
        for name in ('artemlab-service-status', 'artemlab-cooling'):
            output.add(build/name, arcname='build/'+name)
        for name in SUPPORT_FILES:
            output.add(source/'mac-services'/name, arcname='mac-services/'+name)


def package(build, output, archive, signature):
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
        support = staging / '.artemlab'
        support.mkdir()
        shutil.copy2(archive, support/'payload.tar.gz')
        shutil.copy2(signature, support/'payload.sha256.sig')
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
    parser.add_argument('--payload', type=Path, required=True)
    parser.add_argument('--signature', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    build = args.build.resolve(strict=True)
    if not args.output and not args.signature:
        prepare(build, args.payload.resolve(), Path(__file__).resolve().parents[1])
    elif args.output and args.signature and args.output.suffix == '.dmg':
        package(build, args.output.resolve(), args.payload.resolve(strict=True),
                args.signature.resolve(strict=True))
    else:
        parser.error('Provide both --signature and --output ending in .dmg to package.')


if __name__ == '__main__':
    main()
