param([switch]$Check)
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class PlayerokCredential {
    const string Target = "SteamCartManager/PlayerokApiKey";
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct Credential {
        public UInt32 Flags, Type;
        public string TargetName, Comment;
        public System.Runtime.InteropServices.ComTypes.FILETIME LastWritten;
        public UInt32 CredentialBlobSize;
        public IntPtr CredentialBlob;
        public UInt32 Persist, AttributeCount;
        public IntPtr Attributes;
        public string TargetAlias, UserName;
    }
    [DllImport("advapi32.dll", EntryPoint="CredReadW", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern bool Read(string target, UInt32 type, UInt32 flags, out IntPtr ptr);
    [DllImport("advapi32.dll", EntryPoint="CredWriteW", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern bool Write(ref Credential credential, UInt32 flags);
    [DllImport("advapi32.dll")] static extern void CredFree(IntPtr ptr);
    public static bool Exists() {
        IntPtr ptr;
        if (Read(Target, 1, 0, out ptr)) { CredFree(ptr); return true; }
        if (Marshal.GetLastWin32Error() == 1168) return false;
        throw new InvalidOperationException("Не удалось проверить запись Windows.");
    }
    public static void Save(IntPtr blob, int characters) {
        if (Exists()) throw new InvalidOperationException("Запись уже существует. Она не изменена.");
        if (characters < 1 || characters > 2048) throw new ArgumentException("Некорректная длина ключа.");
        var c = new Credential();
        c.Type = 1; c.TargetName = Target; c.UserName = "Playerok";
        c.CredentialBlob = blob; c.CredentialBlobSize = (UInt32)(characters * 2); c.Persist = 2;
        if (!Write(ref c, 0)) throw new InvalidOperationException("Не удалось сохранить запись Windows.");
    }
}
'@
if ([PlayerokCredential]::Exists()) {
    Write-Host 'Ключ Playerok уже сохранён в диспетчере учётных данных Windows. Запись не изменена.'
    exit 0
}
if ($Check) { Write-Host 'Ключ Playerok в диспетчере Windows отсутствует.'; exit 0 }
Write-Host 'Введите существующий API-ключ Playerok. Ключ не отправляется в Telegram.'
Write-Host 'Скрипт не выпускает ключи и не заменяет существующие записи.'
$secure = Read-Host 'API-ключ' -AsSecureString
try {
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { [PlayerokCredential]::Save($ptr, $secure.Length) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr) }
} finally { $secure.Dispose() }
Write-Host 'Ключ сохранён в диспетчере учётных данных Windows.'
