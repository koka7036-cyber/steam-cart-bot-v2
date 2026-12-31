// Установщик отдельной версии Steam Cart Manager для Windows x64.
using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text.RegularExpressions;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("Установка Steam Cart Manager 3.0")]
[assembly: AssemblyVersion("3.0.0.0")]

class SteamCartInstaller {
    const string Marker = ".steam-cart-manager-3-install";
    const string MarkerValue = "steam-cart-manager-3-install-v1";
    static string programs, target, shortcutFolder;
    static string step = "начало";

    static void Diagnostic(Exception error) {
        // Только для явно запрошенной проверки. Не записываем пути и текст системных ошибок.
        string destination = Environment.GetEnvironmentVariable("SCB_INSTALL_DIAGNOSTICS");
        if (String.IsNullOrEmpty(destination)) return;
        try {
            var report = new StringBuilder();
            report.AppendLine("Этап: " + step);
            for (Exception current = error; current != null; current = current.InnerException) {
                report.AppendLine(current.GetType().FullName + " HRESULT=0x" + current.HResult.ToString("X8"));
                var frames = new StackTrace(current, false).GetFrames();
                if (frames != null) foreach (var frame in frames) {
                    var method = frame.GetMethod();
                    if (method != null && method.DeclaringType == typeof(SteamCartInstaller))
                        report.AppendLine(method.Name);
                }
            }
            File.WriteAllText(destination, report.ToString(), Encoding.UTF8);
        } catch { }
    }

    static void Locked(Action action) {
        using (var mutex = new Mutex(false, @"Local\SteamCartManager3Install")) {
            bool acquired = false;
            try {
                try { acquired = mutex.WaitOne(0); }
                catch (AbandonedMutexException) { acquired = true; }
                if (!acquired) throw new IOException("Другой установщик уже работает.");
                action();
            } finally { if (acquired) mutex.ReleaseMutex(); }
        }
    }

