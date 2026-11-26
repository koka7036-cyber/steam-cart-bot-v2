# Steam Card Bot v2

Приватный Telegram-бот для обработки заказов на наборы карточек Steam.

Текущие функции и планы, сопоставленные с похожими решениями: [`docs/REFERENCE_FEATURES.md`](docs/REFERENCE_FEATURES.md).

В Telegram-панели есть read-only раздел поставщиков (`/suppliers`). LittleFox использует `LITTLEFOX_API_KEY`; G-Engine использует `GENGINE_API_KEY`. Задавай ключи только в защищённом окружении Windows; `run_bot.ps1` передаёт их процессу бота. Экран читает баланс и каталоги, но не создаёт заказы и не списывает средства. Доступ к G-Engine требует разрешённого API-ключа и IP из белого списка. Preflight показывает только факт наличия ключа, не его значение.

Если ASF недоступен, Steam Guard может получить код из локального maFile по `STEAM_MAFILE_PATH`. Перед использованием бот сверяет логин и SteamID maFile с выбранным Steam-аккаунтом. Сам maFile остаётся локальным и должен храниться вне Git; пароль задаётся отдельно только через защищённое окружение.

**Переход с ASF:** ASF является временным compatibility/fallback-слоем и не является целевой архитектурой. План полного отказа от него, критерии и порядок миграции зафиксированы в [`docs/ROADMAP.md`](docs/ROADMAP.md). Не добавляй ASF-конфиги, maFile, cookies, пароли или токены в Git и не включай их в updater manifest.

Для новой установки до первого запуска задайте `TG_ADMIN_ID` — положительный Telegram user ID владельца. Только этот пользователь, открывший личный чат с ботом, сможет назначить себя администратором в новой базе. Первый `/start` от другого пользователя или из группы не выдаёт права. В уже настроенной базе сохранённый положительный `admin_id` продолжает использоваться; некорректный ID блокирует доступ к базе до ручного исправления.

## Режим безопасной эксплуатации

Внешние соединения и операции разрешаются только при явно заданном `CARD_BOT_MODE=production`. Для контролируемой проверки явно установи `CARD_BOT_MODE=test`. Если переменная отсутствует или содержит любое другое значение, включается fail-closed профиль `safe`: он блокирует те же действия, что и `test`, но сигнализирует о необходимости исправить настройку. В `test` и `safe` сам `bot.py` прекращает запуск до создания Telegram-клиента; Steam-аутентификация, запрос инвентаря, создание Steam offer и команды ASF заблокированы; FunPay API session и все связанные watcher/сообщения/поднятия лотов заблокированы; Playerok SDK не создаёт account/listener и не подключается к сервису. Диагностические Python-модули и локальный `offline_recovery.py` остаются доступны. Попытки блокировки записываются без значений настроек и секретов.

`start.bat`, прямой `update_bot.ps1` и `repair_updater.bat` также требуют точный production-профиль до GitHub access или изменения deployment-файлов. Это исключает обход сетевой блокировки запуском updater напрямую.

В `safe`/`test` режиме `start.bat` не запускает новый ASF-процесс. Если ASF уже запущен, launcher оставляет его работать без изменений и выводит предупреждение; автоматически останавливать ASF он не будет. Только точный `CARD_BOT_MODE=production` разрешает launcher-у запускать ASF, и только если такой процесс ещё не работает. Ошибка проверки процессов блокирует запуск ASF. Финальная проверка и запуск сериализованы именованным mutex, поэтому два экземпляра launcher не должны одновременно запустить ASF.

При регистрации задачи автозапуска Планировщик Windows может повторить неудачный запуск до трёх раз с интервалом в одну минуту. Второй экземпляр задачи пропускается.

