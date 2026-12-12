using System;
using System.IO;
using System.Security.Cryptography;
internal class UpdateTests {
    static void Main(string[] args) {
        using (var stream = File.Open(args[0],FileMode.Open,FileAccess.Read,FileShare.Read))
        using (var sha = SHA256.Create()) {
            string digest = BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "");
            stream.Position=0;
            string id=Maintenance.ValidateInstaller(stream,args[1],digest);
            Console.WriteLine("MSI ProductCode verified: "+id);
            stream.Position=0;
            try { Maintenance.ValidateInstaller(stream, "9.9.9",digest); throw new Exception("version accepted"); }
            catch(InvalidDataException) { }
            stream.Position=0;
            try { Maintenance.ValidateInstaller(stream, args[1],new string('0',64)); throw new Exception("hash accepted"); }
            catch(InvalidDataException) { }
            var cmd=Maintenance.InstallerCommand(stream.Name,@"C:\Test User\Apps\Formatlas");
            if(!cmd.Arguments.Contains("INSTALLDIR=\"C:\\Test User\\Apps\\Formatlas\"") ||
               !cmd.Arguments.Contains("/passive /norestart") || cmd.UseShellExecute) throw new Exception("command");
            var relaunch=Maintenance.RelaunchCommand(@"C:\Test User\Apps\Formatlas\Formatlas.exe");
            if(relaunch.FileName!=@"C:\Test User\Apps\Formatlas\Formatlas.exe" ||
               relaunch.WorkingDirectory!=@"C:\Test User\Apps\Formatlas" ||
               relaunch.UseShellExecute || relaunch.EnvironmentVariables["PYINSTALLER_RESET_ENVIRONMENT"]!="1")
                throw new Exception("relaunch");
            Console.WriteLine("Installer arguments OK (not run)");
        }
    }
}
