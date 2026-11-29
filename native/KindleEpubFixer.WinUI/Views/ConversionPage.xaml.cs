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

    private readonly MainWindow _window;
    private readonly BackendRunner _backend = new();
    private CancellationTokenSource? _cancellation;
    private string? _lastOutput;
    private SourceLoginWindow? _loginWindow;
    private readonly DispatcherQueueTimer _logTimer;
    private readonly Queue<string> _logLines = new();
    private SourceConfig? _source;
    private readonly Dictionary<string, SourceDraft> _drafts = new();

    private bool IsMasiro => _source == MasiroConfig;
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
        _source = SourcePicker.SelectedIndex == 1 ? MasiroConfig : EsjzoneConfig;
        var settings = _window.Settings;
        if (!_drafts.TryGetValue(_source.SourceId, out var draft))
        {
            draft = IsMasiro
                ? new("", "", settings.MasiroCookie, settings.MasiroUserAgent, settings.RememberMasiroCookie)
                : new("", "", settings.EsjzoneCookie, "", settings.RememberEsjzoneCookie);
        }
        UrlBox.Text = draft.Url;
        UrlBox.PlaceholderText = _source.UrlPlaceholder;
        MaxChaptersBox.Text = draft.Chapters;
        CookieBox.Password = draft.Cookie;
        UserAgentBox.Text = draft.UserAgent;
        RememberCookieBox.IsChecked = draft.Remember;
        LoginTitle.Text = $"登录 {_source.DisplayName}";
        LoginHint.Text = IsMasiro ? "使用网页登录以同步账户和浏览器信息。" : "有登录要求的章节可在这里登录。";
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

            var cookie = CookieBox.Password;
            var userAgent = IsMasiro ? UserAgentBox.Text.Trim() : "";
            var autoPurchase = IsMasiro && AutoPurchaseBox.IsChecked == true;
            int? approvedCost = null;
            if (autoPurchase)
            {
                StatusText.Text = "正在查询付费章节和所需金币…";
                var plan = await _backend.PreviewMasiroPurchaseAsync(url, cookie, userAgent,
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
            }

            var hasWarnings = false;
            _lastOutput = await _backend.BuildNovelAsync(
                source.SourceId,
                url,
                directory.Length == 0 ? _window.Settings.DefaultOutputDirectory : directory,
                cookie,
                userAgent,
                autoPurchase,
                approvedCost,
                maxChapters,
                chapterStart,
                chapterEnd,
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
                    if (!cancellation.IsCancellationRequested && progress.Progress < 100 && !string.IsNullOrWhiteSpace(progress.Status))
                    {
                        StatusText.Text = progress.Status;
                    }
                },
                cancellation.Token);

            ShowResult(hasWarnings ? "EPUB 已保存，请查看日志中的提示" : "EPUB 已保存",
                _lastOutput, hasWarnings ? InfoBarSeverity.Warning : InfoBarSeverity.Success);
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
        var previous = IsMasiro
            ? (settings.RememberMasiroCookie, settings.MasiroCookie, settings.MasiroUserAgent)
            : (settings.RememberEsjzoneCookie, settings.EsjzoneCookie, "");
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
        var text = MaxChaptersBox.Text.Trim();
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
            || url.Scheme is not ("https" or "http")
            || !source.Hosts.Contains(url.Host, StringComparer.OrdinalIgnoreCase))
        {
            return false;
        }

        return source == MasiroConfig
            ? url.AbsolutePath.Equals("/admin/novelView", StringComparison.OrdinalIgnoreCase) && url.Query.Length > 1
            : url.AbsolutePath.StartsWith("/detail/", StringComparison.OrdinalIgnoreCase);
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
        var login = new SourceLoginWindow(_window, ActualTheme, $"{source.DisplayName} 网页登录",
            isMasiro ? "重新登录" : source.AlternateLoginUrl is not null ? "打开 .one" : null);
        var browser = login.Browser;
        var sawLoginPage = false;
        var capturing = false;
        var closed = false;
        _loginWindow = login;
        UpdateStartButton();
        login.Status.Text = "请在网页中登录，也可以手动获取当前会话的 Cookie。";
        login.Closed += (_, _) =>
        {
            closed = true;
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
                if (browser.Source is not { } current || !source.Hosts.Contains(current.Host, StringComparer.OrdinalIgnoreCase))
                {
                    login.Status.Text = $"请先打开 {source.DisplayName} 的登录页面。";
                    return;
                }

                var cookieText = await ReadCookieHeaderAsync(browser, source);
                var userAgent = isMasiro ? await ReadBrowserUserAgentAsync(browser) : string.Empty;
                if (closed)
                {
                    return;
                }
                if (string.IsNullOrWhiteSpace(cookieText))
                {
                    login.Status.Text = "尚未读取到 Cookie，请确认已在网页中完成登录。";
                    return;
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
            try
            {
                await browser.EnsureCoreWebView2Async();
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
