using Microsoft.Win32;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("Kindle EPUB Fixer Setup")]
[assembly: AssemblyDescription("Installer for Kindle EPUB Fixer.")]
[assembly: AssemblyProduct("Kindle EPUB Fixer")]
[assembly: AssemblyCompany("Kindle EPUB Fixer")]
[assembly: AssemblyCopyright("Copyright © 2026 Kindle EPUB Fixer contributors")]
[assembly: AssemblyVersion("3.0.0.0")]
[assembly: AssemblyFileVersion("3.0.0.2")]
[assembly: AssemblyInformationalVersion("3.0.0-beta2")]

internal static partial class Installer
{
    [STAThread]
    private static int Main(string[] args)
    {
        Application.EnableVisualStyles();

        if (args.Length > 0 && string.Equals(args[0], "/uninstall", StringComparison.OrdinalIgnoreCase))
        {
            return RunUninstall(args);
        }

        if (HasArg(args, "/install") || HasArg(args, "/quiet") || GetArgValue(args, "/dir") != null)
        {
            try
            {
                var installDirectory = GetArgValue(args, "/dir") ?? DefaultInstallDirectory;
                Install(Assembly.GetExecutingAssembly(), installDirectory, HasArg(args, "/desktop-shortcut"), !HasArg(args, "/no-start-menu"));
                return 0;
            }
            catch (Exception ex)
            {
                if (!HasArg(args, "/quiet")) MessageBox.Show(ex.Message, AppName, MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
        }

        try
        {
            return RunSetupWindow();
        }
        catch (Exception ex)
        {
            MessageBox.Show(ex.Message, AppName, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private static bool HasArg(string[] args, string name)
    {
        return Array.Exists(args, arg => string.Equals(arg, name, StringComparison.OrdinalIgnoreCase));
    }

    private static string GetArgValue(string[] args, string name)
    {
        for (var i = 0; i < args.Length - 1; i++)
        {
            if (string.Equals(args[i], name, StringComparison.OrdinalIgnoreCase))
            {
                return args[i + 1];
            }
        }

        return null;
    }

    private static int RunUninstall(string[] args)
    {
        var quiet = Array.Exists(args, arg => string.Equals(arg, "/quiet", StringComparison.OrdinalIgnoreCase));
        var removeUserData = !Array.Exists(args, arg => string.Equals(arg, "/keep-user-data", StringComparison.OrdinalIgnoreCase));
        var installDirectory = AppDomain.CurrentDomain.BaseDirectory.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);

        if (!IsSafeInstallDirectory(installDirectory))
        {
            if (!quiet) MessageBox.Show("无法安全地移除此目录。", AppName, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }

        if (!quiet)
        {
            var result = MessageBox.Show(
                removeUserData ? "卸载 Kindle EPUB Fixer 并删除设置和导入的字体？" : "卸载 Kindle EPUB Fixer 并保留设置和导入的字体？",
                AppName,
                MessageBoxButtons.YesNo,
                MessageBoxIcon.Question, MessageBoxDefaultButton.Button2);
            if (result != DialogResult.Yes)
            {
                return 0;
            }
        }

        try
        {
            KillRunningAppProcesses(installDirectory);
            DeleteShortcuts();
            Registry.CurrentUser.DeleteSubKeyTree(UninstallRegistryKey, throwOnMissingSubKey: false);
            if (removeUserData)
            {
                ScheduleDirectoryRemoval(installDirectory, UserDataDirectory);
            }
            else
            {
                ScheduleDirectoryRemoval(installDirectory);
            }
            if (!quiet)
            {
                MessageBox.Show("已卸载 Kindle EPUB Fixer。", AppName, MessageBoxButtons.OK, MessageBoxIcon.Information);
            }

            return 0;
        }
        catch (Exception ex)
        {
            if (!quiet) MessageBox.Show(ex.Message, AppName, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private static int RunSetupWindow()
    {
        var package = Assembly.GetExecutingAssembly();
        var directory = Path.Combine(Path.GetTempPath(), "KindleEpubFixer.Setup." + Guid.NewGuid().ToString("N"));
        var root = Directory.CreateDirectory(directory).FullName + Path.DirectorySeparatorChar;
        try
        {
            using (var resources = new ZipArchive(package.GetManifestResourceStream("SetupUI.zip"), ZipArchiveMode.Read))
            using (var payload = OpenPayload(package))
            {
                var shared = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                using (var reader = new StreamReader(resources.GetEntry("shared.txt").Open()))
                {
                    string file;
                    while ((file = reader.ReadLine()) != null) shared.Add(file);
                }
                foreach (var entry in payload.Entries)
                {
                    if (shared.Remove(entry.FullName.Replace('\\', '/'))) ExtractFile(entry, root);
                }
                if (shared.Count != 0) throw new InvalidDataException("缺少安装界面所需的运行库。");
                foreach (var entry in resources.Entries)
                {
                    if (entry.FullName != "shared.txt") ExtractFile(entry, root);
                }
            }

            using (var window = Process.Start(new ProcessStartInfo
            {
                FileName = Path.Combine(root, "KindleEpubFixer.SetupUI.exe"),
                Arguments = Quote(package.Location),
                WorkingDirectory = directory,
                UseShellExecute = false
            }))
            {
                window.WaitForExit();
                if (window.ExitCode != 0)
                    throw new InvalidOperationException("无法打开安装界面。请确认系统为 Windows 10 版本 2004 或更新版本。");
                return 0;
            }
        }
        finally
        {
            try { Directory.Delete(directory, true); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }

    private static void DeleteShortcuts()
    {
        TryDeleteFile(StartMenuShortcutPath);
        TryDeleteFile(DesktopShortcutPath);
    }

    private static void ScheduleDirectoryRemoval(params string[] directories)
    {
        var tempBatch = Path.Combine(Path.GetTempPath(), "KindleEpubFixer.Uninstall." + Guid.NewGuid().ToString("N") + ".cmd");
        var removalLines = "";
        foreach (var directory in directories)
        {
            if (string.IsNullOrWhiteSpace(directory) || !IsSafeInstallDirectory(directory))
            {
                continue;
            }

            removalLines += "rmdir /s /q " + Quote(Path.GetFullPath(directory)) + "\r\n";
        }

        File.WriteAllText(
            tempBatch,
            "@echo off\r\n" +
            "ping 127.0.0.1 -n 3 > nul\r\n" +
            "for /l %%i in (1,1,20) do (\r\n" +
            removalLines +
            "  ping 127.0.0.1 -n 2 > nul\r\n" +
            ")\r\n" +
            "del /f /q \"%~f0\"\r\n");

        Process.Start(new ProcessStartInfo
        {
            FileName = "cmd.exe",
            Arguments = "/c " + Quote(tempBatch),
            CreateNoWindow = true,
            UseShellExecute = false,
            WindowStyle = ProcessWindowStyle.Hidden,
        });
    }

    private static string UserDataDirectory
    {
        get
        {
            return Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "KindleEpubFixer");
        }
    }
}