`safe` и `test` — offline-профили приложения, а не работающий Telegram-интерфейс: в них нельзя принимать Telegram updates или использовать живой FunPay watcher. Установка зависимостей — отдельное исключение из этой сетевой изоляции: `setup_windows.ps1` запускается пользователем вручную из PowerShell, а `configure_playerok.bat` вручную запускает `configure_playerok.ps1` и перед установкой требует явный ответ `YES`. Эти установщики не запускаются из `start.bat`, `run_bot.ps1`, updater или recovery; updater только переносит их файлы. Установка через `pip` может обращаться к настроенному Python package index (обычно PyPI) независимо от `CARD_BOT_MODE`. Не запускай установщики, если требуется запрет любых внешних соединений. Проверяй поведение приложения изолированными тестами с mock transport. Не используй реальные заказы для проверки и не считай safe/test заменой отдельному тестовому Telegram-боту, runtime-каталогу и mock-аккаунтам. Для production явно задай точное значение `production` только после отдельной проверки конфигурации.

Updater содержит манифест runtime-модулей и проверяет полноту архива до копирования. Runtime JSON, WAL, кэш и журналы в манифест не входят. Перед установкой updater сопоставляет локальные файлы с подтверждённым baseline и прекращает работу, если baseline отсутствует/не совпадает или обнаружены локальные изменения. В этом случае изменения сохраняются и требуют отдельного ручного рассмотрения. Не используй запуск `start.bat` как способ обойти ошибку updater: при его ошибке запуск бота прекращается.

## Автозапуск Windows 11 через Telegram

В административном меню **«⚙️ Настройки»** есть переключатель **«Автозапуск Windows: ВКЛ/ВЫКЛ»**. Он управляет единственной задачей Планировщика заданий `CardBot - AutoStart`, а не значением реестра. Состояние читается из Планировщика; команда переключения разрешена только владельцу бота.

При включении задача запускает `start.bat` из папки бота после входа текущего пользователя Windows. Скрипт запуска сначала проверяет обновления, запускает ASF при необходимости и удерживает перезапуск бота. При выключении задача отключается, но уже запущенный бот продолжает работать до штатной остановки; переключатель отвечает только за автоматический запуск при следующем входе в Windows. Это предотвращает остановку текущего Telegram-сеанса командой, которую он сам обрабатывает.

Для работы переключателя `start.bat` и `toggle_autostart_task.ps1` должны находиться в папке бота. Отдельный установщик `install_autostart.ps1` также регистрирует запуск из своей папки. Обновление через `update_bot.ps1` переносит оба вспомогательных скрипта из `main`; изменения должны попасть в `main`, прежде чем штатный updater сможет их забрать.

**Важно:** задача запускается после входа пользователя в Windows, а не на экране входа до авторизации. Компьютер должен оставаться включённым и не уходить в сон, если нужна непрерывная работа.

## Сверка неопределённых Steam-выдач

Администратор может открыть read-only список командой `/fpuncertain` или кнопкой **«⚠️ Сверка Steam»**. Для решения сначала проверьте реальную историю Steam и совпадение заказа, покупателя и получателя.

- Успех: `/fpdeliveryresolve <ключ> success <offer_id> <buyer_id> <steam_recipient_id>`
- Подтверждённый неуспех: `/fpdeliveryresolve <ключ> failed <offer_id|-> <buyer_id> <steam_recipient_id> <причина>`

После команды требуется отдельное подтверждение в личном чате администратора. Успех требует проверенный offer ID. При неуспехе резерв остаётся удержанным: команда не возвращает карточки на склад и не запускает повторную отправку. Старые команды `/fpofferresolve` и `/fprelease` отключены. Решения и их hash-chain журнал сохраняются вместе с заказом атомарно; повреждение истории блокирует операции с ledger.

### Освобождение резерва после ручной проверки Steam

Только для заказа в состоянии `delivery_failed_review` администратор может вручную сверить полный список asset ID с доступным Steam-инвентарём и выполнить `/fpassetsrelease <ключ> release <asset_id,asset_id,...> <основание>`. Операция доступна только владельцу в личном чате и требует второго подтверждения. Не включайте актив, пока вручную не проверили, что он находится в доступном инвентаре и не остаётся в отправленном предложении. Старый локальный кэш не является доказательством возврата.

