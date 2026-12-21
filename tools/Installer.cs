using Microsoft.Win32;
using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Threading;
using System.Runtime.InteropServices;
using System.Security.Cryptography;

internal static partial class Installer
{
    internal const string AppName = "Kindle EPUB Fixer";
    internal const string AppExeName = "KindleEpubFixer.WinUI.exe";
    internal const string ResourceName = "KindleEpubFixer.Payload.zip";
    internal const string UninstallRegistryKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\KindleEpubFixer";
    internal const string Version = "3.0.0-beta4";

    private static ZipArchive OpenPayload(Assembly package)
    {
        var stream = package.GetManifestResourceStream(ResourceName);
        if (stream == null) throw new InvalidDataException("安装包缺少应用文件。");
        return new ZipArchive(stream, ZipArchiveMode.Read);
    }

    private static void ExtractFile(ZipArchiveEntry entry, string root)
    {
        var path = Path.GetFullPath(Path.Combine(root, entry.FullName));
        if (!path.StartsWith(root, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("安装包包含无效路径。");
        Directory.CreateDirectory(Path.GetDirectoryName(path));
        if (entry.Name.Length > 0) entry.ExtractToFile(path);
    }

    internal static void Install(Assembly package, string installDirectory, bool createDesktopShortcut,
        bool createStartMenuShortcut, IProgress<int> progress = null, CancellationToken cancellation = default(CancellationToken))
    {
        installDirectory = Path.GetFullPath(Environment.ExpandEnvironmentVariables(installDirectory));
        InstallFiles(package, installDirectory, progress, cancellation);
        RegisterInstallation(installDirectory, createDesktopShortcut, createStartMenuShortcut);
    }

    internal static void InstallFiles(Assembly package, string installDirectory, IProgress<int> progress, CancellationToken cancellation)
    {
        installDirectory = Path.GetFullPath(installDirectory);
        if (!IsSafeInstallDirectory(installDirectory))
        {
            throw new InvalidOperationException("请选择独立的应用文件夹，不能使用磁盘根目录或系统目录。");
        }

        cancellation.ThrowIfCancellationRequested();
        installDirectory = installDirectory.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        if (Directory.Exists(installDirectory) && Directory.EnumerateFileSystemEntries(installDirectory).Any() &&
            !(File.Exists(Path.Combine(installDirectory, AppExeName)) && File.Exists(Path.Combine(installDirectory, "Uninstall.exe"))))
        {
            throw new InvalidOperationException("文件夹中已有其他文件。请使用空文件夹或原安装目录。");
        }

        var root = installDirectory + Path.DirectorySeparatorChar;
        if (package.Location.StartsWith(root, StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("请将安装程序移到安装目录外再运行。");
        var parent = Path.GetDirectoryName(installDirectory);
        var staging = Path.Combine(parent, Path.GetRandomFileName());
        var backup = Path.Combine(parent, Path.GetRandomFileName());
        if (Directory.Exists(staging) || Directory.Exists(backup))
            throw new IOException("安装临时目录已存在，请重试。");
        Directory.CreateDirectory(staging);
        try
        {
            using (var archive = OpenPayload(package))
            {
                long total = archive.Entries.Sum(entry => entry.Length);
                long written = 0;
                int last = 0;
                foreach (var entry in archive.Entries)
                {
                    cancellation.ThrowIfCancellationRequested();
                    ExtractFile(entry, staging + Path.DirectorySeparatorChar);
                    written += entry.Length;
                    var percent = (int)(written * 95 / Math.Max(1, total));
                    if (progress != null && percent > last) progress.Report(percent);
                    last = percent;
                }
            }
            if (!File.Exists(Path.Combine(staging, AppExeName)))
                throw new FileNotFoundException("Installed WinUI executable is missing.");
            File.Copy(package.Location, Path.Combine(staging, "Uninstall.exe"));
            cancellation.ThrowIfCancellationRequested();
            if (Directory.Exists(installDirectory))
            {
                if ((File.GetAttributes(installDirectory) & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidOperationException("不能覆盖链接目录。");
                if (Directory.EnumerateFileSystemEntries(installDirectory).Any() &&
                    !(File.Exists(Path.Combine(installDirectory, AppExeName)) && File.Exists(Path.Combine(installDirectory, "Uninstall.exe"))))
                    throw new InvalidOperationException("目标目录发生变化，请重新选择。");
                KillRunningAppProcesses(installDirectory);
                Directory.Move(installDirectory, backup);
            }
            try
            {
                Directory.Move(staging, installDirectory);
            }
            catch
            {
                if (Directory.Exists(backup)) Directory.Move(backup, installDirectory);
                throw;
            }
            if (Directory.Exists(backup)) Directory.Delete(backup, true);
        }
        finally
        {
            if (Directory.Exists(staging)) Directory.Delete(staging, true);
        }
    }

    private static void RegisterInstallation(string installDirectory, bool createDesktopShortcut, bool createStartMenuShortcut)
    {
        var installedExe = Path.Combine(installDirectory, AppExeName);
        // Explorer caches icons by file path and index, even when the executable is replaced.
        var icon = InstallShellIcon(installDirectory);
        NotifyUpdated(installedExe);
        if (createStartMenuShortcut)
        {
            CreateShortcut(StartMenuShortcutPath, installedExe, installDirectory, icon);
        }
        else
        {
            TryDeleteFile(StartMenuShortcutPath);
        }

        if (createDesktopShortcut)
        {
            CreateShortcut(DesktopShortcutPath, installedExe, installDirectory, icon);
        }
        else
        {
            TryDeleteFile(DesktopShortcutPath);
        }

        WriteUninstallRegistry(installDirectory, icon);
    }

    private static string InstallShellIcon(string directory)
    {
        var source = Path.Combine(directory, "Assets", "app.ico");
        using (var hash = SHA256.Create())
        {
            var id = BitConverter.ToString(hash.ComputeHash(File.ReadAllBytes(source)), 0, 8).Replace("-", "");
            var icon = Path.Combine(directory, "Assets", "shell-" + id + ".ico");
            File.Copy(source, icon, true);
            return icon + ",0";
        }
    }

    [DllImport("shell32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern void SHChangeNotify(int eventId, uint flags, string path, IntPtr unused);

    private static void NotifyUpdated(string path)
    {
        const int SHCNE_UPDATEITEM = 0x2000;
        const uint SHCNF_PATHW = 0x0005;
        SHChangeNotify(SHCNE_UPDATEITEM, SHCNF_PATHW, path, IntPtr.Zero);
    }

    internal static string[] UninstallDirectories(string installDirectory, string dataDirectory, bool removeUserData)
    {
        return removeUserData ? new[] { installDirectory, dataDirectory } : new[] { installDirectory };
    }

    private static void KillRunningAppProcesses(string installDirectory)
    {
        var fullInstallDirectory = Path.GetFullPath(installDirectory).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar) + Path.DirectorySeparatorChar;
        foreach (var process in Process.GetProcesses())
        {
            string path;
            try
            {
                path = process.MainModule.FileName;
            }
            catch
            {
                continue;
            }

            if (!path.StartsWith(fullInstallDirectory, StringComparison.OrdinalIgnoreCase))
            {
                continue;
            }

            if (process.Id == Process.GetCurrentProcess().Id)
            {
                continue;
            }

            try
            {
                process.Kill();
                process.WaitForExit(5000);
            }
            catch
            {
                // If a process cannot be killed, file replacement will report the real failure.
            }
        }
    }

    private static void WriteUninstallRegistry(string installDirectory, string icon)
    {
        using (var key = Registry.CurrentUser.CreateSubKey(UninstallRegistryKey))
        {
            if (key == null)
            {
                return;
            }

            var uninstallExe = Path.Combine(installDirectory, "Uninstall.exe");
            key.SetValue("DisplayName", AppName);
            key.SetValue("DisplayVersion", Version);
            key.SetValue("Publisher", "Kindle EPUB Fixer");
            key.SetValue("InstallLocation", installDirectory);
            key.SetValue("DisplayIcon", icon);
            key.SetValue("UninstallString", Quote(uninstallExe) + " /uninstall");
            key.SetValue("QuietUninstallString", Quote(uninstallExe) + " /uninstall /quiet");
            key.SetValue("NoModify", 1, RegistryValueKind.DWord);
            key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
            key.SetValue("EstimatedSize", EstimateDirectorySizeKb(installDirectory), RegistryValueKind.DWord);
        }
    }

    private static int EstimateDirectorySizeKb(string directory)
    {
        long total = 0;
        foreach (var file in Directory.GetFiles(directory, "*", SearchOption.AllDirectories))
        {
            try
            {
                total += new FileInfo(file).Length;
            }
            catch
            {
                // Ignore files that disappear during estimation.
            }
        }

        return (int)Math.Min(int.MaxValue, Math.Max(1, total / 1024));
    }

    private static void CreateShortcut(string shortcutPath, string targetPath, string workingDirectory, string icon)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(shortcutPath));

        var shellType = Type.GetTypeFromProgID("WScript.Shell");
        if (shellType == null)
        {
            return;
        }

        var shell = Activator.CreateInstance(shellType);
        var shortcut = shellType.InvokeMember("CreateShortcut", System.Reflection.BindingFlags.InvokeMethod, null, shell, new object[] { shortcutPath });
        var shortcutType = shortcut.GetType();
        shortcutType.InvokeMember("TargetPath", System.Reflection.BindingFlags.SetProperty, null, shortcut, new object[] { targetPath });
        shortcutType.InvokeMember("WorkingDirectory", System.Reflection.BindingFlags.SetProperty, null, shortcut, new object[] { workingDirectory });
        shortcutType.InvokeMember("IconLocation", System.Reflection.BindingFlags.SetProperty, null, shortcut, new object[] { icon });
        shortcutType.InvokeMember("Save", System.Reflection.BindingFlags.InvokeMethod, null, shortcut, null);
        NotifyUpdated(shortcutPath);
    }

    private static bool IsSafeInstallDirectory(string directory)
    {
        if (string.IsNullOrWhiteSpace(directory))
        {
            return false;
        }

        var full = Path.GetFullPath(directory).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        var root = Path.GetPathRoot(full).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        if (string.Equals(full, root, StringComparison.OrdinalIgnoreCase))
        {
            return false;
        }

        var windows = Environment.GetFolderPath(Environment.SpecialFolder.Windows).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        var programFiles = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        var programFilesX86 = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        var userProfile = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);

        foreach (var forbidden in new[] { windows, programFiles, programFilesX86, userProfile })
        {
            if (!string.IsNullOrWhiteSpace(forbidden) && string.Equals(full, forbidden, StringComparison.OrdinalIgnoreCase))
            {
                return false;
            }
        }

        return true;
    }

    private static void TryDeleteFile(string path)
    {
        try
        {
            if (File.Exists(path))
            {
                File.Delete(path);
            }
        }
        catch
        {
            // Best effort cleanup.
        }
    }

    private static string Quote(string value)
    {
        return "\"" + value.Replace("\"", "\\\"") + "\"";
    }

    internal static string StartMenuShortcutPath
    {
        get
        {
            return Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.StartMenu),
                "Programs",
                AppName + ".lnk");
        }
    }

    internal static string DesktopShortcutPath
    {
        get
        {
            return Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
                AppName + ".lnk");
        }
    }

    internal static string DefaultInstallDirectory
    {
        get
        {
            return Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Programs",
                "Kindle EPUB Fixer");
        }
    }
}
