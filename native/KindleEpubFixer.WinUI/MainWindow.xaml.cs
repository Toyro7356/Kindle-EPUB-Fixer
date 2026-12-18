using KindleEpubFixer.WinUI.Services;
using KindleEpubFixer.WinUI.Views;
using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Animation;
using Microsoft.UI.Xaml.Media.Imaging;
using Windows.Foundation;
using Windows.UI.ViewManagement;

namespace KindleEpubFixer.WinUI;

public sealed partial class MainWindow : Window
{
    private HomePage? _homePage;
    private ConversionPage? _conversionPage;
    private SettingsPage? _settingsPage;
    private AboutPage? _aboutPage;
    private Storyboard? _paneTransition;

    internal SettingsStore Settings { get; } = new();

    public MainWindow()
    {
        Settings.LoadAppSettings();
        InitializeComponent();
        ExtendsContentIntoTitleBar = true;
        SetTitleBar(AppTitleBar);
        SystemBackdrop = new MicaBackdrop();
        ApplyTheme();

        RootLayout.ActualThemeChanged += (_, _) =>
        {
            UpdateIcon();
            UpdateTitleBarTheme();
        };
        UpdateIcon();
        RootNav.Loaded += (_, _) => SetPaneLayout(RootNav.IsPaneOpen, false);
        RootNav.DisplayModeChanged += (_, _) => SetPaneLayout(RootNav.IsPaneOpen, false);
        RootNav.PaneOpening += (_, _) => SetPaneLayout(true, RootNav.IsLoaded);
        RootNav.PaneClosing += (_, _) => SetPaneLayout(false, RootNav.IsLoaded);
        RootNav.PaneClosed += (_, _) => Canvas.SetZIndex(RootNav, 0);
        Closed += (_, _) =>
        {
            _paneTransition?.Stop();
            _homePage?.CancelForShutdown();
            _conversionPage?.CancelForShutdown();
        };
        RootNav.SelectedItem = HomeItem;
        WindowPlacement.Initialize(AppWindow);
    }

    private void SetPaneLayout(bool open, bool animate)
    {
        var inline = RootNav.DisplayMode == NavigationViewDisplayMode.Expanded;
        var width = inline && open ? RootNav.OpenPaneLength : RootNav.CompactPaneLength;
        if (!inline && open) Canvas.SetZIndex(RootNav, 1);
        else if (inline || !animate) Canvas.SetZIndex(RootNav, 0);

        var current = PaneSpace.Width;
        _paneTransition?.Stop();
        _paneTransition = null;
        PaneSpace.Width = width;
        if (!inline || !animate || Math.Abs(current - width) < 0.5 || !new UISettings().AnimationsEnabled) return;

        var animation = new DoubleAnimationUsingKeyFrames { EnableDependentAnimation = true, FillBehavior = FillBehavior.Stop };
        animation.KeyFrames.Add(new LinearDoubleKeyFrame { KeyTime = TimeSpan.Zero, Value = current });
        animation.KeyFrames.Add(new SplineDoubleKeyFrame
        {
            KeyTime = TimeSpan.FromMilliseconds(200),
            KeySpline = new KeySpline { ControlPoint1 = new Point(0, 0.35), ControlPoint2 = new Point(0.15, 1) },
            Value = width
        });
        Storyboard.SetTarget(animation, PaneSpace);
        Storyboard.SetTargetProperty(animation, "Width");
        _paneTransition = new Storyboard();
        _paneTransition.Children.Add(animation);
        _paneTransition.Begin();
    }

    private void UpdateIcon()
    {
        var theme = RootLayout.RequestedTheme == ElementTheme.Default ? RootLayout.ActualTheme : RootLayout.RequestedTheme;
        var name = theme == ElementTheme.Dark ? "app-dark" : "app";
        SetWindowIcon(AppWindow, theme);
        AppTitleBar.IconSource = new ImageIconSource
        {
            ImageSource = new BitmapImage
            {
                CreateOptions = BitmapCreateOptions.IgnoreImageCache,
                UriSource = new Uri($"ms-appx:///Assets/{name}.png"),
            },
        };
    }

    internal static void SetWindowIcon(AppWindow window, ElementTheme theme)
    {
        var file = theme == ElementTheme.Dark ? "app-dark.ico" : "app.ico";
        window.SetIcon(Path.Combine(AppContext.BaseDirectory, "Assets", file));
    }

    internal void ApplyTheme()
    {
        RootLayout.RequestedTheme = Settings.Theme switch
        {
            "light" => ElementTheme.Light,
            "dark" => ElementTheme.Dark,
            _ => ElementTheme.Default,
        };
        UpdateTitleBarTheme();
    }

    private void UpdateTitleBarTheme()
    {
        var theme = RootLayout.RequestedTheme == ElementTheme.Default ? RootLayout.ActualTheme : RootLayout.RequestedTheme;
        AppWindow.TitleBar.PreferredTheme = theme switch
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

        if (ContentHost.Content is not null && ContentHost.ContentTransitions is not { Count: > 0 })
        {
            ContentHost.ContentTransitions = new TransitionCollection
            {
                new EntranceThemeTransition { FromHorizontalOffset = 18 },
            };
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