Ledger и кэш изменяются через write-ahead журнал `asset_release_transactions.json`: после сбоя незавершённое намерение повторно применяется под общей блокировкой до чтения или изменения runtime-данных. Повреждённый или неоднозначный журнал блокирует операции; новый статус `delivery_failed_assets_released` не допускает повторной выдачи.

Для read-only диагностики WAL используй `/fpwaldia` в личном чате администратора. Только состояние, которое подтверждается WAL и контрольными суммами файлов, можно восстановить отдельным подтверждением в интерфейсе. Решение пишется в hash-chain `asset_release_recovery_audit.json` до применения изменений; при ошибке аудита recovery не выполняется. При расхождениях команда не исправляет и не переписывает WAL — требуется ручная проверка файлов и резервной копии.

Формат WAL v3 атомарно сохраняет в записи завершения transaction ID, время, версию формата, итоговый SHA-256 и размер каждого изменённого файла. По каждому файлу хранится контрольная точка последней WAL-транзакции, которая именно этот файл изменила; транзакция над другим файлом не обновляет и не «подтверждает» эту контрольную точку. Штатные записи ledger и inventory cache идут через WAL, а резервирование и снятие FunPay-резерва фиксируются как единые транзакции ledger/cache. Поэтому сбой между заменами файлов оставляет WAL intent для повторного recovery. Изменение вне WAL отображается как расхождение с контрольной точкой, а не как доказанное повреждение. WAL v1/v2 читаются обратно совместимо; для завершённых записей без checksum отчёт явно указывает, что историческая проверка невозможна.

Voucher reservations хранятся в `vouchers.json`, который входит в набор целевых файлов существующего WAL v3. Все штатные изменения voucher DB и первичная инициализация проходят через ту же межпроцессную блокировку, pending-журнал и SHA-256 checkpoints. При выборе Steam-активов voucher reservations учитываются наряду с FunPay reservations; это важно, потому что кэш может содержать актив до завершения Steam-вызова. Восстановление после сбоя сохраняет исходный статус `sending` как неопределённый для последующей startup-процедуры и не выполняет повторную отправку.

### Офлайн-диагностика и аварийная процедура

`offline_recovery.py` запускается вручную из PowerShell; он не импортирует `bot.py`, не вызывает Steam/FunPay/Telegram и не имеет команд для исправления runtime-файлов. Перед проверкой штатно остановите работающий экземпляр бота и убедитесь, что к каталогу не пишет другой процесс. Инструмент дополнительно использует общий `.steam-cart-bot.lock` и отдельную блокировку экземпляра. При первом запуске может появиться постоянный файл блокировки; JSON-файлы runtime не изменяются командами `diagnose`, `report` и `verify`.

Пример для PowerShell (путь `C:\CardBot` замените на фактический каталог):

```powershell
Set-Location C:\CardBot
$Python = ".\.venv312\Scripts\python.exe"
$Data = "C:\CardBot"
$BackupRoot = Join-Path $env:USERPROFILE "Desktop\SteamBotRecovery"
New-Item -ItemType Directory -Force -Path $BackupRoot | Out-Null
$EvidenceDirectory = Join-Path $BackupRoot "incident-evidence"
New-Item -ItemType Directory -Force -Path $EvidenceDirectory | Out-Null

# Read-only summary; exit code 2 means findings require attention.
& $Python .\offline_recovery.py diagnose --data-dir $Data

# Detailed JSON report; this writes only the explicitly selected report file.
& $Python .\offline_recovery.py report --data-dir $Data |
    Set-Content -Encoding UTF8 (Join-Path $BackupRoot "diagnosis.json")

# Snapshot every known data file (including missing-file markers) and verify it.
$BackupResult = & $Python .\offline_recovery.py backup `
    --data-dir $Data --destination $BackupRoot | ConvertFrom-Json
