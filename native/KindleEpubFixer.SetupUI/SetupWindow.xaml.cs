using System.Diagnostics;
using System.Reflection;
using System.Runtime.InteropServices;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Animation;
using Microsoft.UI.Xaml.Media.Imaging;
using Microsoft.Win32;
using Windows.Graphics;
using Windows.System;
using Windows.UI.ViewManagement;
using WinRT.Interop;

namespace KindleEpubFixer.SetupUI;

public sealed partial class SetupWindow : Window
{
    private readonly Assembly _package;
    private readonly UISettings _ui = new();
    private string _installedPath;
    private bool _busy;
    private bool _update;
    private bool _browsing;
    private CancellationTokenSource _cancellation;

    public SetupWindow(Assembly package)
    {
        _package = package;
        InitializeComponent();
        ExtendsContentIntoTitleBar = true;
        SetTitleBar(Caption);
        SystemBackdrop = new MicaBackdrop();
        ConfigureWindow();
        UpdateIcon();
        Root.ActualThemeChanged += (_, _) => UpdateIcon();
        VersionText.Text = $"版本 {Installer.Version}   ·   Windows x64   ·   仅为当前用户安装";

        var previous = Registry.GetValue(@"HKEY_CURRENT_USER\" + Installer.UninstallRegistryKey,
            "InstallLocation", null) as string;
        Folder.Text = IsUpdate(previous) ? previous : Installer.DefaultInstallDirectory;
        RefreshDestination();
        if (_update)
        {
            Desktop.IsChecked = File.Exists(Installer.DesktopShortcutPath);
            StartMenu.IsChecked = File.Exists(Installer.StartMenuShortcutPath);
        }

        AppWindow.Closing += (_, args) => args.Cancel = _busy;
        Root.KeyDown += Root_KeyDown;
        ContentPanel.Loaded += ContentPanel_Loaded;
    }

    private void ConfigureWindow()
    {
        var handle = WindowNative.GetWindowHandle(this);
        if (AppWindow.Presenter is OverlappedPresenter presenter)
        {
            presenter.IsMaximizable = false;
            presenter.IsResizable = false;
        }
        if (OperatingSystem.IsWindowsVersionAtLeast(10, 0, 22000))
        {
            const int cornerPreference = 33;
            int round = 2;
            DwmSetWindowAttribute(handle, cornerPreference, ref round, sizeof(int));
        }

        var display = DisplayArea.GetFromWindowId(AppWindow.Id, DisplayAreaFallback.Nearest);
        var work = display.WorkArea;
        var scale = GetDpiForWindow(handle) / 96.0;
        int Scale(int value) => (int)Math.Round(value * scale);
        AppWindow.ResizeClient(new SizeInt32(Math.Min(Scale(600), work.Width - Scale(32)),
            Math.Min(Scale(438), work.Height - Scale(32))));
        AppWindow.Move(new PointInt32(
            display.OuterBounds.X + work.X + (work.Width - AppWindow.Size.Width) / 2,
            display.OuterBounds.Y + work.Y + (work.Height - AppWindow.Size.Height) / 2));
    }

    private void UpdateIcon()
    {
        var name = Root.ActualTheme == ElementTheme.Dark ? "app-dark" : "app";
        AppWindow.SetIcon(Path.Combine(AppContext.BaseDirectory, "Assets", name + ".ico"));
        Caption.IconSource = new ImageIconSource { ImageSource = new BitmapImage(new Uri($"ms-appx:///Assets/{name}.png")) };
        var logo = Root.ActualTheme == ElementTheme.Dark ? "reader-dark" : "reader-light";
        Logo.Source = new BitmapImage(new Uri($"ms-appx:///Assets/{logo}.png"));
    }

    private void ContentPanel_Loaded(object sender, RoutedEventArgs args)
    {
        ContentPanel.Loaded -= ContentPanel_Loaded;
        Enter(ContentPanel);
        Primary.Focus(FocusState.Programmatic);
    }

    private void Enter(FrameworkElement content)
    {
        if (!_ui.AnimationsEnabled) return;
        var translation = new TranslateTransform();
        content.RenderTransform = translation;
        var entrance = new Storyboard();
        void Add(DependencyObject target, string property, double from, double to, int milliseconds)
        {
            var animation = new DoubleAnimation
            {
                From = from, To = to,
                Duration = TimeSpan.FromMilliseconds(milliseconds),
                EasingFunction = new CubicEase { EasingMode = EasingMode.EaseOut },
                FillBehavior = FillBehavior.Stop,
            };
            Storyboard.SetTarget(animation, target);
            Storyboard.SetTargetProperty(animation, property);
            entrance.Children.Add(animation);
        }
        Add(translation, "Y", 16, 0, 300);
        Add(content, "Opacity", 0, 1, 210);
        entrance.Begin();
    }

    private static bool IsUpdate(string path) => !string.IsNullOrWhiteSpace(path) &&
        File.Exists(Path.Combine(path, Installer.AppExeName)) && File.Exists(Path.Combine(path, "Uninstall.exe"));

