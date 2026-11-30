# Offline runtime backup and restore

`runtime_backup.py` is a manual, offline tool for making a portable encrypted
copy of the bot's runtime data. It is not called by the bot, watchdog, updater,
or any sale/delivery workflow. The updater's deployment backup remains a
separate mechanism for application files.

## Requirements

For a new Windows setup, `setup_windows.ps1` installs `requirements.txt`, which
includes `cryptography`. The updater deliberately does not install Python
packages; on an existing installation, install only the additional backup
dependency before use:

```powershell
py -3 -m pip install "cryptography>=41.0"
```

Choose a passphrase made from at least 32 randomly generated characters and
store it separately from the backup. Store the encrypted backup offline and
outside the source repository. The tool does not save or log the passphrase.
It derives a key with Scrypt and encrypts/authenticates the archive with
AES-GCM. The salt and nonce are random for each backup; the authenticated
header is part of the encrypted format.

References: [AESGCM](https://cryptography.io/en/latest/hazmat/primitives/aead/#cryptography.hazmat.primitives.ciphers.aead.AESGCM),
[Scrypt](https://cryptography.io/en/latest/hazmat/primitives/key-derivation-functions/#scrypt).

## Create and verify

Stop the bot and watchdog first, and use the actual runtime data directory
identified by the local installation. Keep the backup outside that directory.
The tool refuses to overwrite an existing backup.

```powershell
py -3 runtime_backup.py create --data-dir "<runtime-data-directory>" --output "<offline-backup.scbkp>" --offline-confirmed
py -3 runtime_backup.py verify --backup "<offline-backup.scbkp>"
```

The passphrase is requested interactively and must be entered twice on create.
The backup is limited to 128 MiB and 10,000 regular files. Symlinks, unsafe
paths and files that change during the copy are rejected. Filenames and file
contents are inside the authenticated encrypted payload.

## Restore

Restore creates a **new** directory and refuses to overwrite an existing one.
Restore into a separate, stopped installation or staging location first; do
not point it at the active data directory. Review the restored files and
perform installation-specific recovery manually after validating the result.

```powershell
py -3 runtime_backup.py restore --backup "<offline-backup.scbkp>" --destination "<new-staging-directory>" --restore-confirmed
```

The command authenticates the complete backup and checks each file's size and
SHA-256 digest before writing. It does not contact Steam, FunPay, Telegram,
Playerok, or any provider, and does not alter order states or enable delivery.
No live runtime data has been backed up or restored as part of adding this
tool; verify the procedure with disposable test data before relying on it.
