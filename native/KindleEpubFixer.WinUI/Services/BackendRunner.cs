using System.Diagnostics;
using System.Text;
using System.Text.Json;

namespace KindleEpubFixer.WinUI.Services;

public sealed record BackendProgress(string Status, int Progress, string? Output, string? PartialDetails = null)
{
    internal static string? PartialMessage(JsonElement result)
    {
        if (!result.TryGetProperty("status", out var state) || state.GetString() != "partial") return null;
        var messages = new List<string>();
        if (result.TryGetProperty("missing_chapters", out var missing) && missing.GetArrayLength() > 0)
        {
            messages.Add($"缺少 {missing.GetArrayLength()} 章（{string.Join("、", missing.EnumerateArray().Take(3).Select(item => item.GetString()))}）");
        }
        if (result.TryGetProperty("errors", out var errors) && errors.GetArrayLength() > 0)
            messages.Add(errors[0].GetString() ?? "校验未通过");
        return messages.Count == 0 ? "请查看任务日志" : string.Join("。", messages);
    }
}
public sealed record MasiroPurchasePlan(int ChapterCount, int TotalCost, int? AccountBalance, bool LoggedIn = true);
public sealed record SourceVolume(string Id, string Title, int ChapterCount, string FirstChapterTitle, string FrontMatterDetection);
public sealed record SourceResourceLink(string Label, string Url);
public sealed record SourceResourcePost(
    string VolumeTitle, string ChapterTitle, string ReaderUrl, string Access, int CoinPrice, IReadOnlyList<SourceResourceLink> Links, string ChapterId);
public sealed record SourceCatalog(IReadOnlyList<SourceVolume> Volumes, IReadOnlyList<SourceResourcePost>? ResourcePosts);

public sealed class BackendRunner(bool allowFakeIp = false)
{
    private static readonly Encoding Utf8NoBom = new UTF8Encoding(encoderShouldEmitUTF8Identifier: false);

    public async Task<string> ProcessAsync(
        string inputPath,
        string? outputDirectory,
        Action<string> onLog,
        Action<BackendProgress> onProgress,
        CancellationToken cancellationToken)
    {
        var psi = CreateStartInfo(inputPath, outputDirectory);
        return await RunAsync(psi, onLog, onProgress, cancellationToken);
    }

    public async Task<IReadOnlyList<string>> BuildNovelAsync(
        string sourceId,
        string bookUrl,
        string? outputDirectory,
        string? cookie,
        string? userAgent,
        bool autoPurchase,
        int? maxPurchaseCost,
        int? approvedCount,
        int? maxChapters,
        int? chapterStart,
        int? chapterEnd,
        IReadOnlyList<string> volumeIds,
        bool splitVolumes,
        IReadOnlyDictionary<string, bool> frontMatterOverrides,
        Action<string> onLog,
        Action<BackendProgress> onProgress,
        CancellationToken cancellationToken)
    {
        return await WithCookieFileAsync(cookie, cancellationToken, async cookieFile =>
        {
            var psi = CreateNovelStartInfo(
                sourceId,
                bookUrl,
                outputDirectory,
                cookieFile,
                userAgent,
                autoPurchase,
                maxPurchaseCost,
                maxChapters,
                chapterStart,
                chapterEnd);
            if (approvedCount is int count)
            {
                psi.ArgumentList.Add("--novel-approved-chapters");
                psi.ArgumentList.Add(count.ToString());
            }
            foreach (var id in volumeIds)
            {
                psi.ArgumentList.Add("--novel-volume");
                psi.ArgumentList.Add(id);
            }
            if (splitVolumes)
            {
                psi.ArgumentList.Add("--novel-split-volumes");
            }
            foreach (var (id, useFrontMatter) in frontMatterOverrides)
            {
                psi.ArgumentList.Add("--lightnovel-front-matter");
                psi.ArgumentList.Add($"{id}={(useFrontMatter ? "on" : "off")}");
            }
            IReadOnlyList<string> outputs = [];
            var output = await RunAsync(psi, onLog, onProgress, cancellationToken,
                onOutputs: paths => outputs = paths);
            return outputs.Count == 0 ? new[] { output } : outputs;
        });
    }

