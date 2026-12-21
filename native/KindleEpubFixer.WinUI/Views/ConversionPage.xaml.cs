using KindleEpubFixer.WinUI.Services;
using Microsoft.UI.Dispatching;
using Windows.ApplicationModel.DataTransfer;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using System.Text.Json;
using System.Text.RegularExpressions;
using Windows.Storage.Pickers;
using WinRT.Interop;

namespace KindleEpubFixer.WinUI.Views;

public sealed partial class ConversionPage : UserControl
{
    private static readonly SourceConfig EsjzoneConfig = new(
        "esjzone",
        "ESJZone",
        "https://www.esjzone.cc/detail/...",
        "https://www.esjzone.cc/my/profile.html",
        "https://www.esjzone.one/my/profile.html",
        ["https://www.esjzone.cc/", "https://www.esjzone.one/"],
        ["esjzone.cc", "www.esjzone.cc", "esjzone.one", "www.esjzone.one"]);

    private static readonly SourceConfig MasiroConfig = new(
        "masiro",
        "Masiro",
        "https://masiro.me/admin/novelView?novel_id=...",
        "https://masiro.me/admin",
        null,
        ["https://masiro.me/", "https://www.masiro.me/", "https://masi.ro/", "https://www.masi.ro/"],
        ["masiro.me", "www.masiro.me", "masi.ro", "www.masi.ro"]);

    private static readonly SourceConfig LightNovelConfig = new(
        "lightnovel",
        "轻之国度",
        "https://www.lightnovel.fun/cn/book/...",
        "https://www.lightnovel.fun/",
        null,
        ["https://www.lightnovel.fun/"],
        ["lightnovel.fun", "www.lightnovel.fun"]);

    private static readonly string[] LightNovelSessionCookies =
        ["lk_security_key", "security_key", "lkSecurityKey", "pc_security_key"];

    private readonly MainWindow _window;
    private CancellationTokenSource? _cancellation;
    private string? _lastOutput;
    private SourceLoginWindow? _loginWindow;
    private readonly DispatcherQueueTimer _logTimer;
    private readonly Queue<string> _logLines = new();
    private SourceConfig? _source;
    private readonly Dictionary<string, SourceDraft> _drafts = new();

    private bool IsMasiro => _source == MasiroConfig;
    private bool IsLightNovel => _source == LightNovelConfig;
    private bool _loading = true;

    public ConversionPage(MainWindow window)
    {
        _window = window;
        InitializeComponent();
        _logTimer = DispatcherQueue.CreateTimer();
        _logTimer.Interval = TimeSpan.FromMilliseconds(150);
        _logTimer.Tick += (_, _) => FlushLog();
        _loading = false;
        SourcePicker.SelectedIndex = 0;
        RefreshOutputHint();
    }

    internal void CancelForShutdown()
    {
        _cancellation?.Cancel();
        _loginWindow?.Close();
    }