$EvidenceBackup = $BackupResult.backup_directory
& $Python .\offline_recovery.py verify --backup-dir $EvidenceBackup
```

Сохраните вывод и полный backup до любых ручных действий. В отчёте сверяются WAL и ожидаемые SHA-256, FunPay ledger, voucher-резервы, inventory cache, lifecycle, reconciliation/release audit и transaction ID между связанными записями. `verify` проверяет manifest, состав копии, размеры и контрольные суммы, а затем read-only диагностирует внутреннюю согласованность snapshot. Статус `internally_consistent` не доказывает, что копия самая новая или не откатывает более поздние изменения. Код завершения `2` означает, что копию нельзя считать кандидатом для восстановления. Backup не перезаписывает существующую папку; при прерывании неполная папка остаётся для последующей диагностики.

При несовпадении checksum для завершённой WAL-транзакции офлайн-отчёт показывает затронутый файл и transaction ID. Это означает, что файл изменился после последней WAL-контрольной точки; изменение может быть результатом более поздней операции вне WAL и требует ручного сопоставления с журналами и проверенной копией. Старые завершённые WAL без checksum помечаются как непроверяемые, а не как повреждённые.

Если уровень риска `CRITICAL`/`HIGH`, WAL неоднозначен, backup не проходит `verify` или контрольные transaction ID расходятся: не запускайте бота и не редактируйте JSON/контрольные суммы. Сохраните оригинал и все копии неизменными и передайте отчёт специалисту. Этот инструмент не восстанавливает неоднозначные данные автоматически и не освобождает резервы. Возврат к штатной работе допускается только после отдельного решения по полной проверенной копии и ручного подтверждения согласованности ledger, резервов и Steam-инвентаря.

#### Ручное восстановление `vouchers.json` после checksum mismatch

Автоматической команды восстановления намеренно нет: встроенная проверка может подтвердить целостность manifest, внутреннюю согласованность snapshot и то, что файл совпадает с известной WAL-контрольной точкой, но не может самостоятельно доказать происхождение backup или отсутствие более поздних внешних изменений. Не восстанавливайте отдельный старый `vouchers.json` по одному лишь успешному `verify`.

1. Остановите бот штатно. Убедитесь, что ни один процесс не пишет в runtime-каталог. Не удаляйте и не редактируйте файлы.
2. Сохраните текущий `diagnose` и `report` вне runtime-каталога. Создайте backup текущего состояния, даже если `vouchers.json` повреждён: это сохранит доказательства инцидента. Отдельно скопируйте повреждённый `vouchers.json` в каталог расследования и запишите SHA-256 этой копии.
3. Выберите backup, созданный до обнаружения повреждения, из доверенного места. Проверьте каждый подходящий backup:

   ```powershell
   $Backup = "C:\Path\To\PreviouslyVerifiedBackup"
   $Check = & $Python .\offline_recovery.py verify --backup-dir $Backup |
       ConvertFrom-Json
   if ($LASTEXITCODE -ne 0 -or -not $Check.valid -or
       $Check.recovery_assessment.status -ne "internally_consistent") {
       throw "Backup is not a verified, internally consistent recovery candidate."
   }
   ```

   `valid` означает только целостность копии относительно её manifest. Для дальнейшей ручной оценки также требуется `recovery_assessment.status` равный `internally_consistent`. Отказы по отсутствующим файлам, checksum mismatch, неизвестному/неоднозначному WAL, противоречивым резервам или несогласованному кэшу запрещают использование этого backup.

4. Снова выполните `diagnose` для текущего runtime. Продолжайте только если единственное расхождение WAL — `vouchers.json`, все остальные файлы в `wal.files` имеют состояние `verified`, а в findings нет других `CRITICAL`/`HIGH` проблем. Из WAL-отчёта возьмите ожидаемые SHA-256 и размер `vouchers.json`.
5. Сравните manifest кандидата со всеми текущими известными runtime-файлами **кроме** `vouchers.json`: файлы должны иметь одинаковое наличие, размер и SHA-256. Сюда входят WAL, `funpay_orders.json`, `inventory_cache.json`, маркеры и `asset_release_recovery_audit.json`. Если файл из кандидата отсутствует в runtime, присутствует только в одном из них или отличается — остановитесь. Из manifest кандидата SHA-256 и размер `vouchers.json` должны в точности совпадать с ожидаемыми значениями `vouchers.json` из текущего WAL. Не подменяйте это сравнением с повреждённым текущим файлом.
   Следующий пример делает эти сравнения; остановитесь при любой ошибке:

   ```powershell
   $Live = & $Python .\offline_recovery.py diagnose --data-dir $Data |
       ConvertFrom-Json
   if ($LASTEXITCODE -ne 0 -or $Live.wal.status -ne "integrity_mismatch") {
       throw "Live WAL state is not the expected voucher-only checksum mismatch."
   }
   $OtherBlocking = @($Live.findings | Where-Object {
       $_.file -ne "vouchers.json" -and $_.risk -in @("CRITICAL", "HIGH")
   })
   $OtherWalMismatch = @($Live.wal.files | Where-Object {
       $_.name -ne "vouchers.json" -and $_.state -ne "verified"
   })
   if ($OtherBlocking.Count -gt 0 -or $OtherWalMismatch.Count -gt 0) {
       throw "Other high-risk findings or WAL mismatches exist."
   }

   $Manifest = Get-Content -LiteralPath (Join-Path $Backup "manifest.json") -Raw |
       ConvertFrom-Json
   $ExpectedVoucher = $Live.wal.files | Where-Object { $_.name -eq "vouchers.json" }
   $BackupVoucher = $Manifest.files | Where-Object { $_.file -eq "vouchers.json" }
   if (-not $ExpectedVoucher -or -not $BackupVoucher -or
       $BackupVoucher.sha256 -ne $ExpectedVoucher.sha256 -or
       $BackupVoucher.size_bytes -ne $ExpectedVoucher.size_bytes) {
       throw "Backup voucher file does not match the current WAL checkpoint."
   }

   $OtherFiles = @(
       "asset_release_transactions.json", "asset_release_recovery_audit.json",
       "funpay_orders.json", ".funpay_orders.json.initialized",
       ".vouchers.json.initialized", "inventory_cache.json"
   )
   foreach ($Name in $OtherFiles) {
       $Entry = $Manifest.files | Where-Object { $_.file -eq $Name }
       $CurrentPath = Join-Path $Data $Name
       $ExistsNow = Test-Path -LiteralPath $CurrentPath -PathType Leaf
       if (-not $Entry -or $Entry.present -ne $ExistsNow) {
           throw "Presence mismatch for $Name."
       }
       if ($ExistsNow) {
           $CurrentHash = (Get-FileHash -LiteralPath $CurrentPath -Algorithm SHA256).Hash.ToLowerInvariant()
           $CurrentSize = (Get-Item -LiteralPath $CurrentPath).Length
           if ($CurrentHash -ne $Entry.sha256 -or $CurrentSize -ne $Entry.size_bytes) {
               throw "Current file differs from candidate backup: $Name."
           }
       }
   }
   ```

6. Только после успешных проверок сохраните повреждённый оригинал вне runtime и ещё раз сверьте хэш его сохранённой копии. Подготовьте staging-файл в runtime-каталоге, проверьте его размер и SHA-256 по текущей WAL-контрольной точке, затем атомарно замените только `vouchers.json`:

   ```powershell
   $Target = Join-Path $Data "vouchers.json"
   $Stamp = Get-Date -Format "yyyyMMdd-HHmmss-fff"
   $DamagedEvidence = Join-Path $EvidenceDirectory "vouchers.json.damaged.$Stamp"
   $Stage = Join-Path $Data ".vouchers.json.restore.$Stamp.tmp"
   if ((Test-Path -LiteralPath $DamagedEvidence) -or
       (Test-Path -LiteralPath $Stage)) {
       throw "Evidence or staging path already exists; choose a new timestamp."
   }
   Copy-Item -LiteralPath $Target -Destination $DamagedEvidence
   $DamagedHash = (Get-FileHash -LiteralPath $Target -Algorithm SHA256).Hash
   if ((Get-FileHash -LiteralPath $DamagedEvidence -Algorithm SHA256).Hash -ne $DamagedHash) {
       throw "Could not preserve the damaged original."
   }

   Copy-Item -LiteralPath (Join-Path $Backup "vouchers.json") -Destination $Stage
   if ((Get-Item -LiteralPath $Stage).Length -ne $ExpectedVoucher.size_bytes -or
       (Get-FileHash -LiteralPath $Stage -Algorithm SHA256).Hash.ToLowerInvariant() -ne $ExpectedVoucher.sha256) {
       throw "Staged voucher file does not match the WAL checkpoint."
   }
   [System.IO.File]::Replace($Stage, $Target, $null)
   ```

   Если PowerShell не поддерживает атомарную замену на данном файловом томе, не используйте `Copy-Item` поверх оригинала: остановитесь и передайте восстановление специалисту. WAL, ledger, кэш и журналы не редактируйте.

7. До запуска бота повторите `diagnose` и `report`. Требуются WAL `completed`, все его целевые файлы `verified` и отсутствие связанных критических/высоких расхождений. Иначе оставьте бота остановленным и сохраните обе копии для расследования. Не пытайтесь «исправить» WAL пересчётом контрольных сумм.

Manifest хранит хэши файлов, но сам по себе не является цифровой подписью и не доказывает, кто создал копию. Доверяйте только backup из установленного вами защищённого источника. Если не удаётся подтвердить равенство остальных файлов текущему runtime, совпадение voucher-файла с текущей WAL-контрольной точкой и согласованность резервов — восстановление неоднозначно и запрещено; не выбирайте «самую похожую» или просто самую свежую копию наугад.

## Защита общего runtime-хранилища

Все процессы бота, которым нужна одна база, должны использовать один и тот же `CARDBOT_DATA_DIR`. Изменения ledger заказов, voucher-резервов, кэша склада и связанных JSON-файлов сериализуются постоянным lock-файлом `.steam-cart-bot.lock` в этом каталоге. Блокировка учитывает потоки и процессы Windows, освобождается ОС при завершении процесса и по умолчанию ожидает не более 15 секунд; таймаут блокирует операцию. Не удаляй lock-файл, пока бот использует каталог данных.

## Миграция сохранённого администратора

Старая корректная база с положительным `admin_id` сохраняет доступ, даже если `TG_ADMIN_ID` ещё не задан. Новая база без администратора не назначает его автоматически: владелец должен заранее задать `TG_ADMIN_ID` и открыть личный чат. База с некорректным `admin_id`, повреждённым JSON или несовпадением сохранённого ID и `TG_ADMIN_ID` требует ручного вмешательства; не исправляй её назначением первого пользователя или заменой ID наугад.

Для старой базы с уже сохранённым владельцем можно выполнить явную миграцию. Команда проверяет положительный `TG_ADMIN_ID`, требует точного совпадения с сохранённым владельцем, делает отдельную backup-копию до записи и через общий lock/WAL добавляет маркер миграции. Она **не меняет и не назначает** администратора. Укажи каталог runtime-данных и отдельный каталог для backup:

```powershell
$env:TG_ADMIN_ID = "<проверенный Telegram user ID>"
py -3.11 .\admin_migration.py --data-dir "C:\CardBot\data" --backup-dir "D:\CardBot-backups"
```

Храни backup вне runtime-каталога и на защищённом носителе. Манифест содержит хэши файлов, но не является цифровой подписью. При `FAIL`, несовпадении ID, повреждённой базе/WAL, невозможности создать backup или ошибке WAL не редактируй базу вручную и не запускай бота: сохрани оригинал и backup, затем проведи ручную сверку. Повторный запуск уже завершённой миграции является no-op. Если `admin_id` отсутствует или некорректен, требуется подтверждение владельца по доверенному внешнему каналу и отдельная ручная процедура; мигратор не может безопасно вывести личность владельца.

## Production Preflight

Preflight запускается отдельно от бота, не импортирует Telegram/Steam/marketplace SDK, не делает сетевых запросов и не меняет runtime-файлы. Он проверяет Python 3.11+, обязательные файлы и зависимости, режим и наличие настроек без вывода секретов, конфигурации, согласованность сохранённого `admin_id`, доступность каталогов, WAL/известные JSON и число незавершённых выдач. Для глубокой read-only диагностики требуется уже существующий непустой `.steam-cart-bot.lock`; если его нет, Preflight сообщает `WARN` и пропускает диагностику, не создавая файл. Проверка не доказывает актуальность Steam-сессии, работоспособность внешних API или право на продажу.

Запускай из корня проекта, всегда указывая точный runtime-каталог и предполагаемый профиль:

```powershell
py -3.11 .\production_preflight.py --project-root . --data-dir "C:\CardBot\data" --profile test
```

Для `production` сначала отдельно проверь конфигурацию и предполагаемые операции; сам Preflight ничего не включает:

```powershell
py -3.11 .\production_preflight.py --project-root . --data-dir "C:\CardBot\data" --profile production
```

На Windows `.\run_bot.ps1 -PreflightOnly` проверяет production-профиль с окружением штатного лаунчера и каталогом из `CARDBOT_DATA_DIR` (по умолчанию рядом с ботом). Команда возвращает код preflight и завершает работу до запуска бота. Лаунчер сначала использует `TG_ADMIN_ID` из текущего окружения и, если его там нет, из настроек пользователя Windows. Режим `CARD_BOT_MODE` должен быть задан в окружении процесса. Используйте её при остановленном экземпляре.


Каждая запись отчёта содержит `check`, `status`, `observed`, `why`, `fix` и `manual_intervention`. `PASS` означает только успешность данной локальной проверки; `WARN` требует внимания, `FAIL` запрещает безопасное продолжение до устранения причины. При `FAIL` не запускай бота и не выполняй автоматическое восстановление. Исправь причину вручную, сохранив оригиналы, затем запусти Preflight повторно. Незавершённые выдачи требуют отдельной сверки в Steam; Preflight не повторяет их автоматически и не освобождает активы. Пример безопасного фрагмента отчёта:

```json
{
  "profile": "test",
  "overall_status": "WARN",
  "checks": [
    {
      "check": "operation_mode",
      "status": "PASS",
      "observed": "Настроенный профиль соответствует выбранному: test.",
      "why": "Внешние действия разрешает только точное значение production; ошибка конфигурации fail-closed.",
      "fix": "Явно задать CARD_BOT_MODE=test только после проверки целевого окружения.",
      "manual_intervention": false
    }
  ]
}
```

Результат `PASS` не означает готовность к коммерческой эксплуатации. Перед любыми реальными продажами необходимы отдельное тестовое развёртывание, сверка конфигурации и прав, контролируемая проверка интеграций на тестовых аккаунтах и согласованный план восстановления.

## Обновление и тестирование

`update_bot.ps1` получает код только из `main` и перед изменениями создаёт резервные копии. Runtime-файлы (`vouchers.json`, `inventory_cache.json`, `inventory_cache_*.json`, `steam_accounts.json`, `steam_sessions/`, `steam_session.json`, `funpay_config.json`, журнал заказов, логи и резервные копии) не должны попадать в GitHub. Проверяй работу только в отдельной тестовой среде с mock-аккаунтами и без реальных продаж; не запускай второй экземпляр вручную.

Склад каждого выбранного Steam-аккаунта хранится отдельно и содержит привязку к account ID и SteamID. Старый непривязанный `inventory_cache.json` не переносится автоматически: после проверки аккаунта обнови его склад. При выборе аккаунта старые резервы без привязки закрепляются за `cisternamnesty` только после получения SteamID этого бота из ASF; если ASF не подтвердил SteamID, переключение блокируется. Резервы и исходный кэш не удаляются. Backup offline recovery включает отдельные файлы складов и конфигурацию аккаунтов, но не файлы Steam-сессий.
