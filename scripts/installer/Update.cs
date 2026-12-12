using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;

internal sealed partial class Maintenance {
    const string UpgradeCode = "{06426A5B-A00E-44D5-A77B-E22AF2B1B27F}";
    [DllImport("msi.dll", CharSet=CharSet.Unicode)]
    static extern uint MsiOpenDatabase(string path, IntPtr mode, out uint database);
    [DllImport("msi.dll", CharSet=CharSet.Unicode)]
    static extern uint MsiDatabaseOpenView(uint db, string query, out uint view);
    [DllImport("msi.dll")] static extern uint MsiViewExecute(uint view, uint record);
    [DllImport("msi.dll")] static extern uint MsiViewFetch(uint view, out uint record);
    [DllImport("msi.dll", CharSet=CharSet.Unicode)]
    static extern uint MsiRecordGetString(uint record, uint field, StringBuilder text, ref uint size);
    [DllImport("msi.dll", CharSet=CharSet.Unicode)]
    static extern uint MsiQueryProductState(string product);
    [DllImport("msi.dll")] static extern uint MsiCloseHandle(uint handle);

    static string Property(uint db, string key) {
        uint view = 0, record = 0, size = 128;
        var text = new StringBuilder((int)size);
        try {
            string query = "SELECT \u0060Value\u0060 FROM \u0060Property\u0060 WHERE \u0060Property\u0060='" + key + "'";
            if (MsiDatabaseOpenView(db,query,out view) != 0 || MsiViewExecute(view,0) != 0 ||
                MsiViewFetch(view,out record) != 0 || MsiRecordGetString(record,1,text,ref size) != 0)
                throw new InvalidDataException(key);
            return text.ToString();
        } finally {
            if (record != 0) MsiCloseHandle(record);
            if (view != 0) MsiCloseHandle(view);
        }
    }

    internal static string ValidateInstaller(FileStream stream, string version, string expected) {
        using (var sha = SHA256.Create()) {
            string actual = BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "");
            if (!String.Equals(actual,expected,StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("SHA-256");
        }
        uint db;
        if (MsiOpenDatabase(stream.Name,IntPtr.Zero,out db) != 0) throw new InvalidDataException("MSI");
        try {
            if (Property(db,"ProductName") != "Formatlas" || Property(db,"ProductVersion") != version ||
                !Paths.Equals(Property(db,"UpgradeCode"),UpgradeCode)) throw new InvalidDataException("Product");
            return Property(db,"ProductCode");
        } finally { MsiCloseHandle(db); }
    }

    internal static ProcessStartInfo InstallerCommand(string path, string directory) {
        return new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "msiexec.exe"),
            "/i \"" + path + "\" /passive /norestart INSTALLDIR=\"" + directory + "\"") {
            UseShellExecute = false, WorkingDirectory = Environment.SystemDirectory
        };
    }

    internal static ProcessStartInfo RelaunchCommand(string exe) {
        var info = new ProcessStartInfo(exe) {
            UseShellExecute = false, WorkingDirectory = Path.GetDirectoryName(exe)
        };
        info.EnvironmentVariables["PYINSTALLER_RESET_ENVIRONMENT"] = "1";
        return info;
    }

    static void Relaunch(string exe) {
        if (!FileOK(exe)) return;
        try {
            using (Process.Start(RelaunchCommand(exe))) { }
        } catch (Exception) { }
    }

    int ApplyUpdate(string[] args) {
        try {
            int pid = int.Parse(args[1]);
            string version = args[2];
            bool relaunch = args.Length == 5 && args[4] == "--relaunch";
            if (!Regex.IsMatch(version, @"^\d+\.\d+\.\d+$")) return 1;
            try {
                using (var parent = Process.GetProcessById(pid)) {
                    if (!parent.WaitForExit(60000)) throw new TimeoutException();
                }
            } catch (ArgumentException) { } // Already exited.
            string exe = InstalledExe();
            string updates = Path.Combine(home, "updates");
            string package = Path.Combine(updates, "Formatlas-" + version + "-Setup.msi");
            if (exe == null || !FileOK(exe) || !DirectoryOK(home) || !DirectoryOK(updates) || !FileOK(package))
                return 1;
            string directory = Path.GetDirectoryName(exe);
            if (new Version(FileVersionInfo.GetVersionInfo(exe).ProductVersion) >= new Version(version)) {
                if (relaunch) Relaunch(exe);
                return 0;
            }
            bool rebootRequired = false;
            using (var stream = File.Open(package,FileMode.Open,FileAccess.Read,FileShare.Read)) {
                string product = ValidateInstaller(stream,version,args[3]);
                using (var installer = Process.Start(InstallerCommand(package,directory))) {
                    installer.WaitForExit();
                    if (installer.ExitCode == 3010) {
                        rebootRequired = true;
                        MessageBox.Show("Güncellemeyi tamamlamak için Windows’u yeniden başlatın.", "Formatlas");
                    } else if (installer.ExitCode != 0 || MsiQueryProductState(product) != 5 ||
                               !Paths.Equals(exe,InstalledExe()) || FileVersionInfo.GetVersionInfo(exe).ProductVersion != version)
                        throw new InvalidOperationException("MSI " + installer.ExitCode);
                }
            }
            try { File.Delete(package); } catch (IOException) { }
            if (relaunch && !rebootRequired) Relaunch(exe);
            return 0;
        } catch (Exception e) {
            MessageBox.Show("Windows güncellemeyi tamamlayamadı. Formatlas’ı açıp Ayarlar’dan yeniden deneyin.\n" +
                            e.Message, "Formatlas", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 1;
        }
    }
}
