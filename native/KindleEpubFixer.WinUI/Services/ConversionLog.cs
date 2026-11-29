using System.Text.RegularExpressions;

namespace KindleEpubFixer.WinUI.Services;

internal static class ConversionLog
{
    private static readonly (string Prefix, string Label)[] Labels =
    [
        ("[Validation Warning] ", "校验 · "),
        ("[Validation Error] ", "校验错误 · "),
        ("[Warning] ", "提醒 · "),
        ("[Error] ", "错误 · "),
        ("[Slow] ", "慢速队列 · "),
    ];

    public static bool IsWarning(string message) =>
        message.StartsWith("[Warning]", StringComparison.Ordinal)
        || message.StartsWith("[Validation", StringComparison.Ordinal);

    public static string Format(string message)
    {
        var text = message.Trim();
        text = text switch
        {
            "Output EPUB validation passed" => "EPUB 结构校验通过",
            "[Validation Warning] Output EPUB has issues:" => "校验 · 输出文件有待检查的问题",
            "Converting source data to Kindle EPUB" => "正在生成 EPUB",
            "Sanitized OPF metadata conservatively" => "已修复 OPF 元数据",
            "Updated language metadata from book content" => "已更新语言元数据",
            "Detected book type: novel" => "书籍类型 · 小说",
            "Detected book type: comic" => "书籍类型 · 漫画",
            "Detected layout mode: reflowable" => "版式 · 可重排",
            "Detected layout mode: pre-paginated" => "版式 · 固定版式",
            "Layout-sensitive structure detected; using preserve-layout repair mode" => "检测到布局敏感内容，已启用保留原版式模式",
            _ => text,
        };
        text = Regex.Replace(text, @"^Reading chapter (\d+/\d+)(?: \((normal|slow), attempt (\d+)\))?: (.+)$", match =>
        {
            var retry = match.Groups[3].Value is "" or "1" ? "" : $"（第 {match.Groups[3].Value} 次尝试）";
            return $"读取章节 {match.Groups[1].Value} · {match.Groups[4].Value}{retry}";
        });
        text = Regex.Replace(text, @"^Preparing chapter (\d+/\d+): (.+)$", "整理章节 $1 · $2");
        text = Regex.Replace(text, @"^Reading (.+) source data$", "读取 $1 书籍信息");
        text = Regex.Replace(text, @"^\[Warning\] Chapter skipped after retries: (.+)$", "提醒 · 重试后仍无法读取，已跳过章节 · $1");
        text = Regex.Replace(text, @"^Converted (\d+) WebP images$", "已转换 $1 张 WebP 图片");
        text = Regex.Replace(text, @"^Detected book type: (.+)$", "书籍类型 · $1");
        text = Regex.Replace(text, @"^Detected layout mode: (.+)$", "版式 · $1");
        foreach (var (prefix, label) in Labels)
        {
            if (text.StartsWith(prefix, StringComparison.Ordinal))
            {
                text = label + text[prefix.Length..];
                break;
            }
        }
        return text.StartsWith("- ", StringComparison.Ordinal) ? $"  • {text[2..]}" : $"{DateTime.Now:HH:mm:ss}  {text}";
    }
}
