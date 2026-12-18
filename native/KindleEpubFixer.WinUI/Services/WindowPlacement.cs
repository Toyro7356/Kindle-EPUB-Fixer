using System.Runtime.InteropServices;
using Microsoft.UI;
using Microsoft.UI.Windowing;
using Windows.Graphics;

namespace KindleEpubFixer.WinUI.Services;

internal sealed record WindowPlacement(int Left, int Top, int Width, int Height, int Dpi, bool Maximized)
{
    private const int EffectiveDpi = 0;
    private const int ShowNormal = 1;
    private const int ShowMaximized = 3;
    private const int RestoreToMaximized = 0x0002;
    private const int ResizeFrameWidth = 32;
    private const int PaddedBorderWidth = 92;

    private RectInt32 Bounds => new(Left, Top, Width, Height);

    internal static void Initialize(AppWindow window)
    {
        if (window.Presenter is not OverlappedPresenter presenter)
        {
            return;
        }

        var saved = SettingsStore.LoadWindowPlacement();
        if (saved is not { Width: > 0, Height: > 0, Dpi: >= 48 and <= 960 } ||
            saved.Left > int.MaxValue - saved.Width || saved.Top > int.MaxValue - saved.Height)
        {
            saved = null;
        }

        var previousDisplay = saved is null ? null : DisplayArea.GetFromRect(saved.Bounds, DisplayAreaFallback.None);
        var display = previousDisplay ?? DisplayArea.GetFromWindowId(window.Id, DisplayAreaFallback.Nearest);
        var work = display.WorkArea;
        var origin = display.OuterBounds;
        work.X += origin.X;
        work.Y += origin.Y;
        var dpi = DisplayDpi(display);
        var bounds = GetBounds(saved, previousDisplay is not null, work, dpi, out var minimum);
        presenter.PreferredMinimumWidth = minimum.Width;
        presenter.PreferredMinimumHeight = minimum.Height;
        window.MoveAndResize(bounds);
        if (saved?.Maximized == true)
        {
            presenter.Maximize();
        }

        window.Closing += (sender, _) => Save(sender);
    }

    private static RectInt32 GetBounds(WindowPlacement? saved, bool restorePosition, RectInt32 work, int dpi,
        out SizeInt32 minimum)
    {
        int Scale(int value) => (int)Math.Round(value * dpi / 96.0);
        minimum = new SizeInt32(Math.Min(Scale(560), work.Width), Math.Min(Scale(460), work.Height));
        if (restorePosition && saved is not null && saved.Dpi == dpi &&
            saved.Width >= minimum.Width && saved.Height >= minimum.Height)
        {
            var frame = GetSystemMetricsForDpi(ResizeFrameWidth, dpi) + GetSystemMetricsForDpi(PaddedBorderWidth, dpi);
            if (saved.Left >= work.X - frame && saved.Top >= work.Y &&
                saved.Left + saved.Width <= work.X + work.Width + frame &&
                saved.Top + saved.Height <= work.Y + work.Height + frame)
            {
                return saved.Bounds;
            }
        }

        var width = (int)Math.Clamp(saved is null ? Math.Min(Scale(1120), work.Width * 0.9)
            : Math.Round(saved.Width * (double)dpi / saved.Dpi), minimum.Width, work.Width);
        var height = (int)Math.Clamp(saved is null ? Math.Min(Scale(760), work.Height * 0.9)
            : Math.Round(saved.Height * (double)dpi / saved.Dpi), minimum.Height, work.Height);
        if (!restorePosition || saved is null)
        {
            return new RectInt32(work.X + (work.Width - width) / 2, work.Y + (work.Height - height) / 2, width, height);
        }

        return new RectInt32(Math.Clamp(saved.Left, work.X, work.X + work.Width - width),
            Math.Clamp(saved.Top, work.Y, work.Y + work.Height - height), width, height);
    }

    private static int DisplayDpi(DisplayArea display)
    {
        var monitor = Win32Interop.GetMonitorFromDisplayId(display.DisplayId);
        return GetDpiForMonitor(monitor, EffectiveDpi, out var dpi, out _) == 0 && dpi > 0 ? dpi : 96;
    }

    private static void Save(AppWindow window)
    {
        var placement = new NativePlacement { Length = Marshal.SizeOf<NativePlacement>() };
        if (!GetWindowPlacement(Win32Interop.GetWindowFromWindowId(window.Id), ref placement))
        {
            return;
        }

        var display = DisplayArea.GetFromWindowId(window.Id, DisplayAreaFallback.Nearest);
        if (placement.ShowCommand == ShowNormal)
        {
            var position = window.Position;
            var size = window.Size;
            SettingsStore.SaveWindowPlacement(new WindowPlacement(
                position.X, position.Y, size.Width, size.Height, DisplayDpi(display), false));
            return;
        }

        var inset = display.WorkArea;
        var maximized = placement.ShowCommand == ShowMaximized || (placement.Flags & RestoreToMaximized) != 0;
        SettingsStore.SaveWindowPlacement(new WindowPlacement(
            placement.Left + inset.X, placement.Top + inset.Y,
            placement.Right - placement.Left, placement.Bottom - placement.Top, DisplayDpi(display), maximized));
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct NativePlacement
    {
        internal int Length, Flags, ShowCommand;
        internal PointInt32 MinPosition, MaxPosition;
        internal int Left, Top, Right, Bottom;
    }

    [DllImport("user32.dll")]
    private static extern bool GetWindowPlacement(nint window, ref NativePlacement placement);

    [DllImport("user32.dll")]
    private static extern int GetSystemMetricsForDpi(int index, int dpi);

    [DllImport("shcore.dll")]
    private static extern int GetDpiForMonitor(nint monitor, int type, out int dpiX, out int dpiY);
}
