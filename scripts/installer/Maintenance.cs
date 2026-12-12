using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using Microsoft.Win32;

// Runs as the installing user. No caller-supplied deletion paths.
internal sealed partial class Maintenance {
    readonly string home, releases;
    readonly RegistryKey user;
    const string Settings = @"Software\Formatlas";
    const string Run = @"Software\Microsoft\Windows\CurrentVersion\Run";
    const string Associations = @"Software\Classes\SystemFileAssociations";
    static readonly StringComparer Paths = StringComparer.OrdinalIgnoreCase;

    internal Maintenance(string local, RegistryKey hive) {
        home = Path.Combine(local, "Formatlas");
        releases = Path.Combine(home, "updates", "releases");
        user = hive;
    }

    static bool DirectoryOK(string path) {
        return Directory.Exists(path) && (File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0;
    }

    static bool FileOK(string path) {
        return File.Exists(path) && (File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0;
    }

    static void RemoveEmpty(string path) {
        if (DirectoryOK(path) && !Directory.EnumerateFileSystemEntries(path).Any())
            Directory.Delete(path);
    }

    static void RemoveRuntime(string path) {
        if (!DirectoryOK(path)) return;
        foreach (string entry in Directory.GetFileSystemEntries(path)) {
            if (DirectoryOK(entry)) RemoveRuntime(entry);
            else if (FileOK(entry)) File.Delete(entry);
        }
        RemoveEmpty(path);
    }

    // Only delete the three owned items. Never recurse through an installation,
    // a version root, an output directory, or a junction.
    static void RemovePayload(string root) {
        string app = Path.Combine(root, "Formatlas");
        if (!DirectoryOK(app)) return;
        string exe = Path.Combine(app, "Formatlas.exe");
        if (FileOK(exe)) File.Delete(exe);
        RemoveRuntime(Path.Combine(app, "_internal"));
        RemoveEmpty(app);
    }

    string InstalledExe() {
        using (var key = user.OpenSubKey(Settings + @"\Installation")) {
            var folder = key == null ? null : key.GetValue("Path") as string;
            return String.IsNullOrEmpty(folder) ? null : Path.Combine(folder,"Formatlas.exe");
        }
    }

    IEnumerable<string> VerbPaths() {
        yield return @"Software\Classes\Directory\shell\Formatlas.Recipe";
        using (var root = user.OpenSubKey(Associations)) {
            if (root == null) yield break;
            foreach (var extension in root.GetSubKeyNames()) {
                if (!extension.StartsWith(".")) continue;
                string prefix = Associations + @"\" + extension + @"\shell\Formatlas.";
                yield return prefix + "Recipe";
                yield return prefix + "Convert";
            }
        }
    }

    void Integrations(string oldExe, string replacement) {
        using (var run = user.OpenSubKey(Run, true)) {
            if (run != null) {
                var command = run.GetValue("Formatlas") as string;
                if (replacement == null) run.DeleteValue("Formatlas", false);
                else if (command != null && Paths.Equals(command.Trim('"'), oldExe))
                    run.SetValue("Formatlas", "\"" + replacement + "\"");
            }
        }
        foreach (string path in VerbPaths()) {
            if (replacement == null) {
                user.DeleteSubKeyTree(path, false);
                continue;
            }
            using (var key = user.OpenSubKey(path + @"\command", true)) {
                if (key == null) continue;
                string command = key.GetValue(null) as string;
                string prefix = "\"" + oldExe + "\"";
                if (command == null || !command.StartsWith(prefix + " ", StringComparison.OrdinalIgnoreCase)) continue;
                key.SetValue("", "\"" + replacement + "\"" + command.Substring(prefix.Length));
                using (var verb = user.OpenSubKey(path, true)) verb.SetValue("Icon", "\"" + replacement + "\",0");
            }
        }
    }

    internal void Clean(Version current, string running) {
        bool uninstall = current == null;
        string installed = InstalledExe();
        string target = installed != null && File.Exists(installed) ? installed : running;
        if (uninstall) {
            Integrations(null, null);
            user.DeleteSubKeyTree(Settings + @"\Formatlas", false);
            user.DeleteSubKeyTree(Settings + @"\Installation", false);
            using (var root = user.OpenSubKey(Settings)) {
                if (root != null && root.SubKeyCount == 0 && root.ValueCount == 0)
                    user.DeleteSubKey(Settings, false);
            }
            SHChangeNotify(0x08000000, 0, IntPtr.Zero, IntPtr.Zero);
        }
        if (!DirectoryOK(home)) return;
        string updates = Path.Combine(home, "updates");
        if (DirectoryOK(updates) && DirectoryOK(releases)) {
            foreach (string root in Directory.GetDirectories(releases)) {
                if (!DirectoryOK(root)) continue;
                string name = Path.GetFileName(root);
                if (uninstall && Regex.IsMatch(name, @"^\.preparing-[a-z0-9_]{8}$")) {
                    string zip = Path.Combine(root, "package.zip");
                    if (FileOK(zip)) File.Delete(zip);
                    var contents = Path.Combine(root, "contents");
                    if (DirectoryOK(contents)) {
                        RemovePayload(contents);
                        File.Delete(Path.Combine(contents, ".formatlas-verified"));
                        RemoveEmpty(contents);
                    }
                    RemoveEmpty(root);
                    continue;
                }
                Version version;
                if (!Regex.IsMatch(name, @"^\d+\.\d+\.\d+$") || !Version.TryParse(name, out version)) continue;
                string marker = Path.Combine(root, ".formatlas-verified");
                if (!FileOK(marker) || new FileInfo(marker).Length > 128) continue;
                string[] proof = File.ReadAllLines(marker);
                if (proof.Length != 2 || proof[0] != name || !Regex.IsMatch(proof[1], "^[0-9a-f]{64}$")) continue;
                string exe = Path.Combine(root, "Formatlas", "Formatlas.exe");
                if (!uninstall) {
                    if (version > current || Paths.Equals(exe, running) || Paths.Equals(exe, installed)) continue;
                    if (version == current && !Paths.Equals(running, installed)) continue;
                    Integrations(exe, target);
                }
                RemovePayload(root);
                File.Delete(marker);
                RemoveEmpty(root);
            }
            RemoveEmpty(releases);
        }
        if (DirectoryOK(updates)) {
            foreach (string file in Directory.GetFiles(updates)) {
                string name = Path.GetFileName(file);
                if (!FileOK(file)) continue;
                if (Regex.IsMatch(name, @"^FormatlasUpdate-[a-f0-9]{32}\.exe$")) {
                    try { File.Delete(file); } catch (IOException) { }
                    catch (UnauthorizedAccessException) { if (uninstall) throw; }
                }
                var match = Regex.Match(name, @"^Formatlas-(\d+\.\d+\.\d+)-Setup\.msi$");
                Version staged;
                if (match.Success && Version.TryParse(match.Groups[1].Value, out staged) &&
                    (uninstall || staged < current || (staged == current && Paths.Equals(running, installed))))
                    File.Delete(file);
            }
        }
        RemoveEmpty(updates);
        string locks = Path.Combine(home, "Formatlas");
        if (uninstall && DirectoryOK(locks)) {
            foreach (string file in Directory.GetFiles(locks, "Formatlas-*.lock"))
                if (Regex.IsMatch(Path.GetFileName(file), @"^Formatlas-[0-9a-f]{32}\.lock$") && FileOK(file))
                    File.Delete(file);
            RemoveEmpty(locks);
        }
        RemoveEmpty(home);
    }

    delegate bool WindowCallback(IntPtr h, IntPtr data);
    [DllImport("user32.dll")] static extern bool EnumWindows(WindowCallback callback, IntPtr data);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out int pid);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder text, int length);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr h, uint msg, IntPtr wp, IntPtr lp);
    [DllImport("shell32.dll")] static extern void SHChangeNotify(uint ev, uint flags, IntPtr a, IntPtr b);

    internal bool CloseWindows() {
        string installed = InstalledExe();
        int session = Process.GetCurrentProcess().SessionId;
        var notified = new HashSet<IntPtr>();
        var timer = Stopwatch.StartNew();
        while (timer.Elapsed.TotalSeconds < 35) {
            var ids = new HashSet<int>();
            foreach (var process in Process.GetProcessesByName("Formatlas")) {
                using (process) {
                    try {
                        if (process.SessionId != session) continue;
                        string exe = process.MainModule.FileName;
                        string mark = Path.Combine(Path.GetDirectoryName(exe), @"_internal\formatlas\assets\formatlas-mark.svg");
                        if (Paths.Equals(exe, installed) || File.Exists(mark) ||
                            FileVersionInfo.GetVersionInfo(exe).ProductName == "Formatlas")
                            ids.Add(process.Id);
                    } catch (InvalidOperationException) { }
                      catch (System.ComponentModel.Win32Exception) { }
                }
            }
            if (ids.Count == 0) return true;
            EnumWindows(delegate(IntPtr h, IntPtr data) {
                int pid;
                GetWindowThreadProcessId(h, out pid);
                if (ids.Contains(pid) && !notified.Contains(h)) {
                    var title = new StringBuilder(256);
                    GetWindowText(h, title, 256);
                    if (title.ToString().StartsWith("Formatlas", StringComparison.OrdinalIgnoreCase)
                        && PostMessage(h, 0x0010, IntPtr.Zero, IntPtr.Zero)) notified.Add(h);
                }
                return true;
            }, IntPtr.Zero);
            Thread.Sleep(250);
        }
        return false;
    }

    static int Main(string[] args) {
        try {
            var task = new Maintenance(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                       Registry.CurrentUser);
            if ((args.Length == 4 || (args.Length == 5 && args[4] == "--relaunch")) && args[0] == "apply")
                return task.ApplyUpdate(args);
            if (args.Length == 1 && args[0] == "close") return task.CloseWindows() ? 0 : 1;
            if (args.Length == 1 && args[0] == "remove") {
                if (!task.CloseWindows()) return 1;
                task.Clean(null, null);
                return 0;
            }
            if (args.Length == 2 && args[0] == "prune") {
                string exe = Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @"..\Formatlas.exe"));
                if (!FileOK(exe) || FileVersionInfo.GetVersionInfo(exe).ProductVersion != args[1]) return 1;
                task.Clean(new Version(args[1]), exe);
                return 0;
            }
        } catch (Exception e) { Trace.TraceError(e.Message); }
        return 1;
    }
}