    public async Task<SourceCatalog> ReadNovelCatalogAsync(
        string sourceId,
        string bookUrl,
        string? cookie,
        string? userAgent,
        CancellationToken cancellationToken)
    {
        return await WithCookieFileAsync(cookie, cancellationToken, async cookieFile =>
        {
            var psi = CreateNovelStartInfo(sourceId, bookUrl, null, cookieFile, userAgent,
                false, null, null, null, null);
            psi.ArgumentList.Add("--novel-list-volumes");
            SourceCatalog? catalog = null;
            await RunAsync(psi, _ => { }, _ => { }, cancellationToken, onCatalog: result => catalog = result);
            return catalog ?? throw new InvalidOperationException("后端未返回卷目录。");
        });
    }

    public async Task<bool> VerifyLightNovelSessionAsync(string cookie, CancellationToken cancellationToken)
    {
        return await WithCookieFileAsync(cookie, cancellationToken, async cookieFile =>
        {
            var psi = CreateSourceStartInfo();
            psi.ArgumentList.Add("--lightnovel-check-session");
            if (cookieFile is not null)
            {
                psi.ArgumentList.Add("--novel-cookie-file");
                psi.ArgumentList.Add(cookieFile);
            }
            bool? loggedIn = null;
            await RunAsync(psi, _ => { }, _ => { }, cancellationToken, onSession: result => loggedIn = result);
            return loggedIn ?? throw new InvalidOperationException("后端未返回轻之国度登录状态。");
        });
    }

    public async Task<MasiroPurchasePlan> PreviewLightNovelPurchaseAsync(
        string bookUrl, string cookie, IReadOnlyList<string> volumes, bool splitVolumes,
        IReadOnlyList<string> resources, CancellationToken cancellationToken)
    {
        return await WithCookieFileAsync(cookie, cancellationToken, async cookieFile =>
        {
            var psi = CreateNovelStartInfo("lightnovel", bookUrl, null, cookieFile, null, false, null, null, null, null);
            psi.ArgumentList.Add("--lightnovel-preview");
            foreach (var id in volumes)
            {
                psi.ArgumentList.Add("--novel-volume");
                psi.ArgumentList.Add(id);
            }
            if (splitVolumes)
            {
                psi.ArgumentList.Add("--novel-split-volumes");
            }
            AddResourceArguments(psi, resources);
            MasiroPurchasePlan? plan = null;
            await RunAsync(psi, _ => { }, _ => { }, cancellationToken, onPurchasePlan: result => plan = result);
            return plan ?? throw new InvalidOperationException("后端未返回解锁报价。");
        });
    }

    public async Task<SourceCatalog> UnlockLightNovelResourcesAsync(
        string bookUrl, string cookie, IReadOnlyList<string> resources, int budget, int approvedCount,
        Action<string> onLog, CancellationToken cancellationToken)
    {
        return await WithCookieFileAsync(cookie, cancellationToken, async cookieFile =>
        {
            var psi = CreateNovelStartInfo("lightnovel", bookUrl, null, cookieFile, null, true, budget, null, null, null);
            psi.ArgumentList.Add("--lightnovel-unlock-resources");
            psi.ArgumentList.Add("--novel-approved-chapters");
            psi.ArgumentList.Add(approvedCount.ToString());
            AddResourceArguments(psi, resources);
            SourceCatalog? catalog = null;
            await RunAsync(psi, onLog, _ => { }, cancellationToken, onCatalog: result => catalog = result);
            return catalog ?? throw new InvalidOperationException("后端未返回解锁后的资源。");
        });
    }

    private static void AddResourceArguments(ProcessStartInfo psi, IReadOnlyList<string> resources)
    {
        foreach (var id in resources)
        {
            psi.ArgumentList.Add("--lightnovel-resource");
            psi.ArgumentList.Add(id);
        }
    }

    private static async Task<T> WithCookieFileAsync<T>(
        string? cookie, CancellationToken cancellationToken, Func<string?, Task<T>> run)
    {
        string? cookieFile = null;
        try
        {
            if (!string.IsNullOrWhiteSpace(cookie))
            {
                cookieFile = Path.Combine(Path.GetTempPath(), $"kindle-epub-fixer-{Guid.NewGuid():N}.cookie.txt");
                await File.WriteAllTextAsync(cookieFile, CleanCookieHeader(cookie), Utf8NoBom, cancellationToken);
            }
            return await run(cookieFile);
        }
        finally
        {
            if (!string.IsNullOrWhiteSpace(cookieFile))
            {
                try
                {
                    File.Delete(cookieFile);
                }
                catch
                {
                }
            }
        }
    }

