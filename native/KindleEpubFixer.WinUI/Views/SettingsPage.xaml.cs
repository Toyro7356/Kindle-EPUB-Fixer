using System.Collections.ObjectModel;
using KindleEpubFixer.WinUI.Models;
using KindleEpubFixer.WinUI.Services;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.Storage.Pickers;
using WinRT.Interop;

namespace KindleEpubFixer.WinUI.Views;

public sealed partial class SettingsPage : UserControl
{
    private readonly MainWindow _window;
    private bool _loading = true;

    public SettingsPage(MainWindow window)
    {
        _window = window;
        InitializeComponent();
        ThemePicker.SelectedItem = ThemePicker.Items.OfType<ComboBoxItem>().First(item => Equals(item.Tag, window.Settings.Theme));
        FakeIpToggle.IsOn = window.Settings.AllowFakeIp;
        try
        {
            foreach (var alias in window.Settings.LoadAliases())
            {
                Aliases.Add(alias);
            }
        }
        catch (Exception ex)
        {
            ShowError("无法读取字体回退规则", ex);
        }
        _loading = false;
    }

    public ObservableCollection<FontAlias> Aliases { get; } = new();

    private void ThemePicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_loading || ThemePicker.SelectedItem is not ComboBoxItem { Tag: string theme })
        {
            return;
        }

        var previous = _window.Settings.Theme;
        _window.Settings.Theme = theme;
        try
        {
            _window.Settings.SaveAppSettings();
            _window.ApplyTheme();
        }
        catch (Exception ex)
        {
            _window.Settings.Theme = previous;
            _loading = true;
            ThemePicker.SelectedItem = ThemePicker.Items.OfType<ComboBoxItem>().First(item => Equals(item.Tag, previous));
            _loading = false;
            ShowError("无法保存应用主题", ex);
        }
    }

    private void FakeIpToggle_Toggled(object sender, RoutedEventArgs e)
    {
        if (_loading)
        {
            return;
        }

        var settings = _window.Settings;
        var previous = settings.AllowFakeIp;
        settings.AllowFakeIp = FakeIpToggle.IsOn;
        try
        {
            settings.SaveAppSettings();
            SettingsResult.IsOpen = false;
        }
        catch (Exception ex)
        {
            settings.AllowFakeIp = previous;
            _loading = true;
            FakeIpToggle.IsOn = previous;
            _loading = false;
            ShowError("无法保存 Fake IP 设置", ex);
        }
    }

    private async void AddFonts_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            var picker = new FileOpenPicker();
            foreach (var extension in new[] { ".ttf", ".otf", ".ttc", ".otc", ".woff", ".woff2" })
            {
                picker.FileTypeFilter.Add(extension);
            }

            InitializeWithWindow.Initialize(picker, WindowNative.GetWindowHandle(_window));
            var files = await picker.PickMultipleFilesAsync();
            foreach (var file in files)
            {
                var target = Path.Combine(AppPaths.UserFontsDirectory, file.Name);
                if (!string.Equals(file.Path, target, StringComparison.OrdinalIgnoreCase))
                {
                    File.Copy(file.Path, target, overwrite: true);
                }
            }

            if (files.Count > 0)
            {
                ShowResult("字体已导入", $"共 {files.Count} 个字体文件。", InfoBarSeverity.Success);
            }
        }
        catch (Exception ex)
        {
            ShowError("字体导入中断", ex);
        }
    }

    private async void AddAlias_Click(object sender, RoutedEventArgs e) => await EditAliasAsync(null);

    private async void EditAlias_Click(object sender, RoutedEventArgs e)
    {
        if (AliasList.SelectedItem is FontAlias alias)
        {
            await EditAliasAsync(alias);
        }
    }

    private async Task EditAliasAsync(FontAlias? alias)
    {
        var familyBox = new TextBox { Header = "原字体名", Text = alias?.Family ?? "", PlaceholderText = "例如：仿宋" };
        var fallbackBox = new TextBox { Header = "替代字体（用英文逗号分隔）", Text = alias?.Fallbacks ?? "", PlaceholderText = "例如：Zhuque Fangsong, serif" };
        var validation = new InfoBar { Severity = InfoBarSeverity.Warning, IsClosable = false };
        var panel = new StackPanel { Spacing = 12, Children = { familyBox, fallbackBox, validation } };
        var dialog = new ContentDialog
        {
            Title = alias is null ? "添加字体回退规则" : "编辑字体回退规则",
            Content = panel,
            PrimaryButtonText = "保存",
            CloseButtonText = "取消",
            DefaultButton = ContentDialogButton.Primary,
            RequestedTheme = ActualTheme,
            XamlRoot = XamlRoot,
        };
        dialog.PrimaryButtonClick += (_, args) =>
        {
            var family = familyBox.Text.Trim();
            var fallbacks = fallbackBox.Text.Split(',', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries);
            if (family.Length == 0 || fallbacks.Length == 0)
            {
                validation.Title = "请填写原字体名和至少一个替代字体";
                validation.IsOpen = true;
                args.Cancel = true;
                return;
            }
            if (Aliases.Any(other => other != alias && string.Equals(other.Family, family, StringComparison.OrdinalIgnoreCase)))
            {
                validation.Title = "此字体已有回退规则";
                validation.IsOpen = true;
                args.Cancel = true;
                return;
            }

            var updated = new FontAlias(family, string.Join(", ", fallbacks));
            var next = alias is null ? Aliases.Append(updated) : Aliases.Select(item => item == alias ? updated : item);
            if (!TrySaveAliases(next))
            {
                validation.Title = SettingsResult.Title;
                validation.Message = SettingsResult.Message;
                validation.IsOpen = true;
                args.Cancel = true;
                return;
            }

            if (alias is null)
            {
                Aliases.Add(updated);
            }
            else
            {
                alias.Family = updated.Family;
                alias.Fallbacks = updated.Fallbacks;
            }
        };
        await dialog.ShowAsync();
    }

    private void DeleteAlias_Click(object sender, RoutedEventArgs e)
    {
        if (AliasList.SelectedItem is FontAlias alias && TrySaveAliases(Aliases.Where(item => item != alias)))
        {
            Aliases.Remove(alias);
        }
    }

    private void AliasList_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        EditAliasButton.IsEnabled = AliasList.SelectedItem is FontAlias;
        DeleteAliasButton.IsEnabled = EditAliasButton.IsEnabled;
    }

    private bool TrySaveAliases(IEnumerable<FontAlias> aliases)
    {
        try
        {
            _window.Settings.SaveAliases(aliases);
            SettingsResult.IsOpen = false;
            return true;
        }
        catch (Exception ex)
        {
            ShowError("无法保存字体回退规则", ex);
            return false;
        }
    }

    private void ShowError(string title, Exception ex) => ShowResult(title, ex.Message, InfoBarSeverity.Error);

    private void ShowResult(string title, string message, InfoBarSeverity severity)
    {
        SettingsResult.Title = title;
        SettingsResult.Message = message;
        SettingsResult.Severity = severity;
        SettingsResult.IsOpen = true;
    }
}
