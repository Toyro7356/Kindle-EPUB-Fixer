using Microsoft.UI.Windowing;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.Graphics;

namespace KindleEpubFixer.WinUI.Views;

public sealed partial class SourceLoginWindow : Window
{
    internal WebView2 Browser => BrowserView;
    internal TextBlock Status => LoginStatus;
    internal Button Capture => CaptureButton;
    internal Button Alternate => AlternateButton;

    internal SourceLoginWindow(MainWindow parent, ElementTheme theme, string title, string? alternateAction)
    {
        InitializeComponent();
        Title = title;
        LayoutRoot.RequestedTheme = theme;
        MainWindow.SetWindowIcon(AppWindow, theme);
        AppWindow.TitleBar.PreferredTheme = theme == ElementTheme.Dark ? TitleBarTheme.Dark : TitleBarTheme.Light;
        AlternateButton.Content = alternateAction;
        AlternateButton.Visibility = alternateAction is null ? Visibility.Collapsed : Visibility.Visible;

        var owner = parent.AppWindow;
        var display = DisplayArea.GetFromWindowId(owner.Id, DisplayAreaFallback.Nearest);
        var workArea = display.WorkArea;
        workArea.X += display.OuterBounds.X;
        workArea.Y += display.OuterBounds.Y;
        var scale = ((FrameworkElement)parent.Content).XamlRoot.RasterizationScale;
        int Scale(int value) => (int)Math.Round(value * scale);
        var margin = Scale(24);
        var width = Math.Min(Scale(1160), workArea.Width - 2 * margin);
        var height = Math.Min(Scale(830), workArea.Height - 2 * margin);
        var x = Math.Clamp(owner.Position.X + (owner.Size.Width - width) / 2, workArea.X, workArea.X + workArea.Width - width);
        var y = Math.Clamp(owner.Position.Y + (owner.Size.Height - height) / 2, workArea.Y, workArea.Y + workArea.Height - height);
        AppWindow.MoveAndResize(new RectInt32(x, y, width, height));
        if (AppWindow.Presenter is OverlappedPresenter presenter)
        {
            presenter.PreferredMinimumWidth = Math.Min(Scale(500), width);
            presenter.PreferredMinimumHeight = Math.Min(Scale(360), height);
        }

        parent.Closed += Parent_Closed;
        Closed += (_, _) =>
        {
            parent.Closed -= Parent_Closed;
            BrowserView.Close();
        };
    }

    private void Parent_Closed(object sender, WindowEventArgs args) => Close();

    private void Close_Click(object sender, RoutedEventArgs e) => Close();
}