    public async Task<MasiroPurchasePlan> PreviewMasiroPurchaseAsync(
        string bookUrl,
        string? cookie,
        string? userAgent,
        int? maxChapters,
        int? chapterStart,
        int? chapterEnd,
        CancellationToken cancellationToken)
    {
        string? cookieFile = null;
        try
        {
            if (!string.IsNullOrWhiteSpace(cookie))
            {
                cookieFile = Path.Combine(Path.GetTempPath(), $"kindle-epub-fixer-masiro-{Guid.NewGuid():N}.cookie.txt");
                await File.WriteAllTextAsync(cookieFile, CleanCookieHeader(cookie), Utf8NoBom, cancellationToken);
            }

            var psi = CreateMasiroPreviewStartInfo(bookUrl, cookieFile, userAgent, maxChapters, chapterStart, chapterEnd);
            MasiroPurchasePlan? plan = null;
            await RunAsync(
                psi,
                _ => { },
                _ => { },
                cancellationToken,
                purchasePlan => plan = purchasePlan);
            return plan ?? throw new InvalidOperationException("Backend did not return a Masiro purchase preview.");
        }
        finally
        {
            if (!string.IsNullOrWhiteSpace(cookieFile))
            {
                try
                {
                    File.Delete(cookieFile);
                }
                catch
                {
                }
            }
        }
    }

    private static string CleanCookieHeader(string cookie)
    {
        var cleaned = cookie
            .Replace("\ufeff", string.Empty, StringComparison.Ordinal)
            .Replace("\u200b", string.Empty, StringComparison.Ordinal)
            .Replace("\r", string.Empty, StringComparison.Ordinal)
            .Replace("\n", string.Empty, StringComparison.Ordinal)
            .Replace("\t", string.Empty, StringComparison.Ordinal)
            .Trim();

        return string.Join("; ", cleaned
            .Split(';', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries));
    }

    private sealed class CancellationSignal : IDisposable
    {
        private readonly string _signal = Path.Combine(Path.GetTempPath(), $"epub-cancel-{Guid.NewGuid():N}");
        private readonly CancellationTokenRegistration _registration;