    private void SourcePicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_loading || SourcePicker.SelectedIndex < 0)
        {
            return;
        }

        if (_source is not null)
        {
            _drafts[_source.SourceId] = new(UrlBox.Text, MaxChaptersBox.Text, CookieBox.Password, UserAgentBox.Text, RememberCookieBox.IsChecked == true);
        }

        _loading = true;
        _source = SourcePicker.SelectedIndex switch { 1 => MasiroConfig, 2 => LightNovelConfig, _ => EsjzoneConfig };
        var settings = _window.Settings;
        if (!_drafts.TryGetValue(_source.SourceId, out var draft))
        {
            draft = _source.SourceId switch
            {
                "masiro" => new("", "", settings.MasiroCookie, settings.MasiroUserAgent, settings.RememberMasiroCookie),
                "lightnovel" => new("", "", settings.LightNovelCookie, "", settings.RememberLightNovelCookie),
                _ => new("", "", settings.EsjzoneCookie, "", settings.RememberEsjzoneCookie),
            };
        }
        UrlBox.Text = draft.Url;
        UrlBox.PlaceholderText = _source.UrlPlaceholder;
        MaxChaptersBox.Text = draft.Chapters;
        MaxChaptersBox.Visibility = IsLightNovel ? Visibility.Collapsed : Visibility.Visible;
        CookieBox.Password = draft.Cookie;
        UserAgentBox.Text = draft.UserAgent;
        RememberCookieBox.IsChecked = draft.Remember;
        LoginTitle.Text = $"登录 {_source.DisplayName}";
        LoginHint.Text = IsMasiro ? "使用网页登录以同步账户和浏览器信息。" : "有登录要求的章节可在这里登录。";
        StartButton.Content = IsLightNovel ? "读取卷目录并转制" : "开始转制";
        UserAgentBox.Visibility = IsMasiro ? Visibility.Visible : Visibility.Collapsed;
        AutoPurchaseBox.Visibility = UserAgentBox.Visibility;
        AutoPurchaseBox.IsChecked = false;
        AccountSettings.IsExpanded = false;
        ResultBar.IsOpen = false;
        _lastOutput = null;
        LogPanel.Visibility = Visibility.Collapsed;
        _loading = false;
        UpdateStartButton();
    }

    public void RefreshOutputHint()
    {
        var directory = _window.Settings.DefaultOutputDirectory;
        OutputDirBox.PlaceholderText = string.IsNullOrWhiteSpace(directory) ? "默认保存到「转换后」文件夹" : directory;
    }

    private async void BrowseOutput_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            var picker = new FolderPicker();
            picker.FileTypeFilter.Add("*");
            InitializeWithWindow.Initialize(picker, WindowNative.GetWindowHandle(_window));

            var folder = await picker.PickSingleFolderAsync();
            if (folder is not null)
            {
                OutputDirBox.Text = folder.Path;
            }
        }
        catch (Exception ex)
        {
            ShowResult("无法打开文件夹选择器", ex.Message, InfoBarSeverity.Error);
        }
    }

    private async void StartButton_Click(object sender, RoutedEventArgs e)
    {
        if (_cancellation is not null)
        {
            return;
        }
        var url = UrlBox.Text.Trim();
        var source = _source!;
        if (!IsSupportedSourceUrl(url, source))
        {
            ShowResult("书籍地址无效", $"请粘贴 {source.DisplayName} 的书籍详情页地址。", InfoBarSeverity.Warning);
            UrlBox.Focus(FocusState.Programmatic);
            return;
        }
        if (!TryGetChapterSelection(out var maxChapters, out var chapterStart, out var chapterEnd))
        {
            ShowResult("章节范围无效", "请输入章节数（例如 10）或起止章节（例如 1-10）。", InfoBarSeverity.Warning);
            MaxChaptersBox.Focus(FocusState.Programmatic);
            return;
        }
        if (!SaveCookiePreference())
        {
            return;
        }

        using var cancellation = new CancellationTokenSource();
        _cancellation = cancellation;
        _lastOutput = null;
        ResultBar.IsOpen = false;
        _logLines.Clear();
        LogText.Text = "开始转制后会在此显示日志。";
        CopyLogButton.IsEnabled = false;
        LogPanel.Visibility = Visibility.Visible;
        LogPanel.IsExpanded = false;
        StatusText.Text = "正在读取书籍信息…";
        CancelButton.IsEnabled = true;
        UpdateStartButton();

        try
        {
            var directory = OutputDirBox.Text.Trim();
            if (directory.Length > 0 && (!Path.IsPathFullyQualified(directory) || File.Exists(directory)))
            {
                throw new ArgumentException("请填写完整的输出文件夹路径，或使用「浏览…」选择。");
            }

            var backend = new BackendRunner(_window.Settings.AllowFakeIp);
            var cookie = CookieBox.Password;
            var userAgent = IsMasiro ? UserAgentBox.Text.Trim() : "";
            IReadOnlyList<string> volumeIds = [];
            IReadOnlyDictionary<string, bool> frontMatterOverrides = new Dictionary<string, bool>();
            var splitVolumes = false;
            if (IsLightNovel)
            {
                StatusText.Text = "正在读取卷目录…";
                var catalog = await backend.ReadNovelCatalogAsync(source.SourceId, url, cookie, userAgent, cancellation.Token);
                cancellation.Token.ThrowIfCancellationRequested();
                if (catalog.ResourcePosts is not null)
                {
                    var posts = catalog.ResourcePosts;
                    while (true)
                    {
                        var selectedPosts = await ShowResourcePostsAsync(posts, !string.IsNullOrWhiteSpace(cookie));
                        if (selectedPosts.Count == 0)
                        {
                            break;
                        }
                        StatusText.Text = "正在查询解锁费用…";
                        var quote = await backend.PreviewLightNovelPurchaseAsync(url, cookie, [], false, selectedPosts, cancellation.Token);
                        if (!await ConfirmLightNovelPurchaseAsync(quote))
                        {
                            continue;
                        }
                        StatusText.Text = "正在解锁 EPUB 资源…";
                        var refreshed = await backend.UnlockLightNovelResourcesAsync(
                            url, cookie, selectedPosts, quote.TotalCost, quote.ChapterCount, message => AppendLog(message), cancellation.Token);
                        posts = refreshed.ResourcePosts ?? throw new InvalidOperationException("资源目录已变化，请重新读取。");
                    }
                    return;
                }
                var selection = await ChooseVolumesAsync(catalog.Volumes);
                if (selection is null)
                {
                    return;
                }
                (volumeIds, splitVolumes, frontMatterOverrides) = selection.Value;
            }

            var autoPurchase = IsMasiro && AutoPurchaseBox.IsChecked == true;
            int? approvedCost = null;
            int? approvedCount = null;
            if (IsLightNovel)
            {
                StatusText.Text = "正在查询所选卷的阅读权限…";
                var quote = await backend.PreviewLightNovelPurchaseAsync(url, cookie, volumeIds, splitVolumes, [], cancellation.Token);
                if (quote.ChapterCount > 0)
                {
                    if (!await ConfirmLightNovelPurchaseAsync(quote))
                    {
                        return;
                    }
                    autoPurchase = true;
                    approvedCost = quote.TotalCost;
                    approvedCount = quote.ChapterCount;
                }
            }
            else if (autoPurchase)
            {
                StatusText.Text = "正在查询付费章节和所需金币…";
                var plan = await backend.PreviewMasiroPurchaseAsync(url, cookie, userAgent,
                    maxChapters, chapterStart, chapterEnd, cancellation.Token);
                if (plan.AccountBalance is int balance && plan.TotalCost > balance)
                {
                    ShowResult("金币不足", $"需要 {plan.TotalCost} 金币，账户余额 {balance} 金币。", InfoBarSeverity.Warning);
                    return;
                }
                if (plan.TotalCost > 0 && !await ConfirmPurchaseAsync(plan))
                {
                    ShowResult("已取消本次转制", "未发起章节购买。", InfoBarSeverity.Informational);
                    return;
                }
                approvedCost = plan.TotalCost;
                approvedCount = plan.ChapterCount;
            }

            var hasWarnings = false;
            string? partialDetails = null;
            var outputs = await backend.BuildNovelAsync(
                source.SourceId,
                url,
                directory.Length == 0 ? _window.Settings.DefaultOutputDirectory : directory,
                cookie,
                userAgent,
                autoPurchase,
                approvedCost,
                approvedCount,
                maxChapters,
                chapterStart,
                chapterEnd,
                volumeIds,
                splitVolumes,
                frontMatterOverrides,
                message =>
                {
                    var entry = AppendLog(message);
                    hasWarnings |= ConversionLog.IsWarning(message)
                        && !message.StartsWith("[Warning] Chapter failed, retrying:", StringComparison.Ordinal);
                    if (!cancellation.IsCancellationRequested && message.StartsWith("Reading chapter ", StringComparison.Ordinal))
                    {
                        StatusText.Text = entry;
                    }
                },
                progress =>
                {
                    partialDetails ??= progress.PartialDetails;
                    if (!cancellation.IsCancellationRequested && progress.Progress < 100 && !string.IsNullOrWhiteSpace(progress.Status))
                    {
                        StatusText.Text = progress.Status;
                    }
                },
                cancellation.Token);

            _lastOutput = outputs[0];
            var resultTitle = outputs.Count == 1 ? "EPUB 已保存" : $"已保存 {outputs.Count} 个 EPUB";
            foreach (var path in outputs)
            {
                AppendLog($"已保存 {path}");
            }
            if (partialDetails is not null)
            {
                ShowResult($"部分完成，已保存 {outputs.Count} 个 EPUB", partialDetails, InfoBarSeverity.Warning);
                return;
            }
            ShowResult(hasWarnings ? $"{resultTitle}，请查看日志中的提示" : resultTitle,
                outputs.Count == 1 ? _lastOutput : Path.GetDirectoryName(_lastOutput) ?? "",
                hasWarnings ? InfoBarSeverity.Warning : InfoBarSeverity.Success);
        }
        catch (OperationCanceledException)
        {
            ShowResult("已取消转制", "", InfoBarSeverity.Warning);
        }
        catch (Exception ex)
        {
            AppendLog($"[Error] {ex.Message}");
            ShowResult("转制失败", ex.Message, InfoBarSeverity.Error);
        }
        finally
        {
            FlushLog();
            AutoPurchaseBox.IsChecked = false;
            _cancellation = null;
            UpdateStartButton();
        }
    }

    private void Cancel_Click(object sender, RoutedEventArgs e)
    {
        CancelButton.IsEnabled = false;
        StatusText.Text = "正在取消转制…";
        _cancellation?.Cancel();
    }

    private async void OpenOutput_Click(object sender, RoutedEventArgs e)
    {
        if (_lastOutput is not null)
        {
            var directory = Path.GetDirectoryName(_lastOutput);
            if (directory is null || !Directory.Exists(directory) || !await Windows.System.Launcher.LaunchFolderPathAsync(directory))
            {
                ShowResult("无法打开输出文件夹", _lastOutput, InfoBarSeverity.Warning);
            }
        }
    }

    private async Task<bool> ConfirmPurchaseAsync(MasiroPurchasePlan plan)
    {
        var dialog = new ContentDialog
        {
            XamlRoot = XamlRoot,
            RequestedTheme = ActualTheme,
            Title = "确认购买 Masiro 章节",
            Content = new TextBlock
            {
                Text = $"{plan.ChapterCount} 个付费章节，共 {plan.TotalCost} 金币。" +
                    (plan.AccountBalance is int balance ? $"\n当前余额 {balance} 金币。" : "\n当前余额无法读取。") +
                    "\n本次转制的购买金额以此报价为上限。",
                TextWrapping = TextWrapping.Wrap,
            },
            PrimaryButtonText = $"购买（{plan.TotalCost} 金币）",
            CloseButtonText = "取消",
            DefaultButton = ContentDialogButton.Close,
        };
        return await dialog.ShowAsync() == ContentDialogResult.Primary;
    }

    private async Task<bool> ConfirmLightNovelPurchaseAsync(MasiroPurchasePlan plan)
    {
        if (!plan.LoggedIn)
        {
            ShowResult("需要登录", "请登录轻之国度后再解锁付费内容。", InfoBarSeverity.Warning);
            return false;
        }
        if (plan.AccountBalance is int balance && plan.TotalCost > balance)
        {
            ShowResult("轻币不足", $"需要 {plan.TotalCost} 轻币，当前余额 {balance} 轻币。", InfoBarSeverity.Warning);
            return false;
        }
        if (plan.ChapterCount == 0)
        {
            return true;
        }
        var dialog = new ContentDialog
        {
            XamlRoot = XamlRoot,
            RequestedTheme = ActualTheme,
            Title = "确认解锁",
            Content = new TextBlock
            {
                Text = $"解锁 {plan.ChapterCount} 项内容需要 {plan.TotalCost} 轻币。"
                    + (plan.AccountBalance is int amount ? $"\n当前余额 {amount} 轻币。" : "")
                    + "\n确认后会自动解锁所选内容。",
                TextWrapping = TextWrapping.Wrap,
            },
            PrimaryButtonText = $"解锁（{plan.TotalCost} 轻币）",
            CloseButtonText = "取消",
            DefaultButton = ContentDialogButton.Close,
        };
        return await dialog.ShowAsync() == ContentDialogResult.Primary;
    }

    private async Task<(IReadOnlyList<string> Ids, bool Split, IReadOnlyDictionary<string, bool> FrontMatter)?>
        ChooseVolumesAsync(IReadOnlyList<SourceVolume> volumes)
    {
        var singleVolume = volumes.Count == 1;
        var choices = new StackPanel { Spacing = 8 };
        var mode = new ComboBox { Header = "导出方式", HorizontalAlignment = HorizontalAlignment.Stretch };
        mode.Items.Add("合并成一个 EPUB");
        mode.Items.Add("每卷各生成一个 EPUB");
        mode.SelectedIndex = 0;
        var content = new StackPanel { Spacing = 8 };
        content.Children.Add(new TextBlock
        {
            Text = "将第一章用作卷首可提取该卷的封面和简介。请按需调整自动识别结果。",
            TextWrapping = TextWrapping.Wrap,
        });
        var selectAll = new Button { Content = "全选" };
        var clearAll = new Button { Content = "取消全选", IsEnabled = false };
        if (!singleVolume)
        {
            content.Children.Add(new StackPanel
            {
                Orientation = Orientation.Horizontal,
                Spacing = 8,
                Children = { selectAll, clearAll },
            });
        }
        content.Children.Add(new ScrollViewer { MaxHeight = 280, VerticalScrollBarVisibility = ScrollBarVisibility.Auto, Content = choices });
        if (!singleVolume)
        {
            content.Children.Add(mode);
        }
        var dialog = new ContentDialog
        {
            XamlRoot = XamlRoot,
            RequestedTheme = ActualTheme,
            Title = "选择要转制的卷",
            Content = content,
            PrimaryButtonText = "开始转制",
            CloseButtonText = "取消",
            IsPrimaryButtonEnabled = singleVolume,
            DefaultButton = ContentDialogButton.Primary,
        };
        var boxes = new List<(string Id, CheckBox Include, CheckBox UseFrontMatter)>();
        void UpdateSelection(object sender, RoutedEventArgs args)
        {
            var count = boxes.Count(row => row.Include.IsChecked == true);
            dialog.IsPrimaryButtonEnabled = count > 0;
            selectAll.IsEnabled = count < boxes.Count;
            clearAll.IsEnabled = count > 0;
        }
        foreach (var volume in volumes)
        {
            var include = new CheckBox { IsChecked = singleVolume };
            include.Content = new TextBlock
            {
                Text = $"{volume.Title}（{volume.ChapterCount} 章）",
                TextWrapping = TextWrapping.Wrap,
            };
            var detectionText = volume.FrontMatterDetection switch
            {
                "title" => "已识别卷首（标题匹配）",
                "summary" => "已识别卷首（首章含简介）",
                "none" => "未识别到卷首",
                _ => "未能确认卷首",
            };
            var useFrontMatter = new CheckBox
            {
                Content = "将第一章用作卷首",
                IsChecked = volume.FrontMatterDetection is "title" or "summary",
                IsEnabled = singleVolume,
            };
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(useFrontMatter, $"{volume.Title}：将第一章用作卷首");
            void OnVolumeSelection(object sender, RoutedEventArgs args)
            {
                useFrontMatter.IsEnabled = include.IsChecked == true;
                UpdateSelection(sender, args);
            }
            include.Checked += OnVolumeSelection;
            include.Unchecked += OnVolumeSelection;
            boxes.Add((volume.Id, include, useFrontMatter));
            var firstChapter = string.IsNullOrWhiteSpace(volume.FirstChapterTitle) ? "" : $"\n第一章：{volume.FirstChapterTitle}";
            choices.Children.Add(new StackPanel
            {
                Children =
                {
                    include,
                    new StackPanel
                    {
                        Margin = new Thickness(28, 0, 0, 0),
                        Children =
                        {
                            new TextBlock { Text = detectionText + firstChapter, TextWrapping = TextWrapping.Wrap },
                            useFrontMatter,
                        },
                    },
                },
            });
        }
        selectAll.Click += (_, _) => boxes.ForEach(row => row.Include.IsChecked = true);
        clearAll.Click += (_, _) => boxes.ForEach(row => row.Include.IsChecked = false);
        if (await dialog.ShowAsync() != ContentDialogResult.Primary)
        {
            return null;
        }
        var selected = boxes.Where(row => row.Include.IsChecked == true).ToArray();
        return (selected.Select(row => row.Id).ToArray(), mode.SelectedIndex == 1,
            selected.ToDictionary(row => row.Id, row => row.UseFrontMatter.IsChecked == true));
    }

    private async Task<IReadOnlyList<string>> ShowResourcePostsAsync(IReadOnlyList<SourceResourcePost> posts, bool signedIn)
    {
        var content = new StackPanel { Spacing = 12 };
        content.Children.Add(new TextBlock
        {
            Text = signedIn ? "选择需要解锁的资源，或打开可用的下载页面。"
                : "登录后可解锁付费资源。公开资源可直接获取。",
            TextWrapping = TextWrapping.Wrap,
        });
        var selected = new List<CheckBox>();
        var dialog = new ContentDialog
        {
            XamlRoot = XamlRoot,
            RequestedTheme = ActualTheme,
            Title = "EPUB 资源",
            Content = new ScrollViewer { MaxHeight = 420, VerticalScrollBarVisibility = ScrollBarVisibility.Auto, Content = content },
            PrimaryButtonText = "解锁所选",
            IsPrimaryButtonEnabled = false,
            CloseButtonText = "完成",
        };
        void UpdateSelection(object sender, RoutedEventArgs args)
        {
            var cost = selected.Where(box => box.IsChecked == true).Sum(box =>
                posts.First(post => post.ChapterId == (string)box.Tag).CoinPrice);
            dialog.IsPrimaryButtonEnabled = selected.Any(box => box.IsChecked == true);
            dialog.PrimaryButtonText = cost > 0 ? $"解锁所选（{cost} 轻币）" : "解锁所选";
        }
        foreach (var post in posts)
        {
            var item = new StackPanel { Spacing = 6 };
            item.Children.Add(new TextBlock
            {
                Text = post.VolumeTitle == post.ChapterTitle ? post.VolumeTitle : $"{post.VolumeTitle} · {post.ChapterTitle}",
                TextWrapping = TextWrapping.Wrap,
                FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
            });
            var accessHint = post.Access switch
            {
                "open" => post.Links.Count == 0 ? "可查看原帖中的下载说明" : "可下载",
                "coin" => post.CoinPrice > 0 ? $"待解锁 · {post.CoinPrice} 轻币" : "待解锁",
                "brave" => "限勇者账户阅读。",
                _ => signedIn ? "请在原站确认访问权限。" : "请先登录轻之国度。",
            };
            if (accessHint.Length > 0)
            {
                item.Children.Add(new TextBlock { Text = accessHint, TextWrapping = TextWrapping.Wrap });
            }

            if (post.Access == "coin" && signedIn && post.CoinPrice > 0)
            {
                var choice = new CheckBox { Content = "选择此资源", Tag = post.ChapterId };
                choice.Checked += UpdateSelection;
                choice.Unchecked += UpdateSelection;
                selected.Add(choice);
                item.Children.Add(choice);
            }
            var buttons = new StackPanel { Spacing = 4 };
            if (Uri.TryCreate(post.ReaderUrl, UriKind.Absolute, out var readerUri)
                && readerUri.Scheme == "https" && readerUri.Host == "www.lightnovel.fun")
            {
                var openPost = new HyperlinkButton { Content = "打开原帖" };
                openPost.Click += (_, _) => OpenLightNovelPost(readerUri);
                buttons.Children.Add(openPost);
            }
            foreach (var link in post.Links)
            {
                if (Uri.TryCreate(link.Url, UriKind.Absolute, out var uri) && uri.Scheme == "https")
                {
                    var direct = uri.AbsolutePath.EndsWith(".epub", StringComparison.OrdinalIgnoreCase);
                    var label = direct ? "下载 EPUB" : $"打开链接 · {uri.Host}";
                    var button = new Button { Content = label };
                    button.Click += async (_, _) => await Windows.System.Launcher.LaunchUriAsync(uri);
                    buttons.Children.Add(button);
                }
            }
            item.Children.Add(buttons);
            content.Children.Add(new Border
            {
                Style = (Style)Application.Current.Resources["CardStyle"],
                Child = item,
            });
        }
        if (await dialog.ShowAsync() != ContentDialogResult.Primary)
        {
            return [];
        }
        return selected.Where(box => box.IsChecked == true).Select(box => (string)box.Tag).ToArray();
    }

    private void OpenLightNovelPost(Uri url)
    {
        var reader = new SourceLoginWindow(_window, ActualTheme, "轻之国度原帖", null);
        reader.Status.Text = "在网页中查看阅读权限和下载说明。";
        reader.Capture.Visibility = Visibility.Collapsed;
        reader.Browser.Source = url;
        reader.Activate();
    }

    private string AppendLog(string message)
    {
        var entry = ConversionLog.Format(message);
        _logLines.Enqueue(entry);
        if (_logLines.Count > 2000)
        {
            _logLines.Dequeue();
        }
        if (!_logTimer.IsRunning)
        {
            _logTimer.Start();
        }
        return entry;
    }

    private void FlushLog()
    {
        _logTimer.Stop();
        if (_logLines.Count > 0)
        {
            LogText.Text = string.Join(Environment.NewLine, _logLines);
            CopyLogButton.IsEnabled = true;
        }
    }

    private void CopyLog_Click(object sender, RoutedEventArgs e)
    {
        var data = new DataPackage();
        data.SetText(string.Join(Environment.NewLine, _logLines));
        Clipboard.SetContent(data);
    }

    private void RememberCookie_Changed(object sender, RoutedEventArgs e)
    {
        if (!_loading)
        {
            SaveCookiePreference();
        }
    }

    private bool SaveCookiePreference()
    {
        var settings = _window.Settings;
        var previous = _source?.SourceId switch
        {
            "masiro" => (settings.RememberMasiroCookie, settings.MasiroCookie, settings.MasiroUserAgent),
            "lightnovel" => (settings.RememberLightNovelCookie, settings.LightNovelCookie, ""),
            _ => (settings.RememberEsjzoneCookie, settings.EsjzoneCookie, ""),
        };
        var remember = RememberCookieBox.IsChecked == true;
        var next = (remember, remember ? CookieBox.Password.Trim() : "", remember && IsMasiro ? UserAgentBox.Text.Trim() : "");
        if (next == previous)
        {
            return true;
        }

        void SetPreference((bool Remember, string Cookie, string UserAgent) preference)
        {
            if (IsMasiro)
            {
                (settings.RememberMasiroCookie, settings.MasiroCookie, settings.MasiroUserAgent) = preference;
            }
            else if (IsLightNovel)
            {
                (settings.RememberLightNovelCookie, settings.LightNovelCookie) = (preference.Remember, preference.Cookie);
            }
            else
            {
                (settings.RememberEsjzoneCookie, settings.EsjzoneCookie) = (preference.Remember, preference.Cookie);
            }
        }

        SetPreference(next);
        try
        {
            settings.SaveAppSettings();
            return true;
        }
        catch (Exception ex)
        {
            SetPreference(previous);
            _loading = true;
            RememberCookieBox.IsChecked = previous.Item1;
            _loading = false;
            ShowResult("无法保存登录设置", ex.Message, InfoBarSeverity.Error);
            return false;
        }
    }

    private void ShowResult(string title, string message, InfoBarSeverity severity)
    {
        ResultBar.Title = title;
        ResultBar.Message = message;
        ResultBar.Severity = severity;
        ResultBar.IsOpen = true;
    }


    private bool TryGetChapterSelection(out int? maxChapters, out int? chapterStart, out int? chapterEnd)
    {
        maxChapters = null;
        chapterStart = null;
        chapterEnd = null;
        var text = IsLightNovel ? "" : MaxChaptersBox.Text.Trim();
        if (string.IsNullOrWhiteSpace(text))
        {
            return true;
        }

        var singleMatch = Regex.Match(text, @"^(\d+)\s*(?:话|話|章|章节|章節)?$");
        if (singleMatch.Success && int.TryParse(singleMatch.Groups[1].Value, out var value) && value > 0)
        {
            maxChapters = value;
            return true;
        }

        var rangeMatch = Regex.Match(text, @"^(\d+)\s*(?:-|~|～|—|–|至|到)\s*(\d+)\s*(?:话|話|章|章节|章節)?$");
        if (!rangeMatch.Success
            || !int.TryParse(rangeMatch.Groups[1].Value, out var start)
            || !int.TryParse(rangeMatch.Groups[2].Value, out var end)
            || start <= 0
            || end < start)
        {
            return false;
        }

        chapterStart = start;
        chapterEnd = end;
        return true;
    }

    private static bool IsSupportedSourceUrl(string value, SourceConfig source)
    {
        if (!Uri.TryCreate(value, UriKind.Absolute, out var url)
            || url.Scheme != "https" || !url.IsDefaultPort || url.UserInfo.Length != 0
            || !source.Hosts.Contains(url.Host, StringComparer.OrdinalIgnoreCase))
        {
            return false;
        }

        return source.SourceId switch
        {
            "masiro" => url.AbsolutePath.Equals("/admin/novelView", StringComparison.OrdinalIgnoreCase) && url.Query.Length > 1,
            "lightnovel" => Regex.IsMatch(url.AbsolutePath, @"^/(?:cn/)?book/[0-9]+/?$"),
            _ => url.AbsolutePath.StartsWith("/detail/", StringComparison.OrdinalIgnoreCase),
        };
    }

    private void Login_Click(object sender, RoutedEventArgs e)
    {
        if (_loginWindow is not null)
        {
            _loginWindow.Activate();
            return;
        }

        var source = _source!;
        var isMasiro = source == MasiroConfig;
        var isLightNovel = source == LightNovelConfig;
        var login = new SourceLoginWindow(_window, ActualTheme, $"{source.DisplayName} 网页登录",
            isMasiro || isLightNovel ? "重新登录" : source.AlternateLoginUrl is not null ? "打开 .one" : null);
        var browser = login.Browser;
        var sawLoginPage = false;
        var capturing = false;
        var closed = false;
        var checkingSession = false;
        var autoCaptureAttempted = false;
        var sessionCancellation = new CancellationTokenSource();
        var sessionToken = sessionCancellation.Token;
        var sessionTimer = isLightNovel ? login.DispatcherQueue.CreateTimer() : null;
        if (sessionTimer is not null)
        {
            sessionTimer.Interval = TimeSpan.FromMilliseconds(800);
        }
        _loginWindow = login;
        UpdateStartButton();
        login.Status.Text = isLightNovel
            ? "请点击网站右上角的「登入/注册」完成登录。"
            : "请在网页中登录，也可以手动获取当前会话的 Cookie。";
        login.Closed += (_, _) =>
        {
            closed = true;
            sessionTimer?.Stop();
            sessionCancellation.Cancel();
            sessionCancellation.Dispose();
            _loginWindow = null;
            UpdateStartButton();
        };

        async Task CaptureAsync(bool closeAfterCapture)
        {
            if (capturing || closed)
            {
                return;
            }

            capturing = true;
            login.Capture.IsEnabled = false;
            login.Alternate.IsEnabled = false;
            try
            {
                if (browser.Source is not { Scheme: "https" } current || !source.Hosts.Contains(current.Host, StringComparer.OrdinalIgnoreCase))
                {
                    login.Status.Text = $"请先打开 {source.DisplayName} 的登录页面。";
                    return;
                }

                var cookieText = await ReadCookieHeaderAsync(browser, source);
                if (isLightNovel && !closed)
                {
                    cookieText = await ReadLightNovelSessionCookieAsync(browser, cookieText);
                }
                var userAgent = isMasiro ? await ReadBrowserUserAgentAsync(browser) : string.Empty;
                if (closed)
                {
                    return;
                }
                if (string.IsNullOrWhiteSpace(cookieText) || (isLightNovel && !HasLightNovelSession(cookieText)))
                {
                    login.Status.Text = "尚未读取到 Cookie，请确认已在网页中完成登录。";
                    return;
                }

                if (isLightNovel)
                {
                    login.Status.Text = "正在验证轻之国度登录…";
                    var backend = new BackendRunner(_window.Settings.AllowFakeIp);
                    var loggedIn = await backend.VerifyLightNovelSessionAsync(cookieText, sessionToken);
                    if (closed)
                    {
                        return;
                    }
                    if (!loggedIn)
                    {
                        login.Status.Text = "站点未确认登录，请重新登录后再获取 Cookie。";
                        return;
                    }
                }

                CookieBox.Password = cookieText;
                UserAgentBox.Text = userAgent;
                if (!SaveCookiePreference())
                {
                    login.Status.Text = "已读取登录信息，保存失败。";
                    return;
                }

                if (closeAfterCapture)
                {
                    ShowResult($"已获取 {source.DisplayName} 登录信息", "", InfoBarSeverity.Success);
                    login.Close();
                    _window.Activate();
                }
                else
                {
                    login.Status.Text = "已读取当前会话。可继续使用此会话或在网页中重新登录。";
                }
            }
            catch (Exception ex)
            {
                if (!closed)
                {
                    login.Status.Text = $"读取 Cookie 失败：{ex.Message}";
                }
            }
            finally
            {
                if (!closed)
                {
                    capturing = false;
                    login.Capture.IsEnabled = true;
                    login.Alternate.IsEnabled = true;
                }
            }
        }

        browser.NavigationCompleted += async (_, args) =>
        {
            if (closed || browser.Source is not { } current
                || !source.Hosts.Contains(current.Host, StringComparer.OrdinalIgnoreCase))
            {
                return;
            }
            if (!args.IsSuccess)
            {
                login.Status.Text = $"网页加载失败（{args.WebErrorStatus}）。";
                return;
            }
            if (sessionTimer is not null)
            {
                sessionTimer.Start();
                return;
            }

            var loggedIn = await LooksLoggedInAsync(browser);
            if (closed)
            {
                return;
            }
            if (loggedIn)
            {
                await CaptureAsync(closeAfterCapture: sawLoginPage);
            }
            else
            {
                sawLoginPage = true;
                login.Status.Text = "等待网页登录完成…";
            }
        };
        if (sessionTimer is not null)
        {
            sessionTimer.Tick += async (_, _) =>
            {
                if (closed || capturing || checkingSession || autoCaptureAttempted || browser.Source is not { Scheme: "https" } current
                    || !source.Hosts.Contains(current.Host, StringComparer.OrdinalIgnoreCase))
                {
                    return;
                }
                checkingSession = true;
                try
                {
                    var loggedIn = await browser.ExecuteScriptAsync("Boolean(document.querySelector('.header-user-avatar'))") == "true";
                    if (!closed && loggedIn)
                    {
                        autoCaptureAttempted = true;
                        await CaptureAsync(closeAfterCapture: true);
                    }
                }
                catch (Exception ex)
                {
                    if (!closed)
                    {
                        login.Status.Text = $"登录状态读取失败：{ex.Message}";
                    }
                }
                finally
                {
                    checkingSession = false;
                }
            };
        }
        login.Capture.Click += async (_, _) => await CaptureAsync(closeAfterCapture: true);
        login.Alternate.Click += async (_, _) =>
        {
            if (source.AlternateLoginUrl is not null)
            {
                browser.Source = new Uri(source.AlternateLoginUrl);
                login.Status.Text = "已切换到备用登录页。";
                return;
            }

            login.Alternate.IsEnabled = false;
            login.Capture.IsEnabled = false;
            sessionTimer?.Stop();
            try
            {
                await browser.EnsureCoreWebView2Async();
                if (isLightNovel && browser.Source is { Scheme: "https" } current
                    && source.Hosts.Contains(current.Host, StringComparer.OrdinalIgnoreCase))
                {
                    await browser.ExecuteScriptAsync(
                        "['lk_security_key','security_key','lkSecurityKey','pc_security_key','lk_uid','uid','lkUserId','pc_uid'].forEach(key => localStorage.removeItem(key))");
                }
                var manager = browser.CoreWebView2.CookieManager;
                foreach (var baseUrl in source.CookieBaseUrls)
                {
                    var cookies = await manager.GetCookiesAsync(baseUrl);
                    if (closed)
                    {
                        return;
                    }
                    foreach (var cookie in cookies)
                    {
                        manager.DeleteCookie(cookie);
                    }
                }
                CookieBox.Password = string.Empty;
                UserAgentBox.Text = string.Empty;
                SaveCookiePreference();
                sawLoginPage = true;
                autoCaptureAttempted = false;
                login.Status.Text = "旧会话已清除，请在网页中重新登录。";
                browser.CoreWebView2.Navigate(source.LoginUrl);
            }
            catch (Exception ex)
            {
                if (!closed)
                {
                    login.Status.Text = $"清除旧登录态失败：{ex.Message}";
                }
            }
            finally
            {
                if (!closed)
                {
                    login.Alternate.IsEnabled = true;
                    login.Capture.IsEnabled = true;
                }
            }
        };

        browser.Source = new Uri(source.LoginUrl);
        login.Activate();
    }

    private static bool HasLightNovelSession(string header) =>
        header.Split(';', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
            .Any(pair => LightNovelSessionCookies.Any(name =>
                pair.StartsWith(name + "=", StringComparison.Ordinal) && pair.Length > name.Length + 1));

    private static async Task<string> ReadLightNovelSessionCookieAsync(WebView2 browser, string cookieHeader)
    {
        var script = """
            (() => {
                if (!['https://www.lightnovel.fun', 'https://lightnovel.fun'].includes(location.origin)) return '';
                for (const name of ['lk_security_key', 'security_key', 'lkSecurityKey', 'pc_security_key']) {
                    const value = localStorage.getItem(name);
                    if (value) return encodeURIComponent(decodeURIComponent(value).trim());
                }
                return '';
            })()
            """;
        var key = JsonSerializer.Deserialize<string>(await browser.ExecuteScriptAsync(script));
        if (string.IsNullOrEmpty(key))
        {
            return cookieHeader;
        }
        var otherCookies = cookieHeader.Split(';', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
            .Where(pair => !LightNovelSessionCookies.Any(name => pair.StartsWith(name + "=", StringComparison.Ordinal)));
        return string.Join("; ", otherCookies.Prepend($"lk_security_key={key}"));
    }

    private static async Task<bool> LooksLoggedInAsync(WebView2 webView)
    {
        try
        {
            await webView.EnsureCoreWebView2Async();
            var result = await webView.ExecuteScriptAsync(
                "Boolean(document.querySelector('a[href*=logout],a[href*=Logout],a[href*=logout]'))"
                + "||((document.body&&document.body.innerText||'').match(/登出|退出|個人中心|个人中心|profile/i)!=null"
                + "&&(document.body&&document.body.innerText||'').match(/login|登入|登录/i)==null)");
            return JsonSerializer.Deserialize<bool>(result);
        }
        catch
        {
            return false;
        }
    }

    private static async Task<string> ReadCookieHeaderAsync(WebView2 webView, SourceConfig source)
    {
        await webView.EnsureCoreWebView2Async();
        var manager = webView.CoreWebView2.CookieManager;
        var cookies = new List<Microsoft.Web.WebView2.Core.CoreWebView2Cookie>();
        foreach (var baseUrl in source.CookieBaseUrls)
        {
            cookies.AddRange(await manager.GetCookiesAsync(baseUrl));
        }

        return string.Join(
            "; ",
            cookies
                .GroupBy(cookie => cookie.Name)
                .Select(group => group.First())
                .Where(cookie => !string.IsNullOrWhiteSpace(cookie.Name))
                .Select(cookie => $"{cookie.Name}={cookie.Value}"));
    }

    private static async Task<string> ReadBrowserUserAgentAsync(WebView2 webView)
    {
        try
        {
            var result = await webView.ExecuteScriptAsync("navigator.userAgent");
            return JsonSerializer.Deserialize<string>(result) ?? string.Empty;
        }
        catch
        {
            return string.Empty;
        }
    }

    private void UrlBox_TextChanged(object sender, TextChangedEventArgs e)
    {
        if (!_loading)
        {
            UpdateStartButton();
        }
    }

    private void UpdateStartButton()
    {
        var running = _cancellation is not null;
        SourcePicker.IsEnabled = !running && _loginWindow is null;
        AutoPurchaseBox.IsEnabled = !running;
        UrlBox.IsEnabled = !running;
        MaxChaptersBox.IsEnabled = !running;
        OutputDirBox.IsEnabled = !running;
        BrowseButton.IsEnabled = !running;
        AccountSettings.IsEnabled = !running;
        StartButton.Visibility = running ? Visibility.Collapsed : Visibility.Visible;
        StartButton.IsEnabled = _loginWindow is null && !string.IsNullOrWhiteSpace(UrlBox.Text);
        CancelButton.Visibility = running ? Visibility.Visible : Visibility.Collapsed;
        StatusText.Visibility = running ? Visibility.Visible : Visibility.Collapsed;
        Progress.Visibility = StatusText.Visibility;
        OpenOutputButton.Visibility = _lastOutput is null ? Visibility.Collapsed : Visibility.Visible;
    }

    private sealed record SourceDraft(string Url, string Chapters, string Cookie, string UserAgent, bool Remember);

    private sealed record SourceConfig(
        string SourceId,
        string DisplayName,
        string UrlPlaceholder,
        string LoginUrl,
        string? AlternateLoginUrl,
        string[] CookieBaseUrls,
        string[] Hosts);
}
