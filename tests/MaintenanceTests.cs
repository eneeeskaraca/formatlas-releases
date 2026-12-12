using System;
using System.IO;
using Microsoft.Win32;

internal class MaintenanceTests {
    static void Check(bool value, string label) {
        if (!value) throw new Exception(label);
    }
    static string MakeRelease(string root, string version) {
        string dir = Path.Combine(root, @"Formatlas\updates\releases", version);
        string app = Path.Combine(dir, "Formatlas");
        Directory.CreateDirectory(Path.Combine(app, "_internal"));
        File.WriteAllText(Path.Combine(dir, ".formatlas-verified"), version + "\n" + new string('a', 64) + "\n");
        File.WriteAllText(Path.Combine(app, @"_internal\base_library.zip"), "lib");
        string exe = Path.Combine(app, "Formatlas.exe");
        File.WriteAllText(exe, "exe");
        return exe;
    }

    static void Main() {
        string id = "FormatlasTest-" + Guid.NewGuid().ToString("N");
        string root = Path.Combine(Path.GetTempPath(), id);
        string subkey = @"Software\" + id;
        Directory.CreateDirectory(root);
        try {
            using (var hive = Registry.CurrentUser.CreateSubKey(subkey)) {
                string old = MakeRelease(root, "0.46.3");
                string current = MakeRelease(root, "0.46.5");
                string newer = MakeRelease(root, "0.46.6");
                string userFile = Path.Combine(Path.GetDirectoryName(old), "photo.png");
                File.WriteAllText(userFile, "keep");
                string folder = Path.Combine(root, "Application");
                Directory.CreateDirectory(folder);
                string installed = Path.Combine(folder, "Formatlas.exe");
                File.WriteAllText(installed, "MSI owned");
                const string run = @"Software\Microsoft\Windows\CurrentVersion\Run";
                const string shell = @"Software\Classes\SystemFileAssociations\.mp4\shell\";
                using (var key = hive.CreateSubKey(@"Software\Formatlas\Installation")) key.SetValue("Path", folder);
                using (var key = hive.CreateSubKey(@"Software\Formatlas\Formatlas")) key.SetValue("Theme","dark");
                using (var key = hive.CreateSubKey(run)) {
                    key.SetValue("Formatlas", old);
                    key.SetValue("Other", "keep");
                }
                using (var key = hive.CreateSubKey(shell + @"Formatlas.Convert\command"))
                    key.SetValue("", "\"" + old + "\" --explorer-convert \"%1\"");
                using (var key = hive.CreateSubKey(shell + "Other")) key.SetValue("", "keep");
                var task = new Maintenance(root, hive);
                task.Clean(new Version("0.46.5"), current);
                Check(!File.Exists(old) && File.Exists(current) && File.Exists(newer), "prune");
                using (var key = hive.OpenSubKey(run)) Check((string)key.GetValue("Formatlas") == "\"" + installed + "\"", "retarget");
                using (var key = hive.OpenSubKey(shell + @"Formatlas.Convert\command"))
                    Check(((string)key.GetValue("")).Contains(installed), "menu upgrade");
                using (var key = hive.OpenSubKey(@"Software\Formatlas\Formatlas"))
                    Check((string)key.GetValue("Theme") == "dark", "keep preferences");
                task.Clean(new Version("0.46.5"), installed);
                Check(!File.Exists(current) && File.Exists(newer), "duplicate");
                string temp = Path.Combine(root,@"Formatlas\updates\releases\.preparing-12345678");
                Directory.CreateDirectory(temp);
                File.WriteAllText(Path.Combine(temp,"package.zip"),"partial");
                task.Clean(null,null);
                task.Clean(null,null);
                Check(!Directory.Exists(temp) && !File.Exists(newer), "uninstall releases");
                Check(File.Exists(userFile) && File.Exists(installed), "non-package data");
                Check(hive.OpenSubKey(@"Software\Formatlas") == null, "preferences");
                Check(hive.OpenSubKey(shell+"Formatlas.Convert") == null, "verbs");
                using (var key = hive.OpenSubKey(shell+"Other")) Check(key!=null, "other verbs");
                using (var key = hive.OpenSubKey(run)) Check(key.GetValue("Formatlas")==null && (string)key.GetValue("Other")=="keep","startup");
                Console.WriteLine("PASS: old/current/newer releases, duplicate, partial, user file, registry, rerun");
            }
        } finally {
            Registry.CurrentUser.DeleteSubKeyTree(subkey, false);
            if (Path.GetDirectoryName(root).TrimEnd('\\') == Path.GetTempPath().TrimEnd('\\') &&
                Path.GetFileName(root) == id) Directory.Delete(root,true);
        }
    }
}
