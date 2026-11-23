# Сервисы ArtemLab

Нативная панель для локальных приложений и резервных копий на **Mac OS X Server 10.6.8 Snow Leopard**. Приложения запускаются через системный `launchd` и продолжают работать после закрытия окна. Для внешнего доступа можно отдельно подключить туннель CloudPub.

[Скачать DMG 5.4.2](https://github.com/artemius125/artemlab-services/releases/download/v5.4.2/ArtemLab-5.4.2-SnowLeopard-x86_64.dmg) · [Установка и эксплуатация](mac-services/README.md) · [Архитектура](mac-services/DESIGN-5.1.md)

![Окно «Приложения» с состоянием процесса, графиками CPU и памяти, локальной проверкой HTTPS и сетевым трафиком](docs/screenshots/applications.png)

## Что умеет панель

| Раздел | Возможности |
| --- | --- |
| **Приложения** | Импорт проекта из папки, запуск, остановка, перезапуск и запуск при включении Mac. Состояние процесса, локальная проверка HTTP/HTTPS, ресурсы и журналы. |
| **Копии** | Расписание, отдельная папка назначения, проверка файлов и SQLite, восстановление с предварительной копией. |
| **Туннели** | Отдельный внешний адрес CloudPub на приложение, настройки доступа, автоподключение, трафик и события. Токены хранятся в системной Связке ключей. |
| **Служебные** | Состояние контроллера туннелей, сборщика ресурсов, охлаждения и планировщика копий. |

## Копии и внешний доступ

| Копии | Туннели |
| --- | --- |
| [![История резервных копий и их состояние](docs/screenshots/backups.png)](docs/screenshots/backups.png) | [![Выбранный туннель, режим доступа и график трафика](docs/screenshots/tunnels.png)](docs/screenshots/tunnels.png) |

Скриншоты сделаны в нативном AppKit на Snow Leopard с демонстрационными данными и адресами.

## Что нового в 5.4.2

- Кнопка **«−»** полностью удаляет выбранное приложение, его регистрацию, управляемые файлы, данные, известные ArtemLab копии и связанные туннели. Удаление доступно и для карточки **«Данные оставлены»**.
- В разделе **«Туннели»** той же кнопкой можно удалить один внешний адрес. Приложение и остальные туннели продолжают работать.
- Те же действия доступны из командной строки. `--delete-application LABEL` удаляет приложение с авторизацией через `sudo`, `--delete-tunnel PUBLICATION_ID` удаляет отдельный туннель.

## Установка

Откройте DMG из [релиза](https://github.com/artemius125/artemlab-services/releases/tag/v5.4.2) и запустите **«Установить Сервисы ArtemLab»**. На образе есть подписанное приложение и инструкция `Прочитайте.txt`. Установщик обновляет настроенную систему ArtemLab. Требуются **Intel Mac с OS X Server 10.6.8**, Python 3.12 из MacPorts по пути `/opt/local/bin/python3.12` и права администратора.

Для сборки DMG из исходников нужны Xcode 3.2.6 и SDK Mac OS X 10.6. Из корня репозитория:

```sh
bash mac-services/build-unified.sh /tmp/artemlab-build
/opt/local/bin/python3.12 mac-services/package-dmg.py \
  --build /tmp/artemlab-build --payload /tmp/artemlab-payload.tar.gz

# Проверьте содержимое и подпишите пакет на доверенной машине, где хранится ключ выпуска.
python3.12 tests/check_release_secrets.py --payload /tmp/artemlab-payload.tar.gz
openssl dgst -sha256 -sign "$RELEASE_SIGNING_KEY" \
  -out /tmp/artemlab-payload.sig /tmp/artemlab-payload.tar.gz

/opt/local/bin/python3.12 mac-services/package-dmg.py \
  --build /tmp/artemlab-build --payload /tmp/artemlab-payload.tar.gz \
  --signature /tmp/artemlab-payload.sig --output /tmp/ArtemLab-5.5.0-SnowLeopard-x86_64.dmg
```

Шаги для системного контроллера и Связки ключей приведены в [руководстве](mac-services/README.md#сборка-и-установка). Формат импорта описан в [примере ArtemLab.json](mac-services/examples/Новая-служба/ArtemLab.json).

## Проверки

Сборка и 148 автоматических тестов прошли на Mac OS X Server 10.6.8. Через установленный ArtemLab проверено удаление работающей и ранее снятой службы с синтетическими данными и резервными копиями. Соседние файлы сверены по SHA-256, рабочие процессы сохранили свои PID. Для проверки отдельного туннеля использованы синтетические профили и имитация ответов CloudPub.

Репозиторий также хранит [историю клиента CloudPub](native/README.md), [схему протокола](protocol-reference.proto) и [заметки по безопасности](SECURITY.md). Лицензии приложения и включённых компонентов приведены в [LICENSE](LICENSE), [NOTICE](NOTICE) и [лицензии модуля охлаждения](mac-services/cooling/COPYING).
