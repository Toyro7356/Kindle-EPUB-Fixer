using KindleEpubFixer.WinUI.Services;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;

namespace KindleEpubFixer.WinUI.Views;

public sealed partial class ConversionPage
{
    private sealed record VolumeSelection(IReadOnlyList<string> Ids, bool Split,
        IReadOnlyDictionary<string, bool> FrontMatter, string Title, IReadOnlyDictionary<string, string> Labels);

    private sealed record VolumeRow(SourceVolume Volume, CheckBox Include, TextBox Label, ComboBox FrontMatter)
    {
        public bool Selected => Include.IsChecked == true;
        public string Name => Label.Text.Trim();
        public string FullName => Volume.ParentPath.Length > 0 && Name.Length > 0 ? Volume.ParentPath + " " + Name : Name;
    }

    private async Task<VolumeSelection?> ChooseVolumesAsync(SourceCatalog catalog, string currentTitle)
    {
        var flat = catalog.Volumes.Count == 0;
        var single = catalog.Volumes.Count <= 1;
        var title = new TextBox
        {
            Header = "导出书名",
            Text = string.IsNullOrWhiteSpace(currentTitle) ? catalog.Title : currentTitle,
            PlaceholderText = "请填写书名",
            TextWrapping = TextWrapping.Wrap,
            MaxHeight = 116,
        };
        ToolTipService.SetToolTip(title, $"原书名：{catalog.OriginalTitle}");
        var mode = new ComboBox { HorizontalAlignment = HorizontalAlignment.Stretch };
        AutomationProperties.SetName(mode, "导出方式");
        mode.Items.Add("合并成一个 EPUB");
        mode.Items.Add("每卷各生成一个 EPUB");
        mode.SelectedIndex = !single && IsLightNovel ? 1 : 0;
        var selectAll = new Button { Content = "全选" };
        var clearAll = new Button { Content = "取消全选" };
        var actions = new Grid
        {
            ColumnSpacing = 8,
            Visibility = single ? Visibility.Collapsed : Visibility.Visible,
            ColumnDefinitions =
            {
                new ColumnDefinition(),
                new ColumnDefinition { Width = GridLength.Auto },
                new ColumnDefinition { Width = GridLength.Auto },
            },
            Children = { mode, selectAll, clearAll },
        };
        Grid.SetColumn(selectAll, 1);
        Grid.SetColumn(clearAll, 2);
        var choices = new StackPanel { Spacing = 12, Padding = new Thickness(0, 0, 12, 0) };
        var info = new TextBlock
        {
            Text = $"原书名 · {catalog.OriginalTitle}\n建议书名 · {catalog.Title}\n{catalog.Evidence}",
            Style = (Style)Application.Current.Resources["SecondaryTextStyle"],
            TextWrapping = TextWrapping.Wrap,
            IsTextSelectionEnabled = true,
        };
        choices.Children.Add(info);
        var preview = new TextBlock { TextWrapping = TextWrapping.Wrap, MaxLines = 3, TextTrimming = TextTrimming.CharacterEllipsis };
        var hint = new TextBlock { TextWrapping = TextWrapping.Wrap, Style = (Style)Application.Current.Resources["SecondaryTextStyle"] };
        var dialog = new ContentDialog
        {
            XamlRoot = XamlRoot,
            RequestedTheme = ActualTheme,
            Title = flat ? $"核对书名 · {catalog.ChapterCount} 章" : "选择分卷与书名",
            Content = new StackPanel
            {
                Spacing = 10,
                Children =
                {
                    title,
                    actions,
                    new ScrollViewer
                    {
                        MaxHeight = 265,
                        HorizontalScrollMode = ScrollMode.Disabled,
                        HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
                        VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
                        HorizontalContentAlignment = HorizontalAlignment.Stretch,
                        Content = choices,
                    },
                    preview,
                    hint,
                },
            },
            PrimaryButtonText = "开始转制",
            CloseButtonText = "取消",
        };

        var rows = new List<VolumeRow>();
        void UpdatePreview()
        {
            var selected = rows.Where(row => row.Selected).ToArray();
            selectAll.IsEnabled = selected.Length < rows.Count;
            clearAll.IsEnabled = selected.Length > 0;
            var missing = selected.Length > 1 && selected.Any(row => row.Name.Length == 0);
            var duplicate = selected.Select(row => row.FullName).Distinct(StringComparer.OrdinalIgnoreCase).Count() < selected.Length;
            var name = title.Text.Trim();
            dialog.IsPrimaryButtonEnabled = (flat || selected.Length > 0) && name.Length > 0 && !missing;
            var split = mode.SelectedIndex == 1 && selected.Length > 1;
            if ((split || selected.Length == 1) && selected[0].Name.Length > 0)
                name += " " + selected[0].FullName;
            preview.Text = dialog.IsPrimaryButtonEnabled
                ? (split ? $"共 {selected.Length} 本，首本书名 · " : "导出书名 · ") + name
                : "";
            preview.Visibility = dialog.IsPrimaryButtonEnabled ? Visibility.Visible : Visibility.Collapsed;
            hint.Text = string.IsNullOrWhiteSpace(title.Text) ? "请填写导出书名。"
                : missing ? "同时选择多卷时，请填写每卷的卷名。"
                : duplicate ? "所选卷名有重复，将依次加上 (2)、(3) 等后缀。也可手动区分版本。"
                : flat ? "章节按书源顺序导出。"
                : selected.Length == 0 ? "请先选择要导出的卷。"
                : selected.Length == 1 ? "卷名留空时只使用书名。"
                : split ? "书名和卷名会同时用于文件名和 EPUB 标题。"
                : "合并时仅用书名作为标题，卷名显示在目录中。";
            if (!flat && !IsLightNovel && !string.IsNullOrWhiteSpace(MaxChaptersBox.Text))
                hint.Text += split ? "章节范围将分别应用到每卷。" : "章节范围从所选内容的第一章起算。";
        }

        var updatingAll = false;
        void SelectAll(bool value)
        {
            updatingAll = true;
            foreach (var row in rows) row.Include.IsChecked = value;
            updatingAll = false;
            UpdatePreview();
        }

        foreach (var volume in catalog.Volumes)
        {
            var row = AddVolumeRow(choices, volume, single || !IsLightNovel, IsLightNovel);
            rows.Add(row);
            void SelectionChanged(object sender, RoutedEventArgs args)
            {
                row.Label.IsEnabled = row.FrontMatter.IsEnabled = row.Selected;
                if (!updatingAll) UpdatePreview();
            }
            row.Include.Checked += SelectionChanged;
            row.Include.Unchecked += SelectionChanged;
            row.Label.TextChanged += (_, _) => UpdatePreview();
        }
        selectAll.Click += (_, _) => SelectAll(true);
        clearAll.Click += (_, _) => SelectAll(false);
        mode.SelectionChanged += (_, _) => UpdatePreview();
        title.TextChanged += (_, _) => UpdatePreview();
        UpdatePreview();
        if (await dialog.ShowAsync() != ContentDialogResult.Primary)
            return null;

        var selected = rows.Where(row => row.Selected).ToArray();
        return new VolumeSelection(selected.Select(row => row.Volume.Id).ToArray(), mode.SelectedIndex == 1 && selected.Length > 1,
            selected.Where(row => IsLightNovel && row.FrontMatter.SelectedIndex > 0)
                .ToDictionary(row => row.Volume.Id, row => row.FrontMatter.SelectedIndex == 1),
            title.Text.Trim(), selected.Where(row => row.Name != row.Volume.ExportLabel)
                .ToDictionary(row => row.Volume.Id, row => row.Name));
    }

