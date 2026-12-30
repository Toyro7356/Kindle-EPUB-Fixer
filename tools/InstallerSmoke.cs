using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Threading;

internal static class InstallerSmoke
{
    private sealed class Abort : IProgress<int>
    {
        internal readonly CancellationTokenSource Source = new CancellationTokenSource();
        public void Report(int value) { Source.Cancel(); }
    }

    private static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    private static string Version(string path)
    {
        var info = new ProcessStartInfo(path, "--version")
        {
            WorkingDirectory = Path.GetTempPath(),
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true
        };
        info.EnvironmentVariables["PATH"] = Environment.SystemDirectory;
        using (var child = Process.Start(info))
        {
            Check(child.WaitForExit(30000) && child.ExitCode == 0, "Backend dependencies could not be resolved");
            var result = child.StandardOutput.ReadToEnd().Trim();
            Check(result.Contains("version"), "Missing backend version");
            return result;
        }
    }

    private static int Main(string[] args)
    {
        try
        {
            Run(args);
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine(error.GetType().Name);
            Console.Error.WriteLine(error.Message);
            return 1;
        }
    }

    private static void Repair(string backend, string input, string root)
    {
        var output = Path.Combine(root, "verified.epub");
        var info = new ProcessStartInfo(backend, "--input \"" + input + "\" --output \"" + output + "\"")
        {
            WorkingDirectory = root,
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true
        };
        info.EnvironmentVariables["PATH"] = Environment.SystemDirectory;
        using (var child = Process.Start(info))
        {
            var lines = child.StandardOutput.ReadToEndAsync();
            Check(child.WaitForExit(60000) && child.ExitCode == 0 && File.Exists(output) &&
                  lines.Result.Contains("\"status\": \"success\""), "Packaged backend repair failed");
        }
        Console.WriteLine("Verified output " + output);
    }

    private static void Run(string[] args)
    {
        var previous = Assembly.LoadFile(Path.GetFullPath(args[0]));
        var current = Assembly.LoadFile(Path.GetFullPath(args[1]));
        Console.WriteLine("Loaded both setup resources");
        var root = Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, Path.GetRandomFileName()));
        Check(!Directory.Exists(root), "Test folder exists");
        var install = Path.Combine(root, "app");
        var settings = Path.Combine(root, "data");
        var oldBackend = Path.Combine(install, "KindleEpubFixer.Backend.exe");
        var backend = Path.Combine(install, "Backend", "KindleEpubFixer.Backend.exe");
        Directory.CreateDirectory(Path.Combine(settings, "fonts", "user"));
        var font = Path.Combine(settings, "fonts", "user", "offline.ttf");
        var config = Path.Combine(settings, "fonts", "app-settings.json");
        File.WriteAllText(config, "{}");
        File.WriteAllText(font, "fixture");
        Installer.InstallFiles(current, install, null, CancellationToken.None);
        var currentVersion = Version(backend);
        Check(File.Exists(Path.Combine(install, "Backend", "_internal", "base_library.zip")), "Runtime missing");
        Check(File.Exists(Path.Combine(install, "Uninstall.exe")), "Uninstaller missing");
        Console.WriteLine("Clean install, runtime lookup OK");
        Installer.InstallFiles(previous, install, null, CancellationToken.None);
        Check(File.Exists(oldBackend) != File.Exists(backend), "Expected one previous backend");
        var previousBackend = File.Exists(oldBackend) ? oldBackend : backend;
        var previousVersion = Version(previousBackend);
        var abort = new Abort();
        try
        {
            Installer.InstallFiles(current, install, abort, abort.Source.Token);
            throw new InvalidOperationException("Cancellation ignored");
        }
        catch (OperationCanceledException) { }
        Check(File.Exists(oldBackend) != File.Exists(backend) && Directory.GetDirectories(root).Length == 2,
              "Cancelled files left behind");
        Check(Version(previousBackend) == previousVersion, "Cancellation replaced previous backend");
        Console.WriteLine("Cancellation kept previous version OK");
        Installer.InstallFiles(current, install, null, CancellationToken.None);
        Check(!File.Exists(oldBackend), "Stale one-file backend");
        Check(Version(backend) == currentVersion, "Upgrade did not install current backend");
        Console.WriteLine("Upgrade and dependencies OK");
        if (args.Length == 3) Repair(backend, args[2], root);
        var targets = Installer.UninstallDirectories(install, settings, false);
        Check(targets.SequenceEqual(new[] {install}) &&
              Installer.UninstallDirectories(install, settings, true).SequenceEqual(new[] {install, settings}),
              "Uninstall data selection");
        Check(Path.GetFullPath(install) == Path.Combine(root, "app") && Directory.GetParent(install).FullName == root,
              "Unexpected uninstall destination");
        Directory.Delete(install, true);
        Check(!Directory.Exists(install) && File.ReadAllText(font) == "fixture" && File.ReadAllText(config) == "{}",
              "User data was modified");
        Console.WriteLine("Isolated application removal with user fonts and settings retained OK");
    }
}