    private void Folder_TextChanging(TextBox sender, TextBoxTextChangingEventArgs args)
    {
        if (Primary is not null && !_busy && _installedPath is null) RefreshDestination();
    }

    private void RefreshDestination()
    {
        ErrorBar.IsOpen = false;
        var path = Environment.ExpandEnvironmentVariables(Folder.Text.Trim());
        _update = IsUpdate(path);
        Primary.Content = _update ? "更新" : "安装";
        Primary.IsEnabled = path.Length > 0;
        Hint.Text = _update ? "更新会关闭应用并替换此目录的全部内容。设置和导入的字体将保留。"
            : "请选择空文件夹。应用设置和导入的字体将单独保存。";
    }

    private async void Browse_Click(object sender, RoutedEventArgs args)
    {
        if (_busy || _browsing) return;
        _browsing = true;
        try
        {
            var picker = new Microsoft.Windows.Storage.Pickers.FolderPicker(AppWindow.Id);
            var folder = await picker.PickSingleFolderAsync();
            if (folder is not null) Folder.Text = folder.Path;
        }
        catch (Exception error) { ShowError("无法打开文件夹选择器", error); }
        finally { _browsing = false; }
    }

    private void Root_KeyDown(object sender, KeyRoutedEventArgs args)
    {
        if (_busy || _browsing) return;
        if (args.Key == VirtualKey.Escape)
        {
            args.Handled = true;
            Close();
        }
        else if (args.Key == VirtualKey.Enter && Primary.IsEnabled && args.OriginalSource is not Button)
        {
            args.Handled = true;
            Primary_Click(Primary, new RoutedEventArgs());
        }
    }

    private void Cancel_Click(object sender, RoutedEventArgs args)
    {
        if (_busy)
        {
            _cancellation?.Cancel();
            Cancel.IsEnabled = false;
            return;
        }
        if (!_busy && !_browsing) Close();
    }

    private async void Primary_Click(object sender, RoutedEventArgs args)
    {
        if (_busy || _browsing) return;
        if (_installedPath is not null)
        {
            try
            {
                Process.Start(new ProcessStartInfo(Path.Combine(_installedPath, Installer.AppExeName))
                {
                    WorkingDirectory = _installedPath
                });
                Close();
            }
            catch (Exception error) { ShowError("无法启动应用", error); }
            return;
        }

        var path = Folder.Text.Trim();
        var desktop = Desktop.IsChecked == true;
        var startMenu = StartMenu.IsChecked == true;
        _busy = true;
        Primary.IsEnabled = false;
        _cancellation = new CancellationTokenSource();
        ErrorBar.IsOpen = false;
        StageContent.MinHeight = Options.ActualHeight;
        Options.Visibility = Visibility.Collapsed;
        ProgressPanel.Visibility = Visibility.Visible;
        Status.Text = _update ? "正在更新" : "正在安装";
        Detail.Text = "正在准备应用文件…";
        Percent.Text = "";
        Progress.Value = 0;
        Progress.IsIndeterminate = true;
        Enter(ProgressPanel);
        var progress = new Progress<int>(value =>
        {
            if (!_busy || _installedPath is not null) return;
            if (value >= 95) Cancel.IsEnabled = false;
            Progress.IsIndeterminate = false;
            Progress.Value = value;
            Percent.Text = $"{value}%";
            Detail.Text = value < 95 ? "正在解压应用文件…" : "正在配置快捷方式…";
        });
        try
        {
            await Task.Run(() => Installer.Install(_package, path, desktop, startMenu, progress, _cancellation.Token));
            _installedPath = Path.GetFullPath(Environment.ExpandEnvironmentVariables(path));
            Progress.IsIndeterminate = false;
            Progress.Value = 100;
            Percent.Text = "100%";
            if (_ui.AnimationsEnabled) await Task.Delay(220);
            ProgressPanel.Visibility = Visibility.Collapsed;
            FinishedTitle.Text = _update ? "更新完成" : "安装完成";
            InstalledFolder.Text = _installedPath;
            FinishedPanel.Visibility = Visibility.Visible;
            Primary.Content = "启动应用";
            Cancel.Content = "关闭";
            Enter(FinishedPanel);
        }
        catch (Exception error)
        {
            Progress.IsIndeterminate = false;
            ProgressPanel.Visibility = Visibility.Collapsed;
            StageContent.MinHeight = 0;
            Options.Visibility = Visibility.Visible;
            Enter(Options);
            if (error is not OperationCanceledException)
                ShowError(_update ? "更新失败" : "安装失败", error);
        }
        finally
        {
            _busy = false;
            _cancellation.Dispose();
            _cancellation = null;
            Primary.IsEnabled = Cancel.IsEnabled = true;
            Primary.Focus(FocusState.Programmatic);
        }
    }

    private void ShowError(string title, Exception error)
    {
        ErrorBar.Title = title;
        ErrorBar.Message = error.Message;
        ErrorBar.IsOpen = true;
        DispatcherQueue.TryEnqueue(() => ErrorBar.StartBringIntoView());
    }

    [DllImport("user32.dll")]
    private static extern uint GetDpiForWindow(nint handle);

    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(nint handle, int attribute, ref int value, int size);
}
