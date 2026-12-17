using KindleEpubFixer.WinUI.Services;
using KindleEpubFixer.WinUI.Views;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Windows.Graphics;

namespace KindleEpubFixer.WinUI;

public sealed partial class MainWindow : Window
{
    private HomePage? _homePage;
    private ConversionPage? _conversionPage;
    private SettingsPage? _settingsPage;
    private AboutPage? _aboutPage;

    internal SettingsStore Settings { get; } = new();

    public MainWindow()
    {
        Settings.LoadAppSettings();
        InitializeComponent();
        ExtendsContentIntoTitleBar = true;
        SetTitleBar(AppTitleBar);
        SystemBackdrop = new MicaBackdrop();
        ApplyTheme();

        RootLayout.ActualThemeChanged += (_, _) => UpdateIcon();
        UpdateIcon();
        RootLayout.Loaded += SetInitialWindowSize;
        RootNav.SelectedItem = HomeItem;
    }

    private void UpdateIcon()
    {
        var name = RootLayout.ActualTheme == ElementTheme.Dark ? "app-dark" : "app";
        var asset = Path.Combine(AppContext.BaseDirectory, "Assets", name);
        AppWindow.SetIcon(asset + ".ico");
        AppTitleBar.IconSource = new ImageIconSource
        {
            ImageSource = new Microsoft.UI.Xaml.Media.Imaging.BitmapImage(new Uri(asset + ".png")),
        };
    }

    private void SetInitialWindowSize(object sender, RoutedEventArgs e)
    {
        RootLayout.Loaded -= SetInitialWindowSize;
        var scale = RootLayout.XamlRoot.RasterizationScale;
        var workArea = DisplayArea.GetFromWindowId(AppWindow.Id, DisplayAreaFallback.Nearest).WorkArea;
        if (AppWindow.Presenter is OverlappedPresenter presenter)
        {
            presenter.PreferredMinimumWidth = Math.Min((int)Math.Round(560 * scale), workArea.Width);
            presenter.PreferredMinimumHeight = Math.Min((int)Math.Round(460 * scale), workArea.Height);
        }

        AppWindow.Resize(new SizeInt32(
            Math.Min((int)Math.Round(1120 * scale), (int)(workArea.Width * 0.9)),
            Math.Min((int)Math.Round(760 * scale), (int)(workArea.Height * 0.9))));
    }

    internal void ApplyTheme()
    {
        RootLayout.RequestedTheme = Settings.Theme switch
        {
            "light" => ElementTheme.Light,
            "dark" => ElementTheme.Dark,
            _ => ElementTheme.Default,
        };
        AppWindow.TitleBar.PreferredTheme = RootLayout.RequestedTheme switch
        {
            ElementTheme.Light => TitleBarTheme.Light,
            ElementTheme.Dark => TitleBarTheme.Dark,
            _ => TitleBarTheme.UseDefaultAppMode,
        };
    }

    private void RootNav_SelectionChanged(NavigationView sender, NavigationViewSelectionChangedEventArgs args)
    {
        if (args.SelectedItem is not NavigationViewItem { Tag: string tag })
        {
            return;
        }

        ContentHost.Content = tag switch
        {
            "Settings" => _settingsPage ??= new SettingsPage(this),
            "Conversion" => _conversionPage ??= new ConversionPage(this),
            "About" => _aboutPage ??= new AboutPage(),
            _ => _homePage ??= new HomePage(this),
        };
        _homePage?.RefreshOutputHint();
        _conversionPage?.RefreshOutputHint();
    }
}