    static void Plain(string path) {
        string current = Path.GetFullPath(path);
        while (!String.IsNullOrEmpty(current)) {
            if ((File.Exists(current) || Directory.Exists(current)) &&
                (File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0)
                throw new IOException("Ссылки в пути установки не поддерживаются.");
            string parent = Path.GetDirectoryName(current);
            if (parent == current) break;
            current = parent;
        }
    }

    static void Owned(string path) {
        Plain(path);
        if (!Directory.Exists(path) || !File.Exists(Path.Combine(path, Marker)) ||
            File.ReadAllText(Path.Combine(path, Marker)) != MarkerValue)
            throw new IOException("Папка не принадлежит этому установщику. Она сохранена без изменений.");
        var pending = new System.Collections.Generic.Stack<string>();
        pending.Push(path);
        while (pending.Count != 0) {
            foreach (string entry in Directory.GetFileSystemEntries(pending.Pop())) {
                var attr = File.GetAttributes(entry);
                if ((attr & FileAttributes.ReparsePoint) != 0)
                    throw new IOException("В папке программы обнаружена ссылка.");
                if ((attr & FileAttributes.Directory) != 0) pending.Push(entry);
            }
        }
    }

    static string Unique(string prefix) {
        return Path.Combine(programs, prefix + DateTime.UtcNow.ToString("yyyyMMddHHmmssfff") + "-" + Guid.NewGuid().ToString("N"));
    }

    static string LatestBackup() {
        // Поддерживаем также имена резервных копий прежних установщиков.
        string latest = null, latestKey = null;
        foreach (string pattern in new string[] { ".b-*", ".SteamCartManager3-backup-*" }) {
            foreach (string path in Directory.GetDirectories(programs, pattern)) {
                var match = Regex.Match(Path.GetFileName(path), @"\A(?:\.b-|\.SteamCartManager3-backup-)([0-9]{17})-([0-9a-f]{32})\z");
                if (!match.Success) continue;
                string key = match.Groups[1].Value + match.Groups[2].Value;
                if (latestKey == null || String.CompareOrdinal(key, latestKey) > 0) {
                    latest = path; latestKey = key;
                }
            }
        }
        if (latest == null) throw new IOException("Предыдущая версия отсутствует.");
        return latest;
    }

    static void MoveDirectory(string source, string destination) {
        MoveDirectory(source, destination, Directory.Move, Thread.Sleep);
    }

    static void MoveDirectory(string source, string destination, Action<string, string> move, Action<int> wait) {
        // Windows может кратковременно удерживать файлы после проверки EXE.
        // Повторяем только атомарное переименование без перезаписи назначения.
        for (int attempt = 0; ; attempt++) {
            Plain(source);
            Plain(destination);
            if (!Directory.Exists(source) || Directory.Exists(destination) || File.Exists(destination))
                throw new IOException("Исходная папка отсутствует или назначение уже существует.");
            try { move(source, destination); return; }
            catch (Exception ex) {
                if (!(ex is IOException) && !(ex is UnauthorizedAccessException)) throw;
                int code = ex.HResult & 0xFFFF;
                if ((code != 5 && code != 32 && code != 33) || attempt >= 11 ||
                    !Directory.Exists(source) || Directory.Exists(destination) || File.Exists(destination)) throw;
                wait(Math.Min(800, 100 * (attempt + 1)));
            }
        }
    }

    static void VerifyMoveRetry(string root) {
        string source = Path.Combine(root, "move-retry-source");
        string destination = Path.Combine(root, "move-retry-destination");
        Plain(source);
        Plain(destination);
        if (Directory.Exists(source) || Directory.Exists(destination) || File.Exists(source) || File.Exists(destination))
            throw new IOException("Папка проверки переименования уже существует.");
        Directory.CreateDirectory(source);
        int attempts = 0, waits = 0;
        MoveDirectory(source, destination, delegate(string from, string to) {
            if (++attempts <= 2) throw new UnauthorizedAccessException();
            Directory.Move(from, to);
        }, delegate(int delay) { waits++; });
        if (attempts != 3 || waits != 2 || !Directory.Exists(destination) || Directory.Exists(source))
            throw new IOException("Повтор переименования не подтверждён.");
        attempts = 0;
        try {
            MoveDirectory(destination, source, delegate(string from, string to) {
                attempts++;
                throw new UnauthorizedAccessException();
            }, delegate(int delay) { });
            throw new InvalidOperationException("Постоянный отказ должен остановить переименование.");
        } catch (UnauthorizedAccessException) {
            if (attempts != 12 || !Directory.Exists(destination) || Directory.Exists(source)) throw;
        }
    }

    static void VerifyStopped() {
        foreach (Process process in Process.GetProcessesByName("SteamCartManager")) {
            using (process) {
                string path;
                try { path = process.MainModule.FileName; }
                catch { throw new IOException("Закройте Steam Cart Manager перед установкой."); }
                if (String.Equals(path, Path.Combine(target, "SteamCartManager.exe"), StringComparison.OrdinalIgnoreCase))
                    throw new IOException("Закройте установленную версию перед обновлением.");
            }
        }
    }

    static void Check(string directory) {
        string exe = Path.Combine(directory, "SteamCartManager.exe");
        foreach (string argument in new string[] { "--smoke-check", "--shop-sandbox-check", "--playerok-sdk-check", "--funpay-official-check" }) {
            step = "проверка EXE " + argument;
            var start = new ProcessStartInfo(exe, argument);
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            using (Process p = Process.Start(start)) {
                if (!p.WaitForExit(60000)) {
                    p.Kill();
                    throw new IOException("Проверка сборки не завершилась вовремя.");
                }
                if (p.ExitCode != 0) {
                    step += " код=" + p.ExitCode;
                    throw new IOException("Сборка не прошла проверку запуска.");
                }
            }
        }
    }

    static void Extract(string stage) {
        step = "распаковка";
        var assembly = Assembly.GetExecutingAssembly();
        using (Stream payload = assembly.GetManifestResourceStream("SteamCartManager.zip"))
        using (Stream expected = assembly.GetManifestResourceStream("SteamCartManager.sha256"))
        using (var sha = SHA256.Create()) {
            if (payload == null || expected == null) throw new IOException("Пакет установки повреждён.");
            string hash = BitConverter.ToString(sha.ComputeHash(payload)).Replace("-", "").ToLowerInvariant();
            string reference = new StreamReader(expected, Encoding.ASCII).ReadToEnd().Trim();
            if (hash != reference) throw new IOException("Контрольная сумма пакета не совпадает.");
            payload.Position = 0;
            Directory.CreateDirectory(stage);
            string prefix = Path.GetFullPath(stage) + Path.DirectorySeparatorChar;
            using (var zip = new ZipArchive(payload, ZipArchiveMode.Read, true)) {
                foreach (ZipArchiveEntry entry in zip.Entries) {
                    string destination = Path.GetFullPath(Path.Combine(stage, entry.FullName.Replace('/', Path.DirectorySeparatorChar)));
                    if (!destination.StartsWith(prefix, StringComparison.OrdinalIgnoreCase) ||
                        (entry.ExternalAttributes >> 16 & 0xF000) == 0xA000)
                        throw new IOException("Недопустимый путь в пакете.");
                    if (entry.FullName.EndsWith("/")) Directory.CreateDirectory(destination);
                    else {
                        Directory.CreateDirectory(Path.GetDirectoryName(destination));
                        using (Stream input = entry.Open())
                        using (var output = new FileStream(destination, FileMode.CreateNew, FileAccess.Write))
                            input.CopyTo(output);
                    }
                }
            }
        }
        File.WriteAllText(Path.Combine(stage, Marker), MarkerValue);
        Check(stage);
    }

    static void Shortcut() {
        step = "ярлык";
        Directory.CreateDirectory(shortcutFolder);
        string path = Path.Combine(shortcutFolder, "Steam Cart Manager 3.0.lnk");
        Plain(path);
        Type type = Type.GetTypeFromProgID("WScript.Shell");
        dynamic shell = Activator.CreateInstance(type);
        if (File.Exists(path)) {
            dynamic existing = shell.CreateShortcut(path);
            if (String.Equals((string)existing.TargetPath, Path.Combine(target, "SteamCartManager.exe"), StringComparison.OrdinalIgnoreCase)) return;
            throw new IOException("Ярлык с таким именем уже существует и сохранён без изменений.");
        }
        dynamic link = shell.CreateShortcut(path);
        link.TargetPath = Path.Combine(target, "SteamCartManager.exe");
        link.WorkingDirectory = target;
        link.Save();
    }

    static void CheckShortcut() {
        string path = Path.Combine(shortcutFolder, "Steam Cart Manager 3.0.lnk");
        Plain(path);
        if (!File.Exists(path)) return;
        Type type = Type.GetTypeFromProgID("WScript.Shell");
        dynamic shell = Activator.CreateInstance(type);
        dynamic existing = shell.CreateShortcut(path);
        if (!String.Equals((string)existing.TargetPath, Path.Combine(target, "SteamCartManager.exe"), StringComparison.OrdinalIgnoreCase))
            throw new IOException("Ярлык с таким именем уже существует и сохранён без изменений.");
    }

    static void Install(bool shortcut) {
        step = "проверка папки установки";
        Plain(programs);
        Directory.CreateDirectory(programs);
        VerifyStopped();
        if (Directory.Exists(target)) Owned(target);
        if (shortcut) { step = "проверка ярлыка"; CheckShortcut(); }
        // Короткое имя важно для вложенных файлов PyInstaller на Windows.
        // GUID сохраняет уникальность, а MoveDirectory не перезаписывает назначение.
        string stage = Path.Combine(programs, ".sc-" + Guid.NewGuid().ToString("N"));
        string backup = null;
        Extract(stage);
        if (Directory.Exists(target)) {
            step = "сохранение предыдущей версии";
            backup = Unique(".b-");
            MoveDirectory(target, backup);
        }
        bool installed = false;
        try {
            step = "перенос новой версии";
            MoveDirectory(stage, target);
            installed = true;
            Check(target);
            if (shortcut) Shortcut();
        } catch {
            if (installed && Directory.Exists(target)) MoveDirectory(target, Path.Combine(programs, ".f-" + Guid.NewGuid().ToString("N")));
            if (backup != null && !Directory.Exists(target)) MoveDirectory(backup, target);
            throw;
        }
    }

    static void VerifyShortcutConflict(string root) {
        string original = shortcutFolder;
        string marker = Path.Combine(target, ".verify-preserved");
        bool createdMarker = false;
        try {
            shortcutFolder = Path.Combine(root, "DesktopConflict");
            if (Directory.Exists(shortcutFolder) || File.Exists(shortcutFolder)) throw new IOException();
            Directory.CreateDirectory(shortcutFolder);
            string other = Path.Combine(root, "other.exe");
            using (var output = new StreamWriter(new FileStream(other, FileMode.CreateNew, FileAccess.Write)))
                output.Write("test");
            Type type = Type.GetTypeFromProgID("WScript.Shell");
            dynamic shell = Activator.CreateInstance(type);
            dynamic link = shell.CreateShortcut(Path.Combine(shortcutFolder, "Steam Cart Manager 3.0.lnk"));
            link.TargetPath = other;
            link.Save();
            using (var output = new StreamWriter(new FileStream(marker, FileMode.CreateNew, FileAccess.Write))) {
                createdMarker = true;
                output.Write("preserve");
            }
            bool rejected = false;
            try { Install(true); } catch (IOException) { rejected = true; }
            if (!rejected || !File.Exists(marker) || File.ReadAllText(marker) != "preserve")
                throw new IOException("Проверка конфликта ярлыка не пройдена.");
        } finally {
            shortcutFolder = original;
            if (createdMarker && File.Exists(marker)) File.Delete(marker);
        }
    }

    static void Rollback() {
        step = "проверка предыдущей версии";
        Plain(programs);
        VerifyStopped();
        Owned(target);
        string backup = LatestBackup();
        Owned(backup);
        // Проверка запуска выполняется после переноса, чтобы не удерживать
        // исполняемый файл в папке, которую предстоит переименовать.
        string current = Path.Combine(programs, ".s-" + Guid.NewGuid().ToString("N"));
        step = "сохранение текущей версии при откате";
        MoveDirectory(target, current);
        bool restored = false;
        try {
            step = "возврат предыдущей версии";
            MoveDirectory(backup, target);
            restored = true;
            Check(target);
        } catch {
            if (restored && Directory.Exists(target)) MoveDirectory(target, Path.Combine(programs, ".f-" + Guid.NewGuid().ToString("N")));
            if (!Directory.Exists(target)) MoveDirectory(current, target);
            throw;
        }
    }

    static void Configure(string root) {
        programs = Path.Combine(root, "Programs");
        target = Path.Combine(programs, "SteamCartManager3");
    }

    // Проверочные команды никогда не должны работать с произвольной установкой.
    internal static void VerifyTestRoot(string input, bool fresh) {
        string root = Path.GetFullPath(input).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        string temp = Path.GetFullPath(Path.GetTempPath()).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        if (!Path.IsPathRooted(input) || !String.Equals(Path.GetDirectoryName(root), temp, StringComparison.OrdinalIgnoreCase) ||
            !Regex.IsMatch(Path.GetFileName(root), @"\Ascb3-install-check-[0-9a-f]{32}\z", RegexOptions.CultureInvariant))
            throw new IOException("Недопустимый каталог проверки.");
        Plain(root);
        string marker = Path.Combine(root, ".steam-cart-installer-test");
        Plain(marker);
        if (!Directory.Exists(root) || !File.Exists(marker) || new FileInfo(marker).Length > 64 ||
            File.ReadAllText(marker, Encoding.UTF8) != "steam-cart-installer-test-v1")
            throw new IOException("Нет маркера проверки.");
        if (fresh) {
            if (Directory.GetFileSystemEntries(root).Length != 1)
                throw new IOException("Для проверки установки нужна новая пустая папка.");
        } else {
            Owned(Path.Combine(root, "Programs", "SteamCartManager3"));
        }
    }

    [STAThread] static void Main(string[] args) {
        if (args.Length == 2 && (args[0] == "--verify-update" || args[0] == "--verify-rollback")) {
            try {
                string root = Path.GetFullPath(args[1]);
                VerifyTestRoot(args[1], false);
                Configure(root);
                shortcutFolder = Path.Combine(root, "Desktop");
                Locked(delegate { if (args[0] == "--verify-update") Install(true); else Rollback(); });
                Environment.ExitCode = 0;
            } catch (Exception ex) { Diagnostic(ex); Environment.ExitCode = 1; }
            return;
        }
        if (args.Length == 2 && args[0] == "--verify-install") {
            try {
                string root = Path.GetFullPath(args[1]);
                VerifyTestRoot(args[1], true);
                Configure(root);
                shortcutFolder = Path.Combine(root, "Desktop");
                VerifyMoveRetry(root);
                Locked(delegate { Install(true); Install(true); Rollback(); Check(target); VerifyShortcutConflict(root); });
                Environment.ExitCode = 0;
            } catch (Exception ex) { Diagnostic(ex); Environment.ExitCode = 1; }
            return;
        }
        Configure(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData));
        shortcutFolder = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        if (args.Length == 1 && args[0] == "--install-new") {
            try {
                Locked(delegate {
                    if (Directory.Exists(target) || File.Exists(target)) throw new IOException();
                    Install(true);
                });
                Environment.ExitCode = 0;
            } catch { Environment.ExitCode = 1; }
            return;
        }
        if (args.Length == 1 && args[0] == "--update") {
            try {
                Locked(delegate { Owned(target); Install(true); });
                Environment.ExitCode = 0;
            } catch { Environment.ExitCode = 1; }
            return;
        }
        Application.EnableVisualStyles();
        var form = new Form { Text = "Steam Cart Manager 3.0", Width = 530, Height = 250,
                              StartPosition = FormStartPosition.CenterScreen, FormBorderStyle = FormBorderStyle.FixedDialog,
                              MaximizeBox = false };
        var info = new Label { Left = 20, Top = 18, Width = 480, Height = 75,
            Text = "Установка отдельной версии Steam Cart Manager 3.0. Данные магазина и прежняя установка сохраняются. Перед обновлением закройте версию 3.0." };
        var install = new Button { Left = 20, Top = 105, Width = 155, Text = "Установить" };
        var rollback = new Button { Left = 185, Top = 105, Width = 155, Text = "Вернуть версию" };
        var close = new Button { Left = 350, Top = 105, Width = 130, Text = "Закрыть" };
        var status = new Label { Left = 20, Top = 145, Width = 480, Height = 55 };
        install.Click += delegate {
            status.Text = "Распаковываю и проверяю программу…"; form.Refresh();
            try { Locked(delegate { Install(true); }); status.Text = "Установка завершена. Откройте Steam Cart Manager 3.0 с рабочего стола."; }
            catch (Exception ex) { status.Text = "Установка остановлена. " + ex.Message; }
        };
        rollback.Click += delegate {
            if (MessageBox.Show("Вернуть предыдущую версию программы? Данные магазина сохранятся.", "Откат",
                MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return;
            try { Locked(Rollback); status.Text = "Предыдущая версия восстановлена."; }
            catch (Exception ex) { status.Text = "Откат остановлен. " + ex.Message; }
        };
        close.Click += delegate { form.Close(); };
        form.Controls.AddRange(new Control[] { info, install, rollback, close, status });
        Application.Run(form);
    }
}