    private static VolumeRow AddVolumeRow(StackPanel choices, SourceVolume volume, bool selected, bool lightNovel)
    {
        var include = new CheckBox
        {
            IsChecked = selected,
            HorizontalAlignment = HorizontalAlignment.Stretch,
            Content = new TextBlock
            {
                Text = (volume.ParentPath.Length > 0 ? volume.ParentPath + " › " : "") +
                    $"{volume.Title}（{volume.ChapterCount} 章）",
                TextWrapping = TextWrapping.Wrap,
            },
        };
        var label = new TextBox
        {
            Text = volume.ExportLabel,
            PlaceholderText = "导出卷名",
            IsEnabled = selected,
            MinWidth = 48,
        };
        AutomationProperties.SetName(label, $"{volume.Title} 的导出卷名");
        var frontMatter = new ComboBox
        {
            Visibility = lightNovel ? Visibility.Visible : Visibility.Collapsed,
            IsEnabled = selected,
        };
        if (lightNovel)
        {
            frontMatter.Items.Add("自动识别卷首");
            frontMatter.Items.Add("首章作卷首");
            frontMatter.Items.Add("用站点资料");
            frontMatter.SelectedIndex = 0;
            AutomationProperties.SetName(frontMatter, $"{volume.Title} 的卷首设置");
        }
        var controls = new Grid
        {
            ColumnSpacing = 8,
            Margin = new Thickness(28, 0, 0, 0),
            ColumnDefinitions =
            {
                new ColumnDefinition { Width = GridLength.Auto },
                new ColumnDefinition(),
                new ColumnDefinition { Width = GridLength.Auto },
            },
            Children =
            {
                new TextBlock { Text = "卷名", VerticalAlignment = VerticalAlignment.Center },
                label,
                frontMatter,
            },
        };
        Grid.SetColumn(label, 1);
        Grid.SetColumn(frontMatter, 2);
        var detection = volume.Evidence;
        if (detection.Length == 0 && !volume.NumberDetected) detection = "未识别卷号";
        if (volume.FirstChapterTitle.Length > 0) detection += $"\n第一章 · {volume.FirstChapterTitle}";
        if (lightNovel && volume.FrontMatterEvidence.Length > 0)
            detection += "\n卷首 · " + volume.FrontMatterEvidence;
        choices.Children.Add(new StackPanel
        {
            Spacing = 4,
            Children =
            {
                include,
                controls,
                new TextBlock
                {
                    Text = detection.Trim(),
                    TextWrapping = TextWrapping.Wrap,
                    Margin = new Thickness(28, 0, 0, 0),
                    Style = (Style)Application.Current.Resources["SecondaryTextStyle"],
                    FontSize = 12,
                },
            },
        });
        return new VolumeRow(volume, include, label, frontMatter);
    }
}