        public CancellationSignal(Process process, CancellationToken token)
        {
            process.StartInfo.Environment["KINDLE_EPUB_FIXER_CANCEL_FILE"] = _signal;
            _registration = token.Register(() =>
            {
                try { File.WriteAllText(_signal, "cancel"); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
                _ = StopIfUnresponsive(process);
            });
        }

        private static async Task StopIfUnresponsive(Process process)
        {
            await Task.Delay(TimeSpan.FromSeconds(5)).ConfigureAwait(false);
            try
            {
                if (!process.HasExited) process.Kill(entireProcessTree: true);
            }
            catch (InvalidOperationException) { }
            catch (System.ComponentModel.Win32Exception) { }
        }

        public void Dispose()
        {
            _registration.Dispose();
            try { File.Delete(_signal); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }

    private static async Task<string> RunAsync(
        ProcessStartInfo psi,
        Action<string> onLog,
        Action<BackendProgress> onProgress,
        CancellationToken cancellationToken,
        Action<MasiroPurchasePlan>? onPurchasePlan = null,
        Action<SourceCatalog>? onCatalog = null,
        Action<bool>? onSession = null,
        Action<IReadOnlyList<string>>? onOutputs = null)
    {
        using var process = new Process { StartInfo = psi, EnableRaisingEvents = true };

        cancellationToken.ThrowIfCancellationRequested();
        using var cancellation = new CancellationSignal(process, cancellationToken);
        process.Start();
        var stderr = process.StandardError.ReadToEndAsync();
        var outputPath = string.Empty;
        string? backendError = null;
        string? partialDetails = null;

        string? line;
        while ((line = await process.StandardOutput.ReadLineAsync()) is not null)
        {
            if (cancellationToken.IsCancellationRequested) continue;
            if (string.IsNullOrWhiteSpace(line))
            {
                continue;
            }

            try
            {
                using var doc = JsonDocument.Parse(line);
                var root = doc.RootElement;
                var eventName = root.GetProperty("event").GetString();
                switch (eventName)
                {
                    case "log":
                        onLog(root.GetProperty("message").GetString() ?? string.Empty);
                        break;
                    case "progress":
                        var status = root.TryGetProperty("status", out var statusElement) ? statusElement.GetString() ?? string.Empty : string.Empty;
                        var progress = root.TryGetProperty("progress", out var progressElement) ? progressElement.GetInt32() : 0;
                        var output = root.TryGetProperty("output", out var outputElement) ? outputElement.GetString() : null;
                        if (!string.IsNullOrWhiteSpace(output))
                        {
                            outputPath = output!;
                        }
                        onProgress(new BackendProgress(status, progress, output));
                        break;
                    case "done":
                        outputPath = root.GetProperty("output").GetString() ?? outputPath;
                        partialDetails = BackendProgress.PartialMessage(root);
                        if (partialDetails is not null)
                        {
                            onLog($"[Warning] 部分完成。{partialDetails}");
                            onProgress(new BackendProgress("部分完成", 100, outputPath, partialDetails));
                        }
                        if (onOutputs is not null && root.TryGetProperty("outputs", out var outputs))
                        {
                            onOutputs(outputs.EnumerateArray().Select(item => item.GetString()!)
                                .Where(path => !string.IsNullOrWhiteSpace(path)).ToArray());
                        }
                        break;
                    case "volumes":
                        onCatalog?.Invoke(ReadSourceCatalog(root));
                        break;
                    case "session":
                        onSession?.Invoke(root.GetProperty("logged_in").GetBoolean());
                        break;
                    case "purchase_plan":
                        var chapterCount = root.GetProperty("chapter_count").GetInt32();
                        var totalCost = root.GetProperty("total_cost").GetInt32();
                        int? accountBalance = root.TryGetProperty("account_balance", out var balanceElement)
                            && balanceElement.ValueKind == JsonValueKind.Number
                            ? balanceElement.GetInt32()
                            : null;
                        var loggedIn = !root.TryGetProperty("logged_in", out var loginElement) || loginElement.GetBoolean();
                        onPurchasePlan?.Invoke(new MasiroPurchasePlan(chapterCount, totalCost, accountBalance, loggedIn));
                        break;
                    case "error":
                        backendError = root.GetProperty("message").GetString();
                        break;
                }
            }
            catch (JsonException)
            {
                onLog(line);
            }
        }

        await process.WaitForExitAsync();
        cancellationToken.ThrowIfCancellationRequested();
        var error = (await stderr).Trim();
        if (process.ExitCode == 130) throw new OperationCanceledException();
        if (!string.IsNullOrEmpty(backendError))
        {
            throw new InvalidOperationException(backendError);
        }
        if (process.ExitCode != 0 && !(process.ExitCode == 3 && partialDetails is not null))
        {
            throw new InvalidOperationException(string.IsNullOrWhiteSpace(error) ? $"Backend exited with code {process.ExitCode}" : error);
        }

        if (onPurchasePlan is null && onCatalog is null && onSession is null && string.IsNullOrWhiteSpace(outputPath))
        {
            throw new InvalidOperationException("后端未返回输出文件。");
        }
        return outputPath;
    }

    private static SourceCatalog ReadSourceCatalog(JsonElement root)
    {
        var volumes = root.GetProperty("volumes").EnumerateArray()
            .Select(item => new SourceVolume(
                item.GetProperty("id").GetString()!,
                item.GetProperty("title").GetString()!,
                item.GetProperty("chapter_count").GetInt32(),
                item.TryGetProperty("first_chapter_title", out var title) ? title.GetString() ?? "" : "",
                item.TryGetProperty("front_matter_detection", out var detection) ? detection.GetString() ?? "unknown" : "unknown"))
            .ToArray();
        if (!root.TryGetProperty("resource_posts", out var posts) || posts.ValueKind != JsonValueKind.Array)
        {
            return new SourceCatalog(volumes, null);
        }
        var resources = posts.EnumerateArray().Select(item => new SourceResourcePost(
            item.GetProperty("volume_title").GetString()!,
            item.GetProperty("chapter_title").GetString()!,
            item.GetProperty("reader_url").GetString()!,
            item.GetProperty("access").GetString()!,
            item.GetProperty("coin_price").GetInt32(),
            item.GetProperty("links").EnumerateArray()
                .Select(link => new SourceResourceLink(link[0].GetString()!, link[1].GetString()!))
                .ToArray(),
            item.GetProperty("chapter_id").GetString()!)).ToArray();
        return new SourceCatalog(volumes, resources);
    }

    private static ProcessStartInfo CreateBaseStartInfo()
    {
        var backendExe = AppPaths.BackendExecutable;
        ProcessStartInfo psi;
        if (!string.IsNullOrWhiteSpace(backendExe))
        {
            psi = new ProcessStartInfo(backendExe);
        }
        else
        {
            var script = AppPaths.BackendScript ?? throw new FileNotFoundException("Cannot locate main_backend.py or KindleEpubFixer.Backend.exe.");
            psi = new ProcessStartInfo(AppPaths.PythonExecutable);
            psi.ArgumentList.Add(script);
        }

        psi.UseShellExecute = false;
        psi.RedirectStandardOutput = true;
        psi.RedirectStandardError = true;
        psi.StandardOutputEncoding = Encoding.UTF8;
        psi.StandardErrorEncoding = Encoding.UTF8;
        psi.CreateNoWindow = true;
        psi.Environment["KINDLE_EPUB_FIXER_FONT_DIRS"] = AppPaths.FontSearchPath;
        return psi;
    }

    private static ProcessStartInfo CreateStartInfo(string inputPath, string? outputDirectory)
    {
        var psi = CreateBaseStartInfo();
        psi.ArgumentList.Add("--input");
        psi.ArgumentList.Add(inputPath);
        if (!string.IsNullOrWhiteSpace(outputDirectory))
        {
            psi.ArgumentList.Add("--output-dir");
            psi.ArgumentList.Add(outputDirectory);
        }

        return psi;
    }

    private ProcessStartInfo CreateSourceStartInfo()
    {
        var psi = CreateBaseStartInfo();
        if (allowFakeIp)
        {
            psi.ArgumentList.Add("--allow-fake-ip");
        }
        return psi;
    }

    private ProcessStartInfo CreateNovelStartInfo(
        string sourceId,
        string bookUrl,
        string? outputDirectory,
        string? cookieFile,
        string? userAgent,
        bool autoPurchase,
        int? maxPurchaseCost,
        int? maxChapters,
        int? chapterStart,
        int? chapterEnd)
    {
        var psi = CreateSourceStartInfo();
        psi.ArgumentList.Add("--novel-source");
        psi.ArgumentList.Add(sourceId);
        psi.ArgumentList.Add("--novel-url");
        psi.ArgumentList.Add(bookUrl);
        if (!string.IsNullOrWhiteSpace(outputDirectory))
        {
            psi.ArgumentList.Add("--output-dir");
            psi.ArgumentList.Add(outputDirectory);
        }
        if (!string.IsNullOrWhiteSpace(cookieFile))
        {
            psi.ArgumentList.Add("--novel-cookie-file");
            psi.ArgumentList.Add(cookieFile);
        }
        if (!string.IsNullOrWhiteSpace(userAgent))
        {
            psi.ArgumentList.Add("--novel-user-agent");
            psi.ArgumentList.Add(userAgent);
        }
        if (autoPurchase)
        {
            psi.ArgumentList.Add("--novel-auto-purchase");
            if (maxPurchaseCost is not null)
            {
                psi.ArgumentList.Add("--novel-max-purchase-cost");
                psi.ArgumentList.Add(maxPurchaseCost.Value.ToString());
            }
        }
        if (maxChapters is > 0)
        {
            psi.ArgumentList.Add("--max-chapters");
            psi.ArgumentList.Add(maxChapters.Value.ToString());
        }
        if (chapterStart is > 0)
        {
            psi.ArgumentList.Add("--chapter-start");
            psi.ArgumentList.Add(chapterStart.Value.ToString());
        }
        if (chapterEnd is > 0)
        {
            psi.ArgumentList.Add("--chapter-end");
            psi.ArgumentList.Add(chapterEnd.Value.ToString());
        }

        return psi;
    }

    private ProcessStartInfo CreateMasiroPreviewStartInfo(
        string bookUrl,
        string? cookieFile,
        string? userAgent,
        int? maxChapters,
        int? chapterStart,
        int? chapterEnd)
    {
        var psi = CreateSourceStartInfo();
        psi.ArgumentList.Add("--masiro-url");
        psi.ArgumentList.Add(bookUrl);
        psi.ArgumentList.Add("--masiro-preview");
        if (!string.IsNullOrWhiteSpace(cookieFile))
        {
            psi.ArgumentList.Add("--masiro-cookie-file");
            psi.ArgumentList.Add(cookieFile);
        }
        if (!string.IsNullOrWhiteSpace(userAgent))
        {
            psi.ArgumentList.Add("--masiro-user-agent");
            psi.ArgumentList.Add(userAgent);
        }
        if (maxChapters is > 0)
        {
            psi.ArgumentList.Add("--max-chapters");
            psi.ArgumentList.Add(maxChapters.Value.ToString());
        }
        if (chapterStart is > 0)
        {
            psi.ArgumentList.Add("--chapter-start");
            psi.ArgumentList.Add(chapterStart.Value.ToString());
        }
        if (chapterEnd is > 0)
        {
            psi.ArgumentList.Add("--chapter-end");
            psi.ArgumentList.Add(chapterEnd.Value.ToString());
        }
        return psi;
    }
}
