using System.Reflection;
using Microsoft.UI.Xaml;

namespace KindleEpubFixer.SetupUI;

public partial class App : Application
{
    private SetupWindow _window;

    public App() => InitializeComponent();

    protected override void OnLaunched(LaunchActivatedEventArgs args)
    {
        var command = Environment.GetCommandLineArgs();
        if (command.Length != 2 || !Path.IsPathFullyQualified(command[1]))
        {
            Environment.ExitCode = 1;
            Exit();
            return;
        }

        var package = Assembly.LoadFile(command[1]);
        _window = new SetupWindow(package);
        _window.Activate();
    }
}
