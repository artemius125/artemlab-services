#!/opt/local/bin/python3.12
"""Install the manual export command as the logged-in service owner (no sudo)."""
from pathlib import Path
import argparse,os,shutil,subprocess,sys

def install(home):
    home=Path(home);tools=home/'Servers/Tools';tools.mkdir(parents=True,exist_ok=True)
    policy = tools/'generic_backup.py'
    shutil.copy2(Path(__file__).resolve().parents[1]/'generic_backup.py', policy)
    policy.chmod(0o700)
    target=tools/'export-portable.py';shutil.copy2(Path(__file__).with_name('export_portable.py'),target);target.chmod(0o700)
    folder=home/'Серверы для переноса';folder.mkdir(mode=0o700,exist_ok=True)
    command=folder/'Обновить переносимую копию.command'
    command.write_text('''#!/bin/bash
/opt/local/bin/python3.12 "$HOME/Servers/Tools/export-portable.py" create
result=$?
if [ "$result" -eq 0 ]; then
  echo "Готовая копия обновлена и проверена. Можно копировать её на внешний диск."
else
  echo "Обновление не завершено. Прежняя готовая копия сохранена."
fi
read -r -p "Нажмите Enter, чтобы закрыть окно. " reply
exit "$result"
''');command.chmod(0o700)
    guide='''Рабочие приложения и папки для переноса

Рабочие папки остаются на прежних путях: их используют запущенные службы.
Voice Journal — Бортовой журнал. Task Tracker — Список дел.
Внутри Source — код, Data — данные, Config — настройки, Backups — копии, Logs — журналы.
RepoVault работает из /Shared Items/Projects/RepoVault; данные аккаунта находятся
в ~/Library/Application Support/ArtemLab/RepoVault, архив — /Shared Items/Backups/GitHub.

Для флешки используйте ~/Серверы для переноса/Готовая копия.
Там каждое приложение собрано в одну обычную папку с понятными разделами,
без символических ссылок на работающий сервер. Базы SQLite согласованы и проверены.
Откройте ~/Серверы для переноса и нажмите «Обновить переносимую копию.command»,
чтобы получить свежий снимок. Можно переносить отдельную папку приложения целиком.
Простое копирование открытой рабочей Data не заменяет такой снимок.
'''
    for p in [home/'Servers/ПРОЧИТАЙТЕ — папки и перенос.txt',*[home/'Servers'/name/'ПАПКИ И ПЕРЕНОС.txt'for name in('Voice Journal','Task Tracker')]]:
        if p.parent.exists():p.write_text(guide);p.chmod(0o600)
    return target

if __name__=='__main__':
    os.umask(0o077);parser=argparse.ArgumentParser();parser.add_argument('--create',action='store_true');args=parser.parse_args();script=install(Path.home())
    if args.create:subprocess.run([sys.executable,str(script),'create'],check=True)
    else:print('Команда обновления установлена в ~/Серверы для переноса. Снимок не изменён.')
