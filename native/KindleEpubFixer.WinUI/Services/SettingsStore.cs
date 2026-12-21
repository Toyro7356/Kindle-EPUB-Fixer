using System.Text.Json;
using KindleEpubFixer.WinUI.Models;

namespace KindleEpubFixer.WinUI.Services;

public sealed class SettingsStore
{
    private static readonly JsonSerializerOptions JsonOptions = new() { WriteIndented = true };

    public string DefaultOutputDirectory { get; set; } = string.Empty;
    public string Theme { get; set; } = "system";
    public bool AllowFakeIp { get; set; }
    public bool RememberEsjzoneCookie { get; set; }
    public string EsjzoneCookie { get; set; } = string.Empty;
    public bool RememberMasiroCookie { get; set; }
    public string MasiroCookie { get; set; } = string.Empty;
    public string MasiroUserAgent { get; set; } = string.Empty;
    public bool RememberLightNovelCookie { get; set; }
    public string LightNovelCookie { get; set; } = string.Empty;

    public List<FontAlias> LoadAliases()
    {
        var aliases = new List<FontAlias>();
        if (File.Exists(AppPaths.FontSettingsPath))
        {
            using var doc = JsonDocument.Parse(File.ReadAllText(AppPaths.FontSettingsPath));
            if (doc.RootElement.TryGetProperty("family_aliases", out var familyAliases))
            {
                foreach (var item in familyAliases.EnumerateObject().OrderBy(item => item.Name))
                {
                    var value = item.Value.ValueKind == JsonValueKind.Array
                        ? string.Join(", ", item.Value.EnumerateArray().Select(entry => entry.GetString()).Where(entry => !string.IsNullOrWhiteSpace(entry)))
                        : item.Value.GetString() ?? string.Empty;
                    aliases.Add(new FontAlias(item.Name, value));
                }
            }
        }

        AddDefaultAlias(aliases, "仿宋", "Zhuque Fangsong (technical preview), 朱雀仿宋（预览测试版）");
        AddDefaultAlias(aliases, "宋体", "serif, STSong, Songti SC");
        AddDefaultAlias(aliases, "黑体", "sans-serif, Microsoft YaHei, SimHei");
        AddDefaultAlias(aliases, "楷体", "STKai, KaiTi, serif");
        AddDefaultAlias(aliases, "幼圆", "STYuan, YouYuan, sans-serif");
        return aliases;
    }

    public void LoadAppSettings()
    {
        DefaultOutputDirectory = string.Empty;
        Theme = "system";
        AllowFakeIp = false;
        RememberEsjzoneCookie = false;
        EsjzoneCookie = string.Empty;
        RememberMasiroCookie = false;
        MasiroCookie = string.Empty;
        MasiroUserAgent = string.Empty;
        RememberLightNovelCookie = false;
        LightNovelCookie = string.Empty;
        if (!File.Exists(AppPaths.AppSettingsPath))
        {
            return;
        }

        try
        {
            using var doc = JsonDocument.Parse(File.ReadAllText(AppPaths.AppSettingsPath));
            if (doc.RootElement.TryGetProperty("default_output_dir", out var output))
            {
                DefaultOutputDirectory = output.GetString() ?? string.Empty;
            }
            if (doc.RootElement.TryGetProperty("theme", out var theme) && theme.ValueKind == JsonValueKind.String)
            {
                Theme = theme.GetString() switch
                {
                    "light" => "light",
                    "dark" => "dark",
                    _ => "system",
                };
            }
            AllowFakeIp = doc.RootElement.TryGetProperty("allow_fake_ip", out var allowFakeIp)
                && allowFakeIp.ValueKind == JsonValueKind.True;
            if (doc.RootElement.TryGetProperty("remember_esjzone_cookie", out var remember))
            {
                RememberEsjzoneCookie = remember.ValueKind == JsonValueKind.True;
            }
            if (doc.RootElement.TryGetProperty("esjzone_cookie", out var cookie))
            {
                EsjzoneCookie = cookie.GetString() ?? string.Empty;
            }
            if (doc.RootElement.TryGetProperty("remember_masiro_cookie", out var rememberMasiro))
            {
                RememberMasiroCookie = rememberMasiro.ValueKind == JsonValueKind.True;
            }
            if (doc.RootElement.TryGetProperty("masiro_cookie", out var masiroCookie))
            {
                MasiroCookie = masiroCookie.GetString() ?? string.Empty;
            }
            if (doc.RootElement.TryGetProperty("masiro_user_agent", out var masiroUserAgent))
            {
                MasiroUserAgent = masiroUserAgent.GetString() ?? string.Empty;
            }
            RememberLightNovelCookie = doc.RootElement.TryGetProperty("remember_lightnovel_cookie", out var rememberLightNovel)
                && rememberLightNovel.ValueKind == JsonValueKind.True;
            if (RememberLightNovelCookie && doc.RootElement.TryGetProperty("lightnovel_cookie", out var lightNovelCookie))
            {
                LightNovelCookie = lightNovelCookie.GetString() ?? string.Empty;
            }
        }
        catch (Exception ex) when (ex is JsonException or IOException or UnauthorizedAccessException)
        {
            DefaultOutputDirectory = string.Empty;
            Theme = "system";
            AllowFakeIp = false;
            RememberEsjzoneCookie = false;
            EsjzoneCookie = string.Empty;
            RememberMasiroCookie = false;
            MasiroCookie = string.Empty;
            MasiroUserAgent = string.Empty;
            RememberLightNovelCookie = false;
            LightNovelCookie = string.Empty;
        }
    }

    public void SaveAppSettings()
    {
        var payload = new Dictionary<string, object?>
        {
            ["default_output_dir"] = DefaultOutputDirectory,
            ["theme"] = Theme,
            ["allow_fake_ip"] = AllowFakeIp,
            ["remember_esjzone_cookie"] = RememberEsjzoneCookie,
            ["esjzone_cookie"] = RememberEsjzoneCookie ? EsjzoneCookie : string.Empty,
            ["remember_masiro_cookie"] = RememberMasiroCookie,
            ["masiro_cookie"] = RememberMasiroCookie ? MasiroCookie : string.Empty,
            ["masiro_user_agent"] = RememberMasiroCookie ? MasiroUserAgent : string.Empty,
            ["remember_lightnovel_cookie"] = RememberLightNovelCookie,
            ["lightnovel_cookie"] = RememberLightNovelCookie ? LightNovelCookie : string.Empty,
        };
        WriteAtomically(AppPaths.AppSettingsPath, JsonSerializer.Serialize(payload, JsonOptions));
    }

    public void SaveAliases(IEnumerable<FontAlias> aliases)
    {
        var familyAliases = aliases
            .Where(alias => !string.IsNullOrWhiteSpace(alias.Family) && !string.IsNullOrWhiteSpace(alias.Fallbacks))
            .ToDictionary(
                alias => alias.Family,
                alias => alias.Fallbacks.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries));

        var payload = new Dictionary<string, object>
        {
            ["family_aliases"] = familyAliases,
        };
        WriteAtomically(AppPaths.FontSettingsPath, JsonSerializer.Serialize(payload, JsonOptions));
    }

    internal static WindowPlacement? LoadWindowPlacement()
    {
        try
        {
            var path = AppPaths.WindowPlacementPath;
            return File.Exists(path) ? JsonSerializer.Deserialize<WindowPlacement>(File.ReadAllText(path)) : null;
        }
        catch (Exception ex) when (ex is JsonException or IOException or UnauthorizedAccessException)
        {
            return null;
        }
    }

    internal static void SaveWindowPlacement(WindowPlacement placement)
    {
        try
        {
            WriteAtomically(AppPaths.WindowPlacementPath, JsonSerializer.Serialize(placement, JsonOptions));
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            System.Diagnostics.Debug.WriteLine(ex.Message);
        }
    }

    private static void WriteAtomically(string path, string content)
    {
        var temporary = $"{path}.{Guid.NewGuid():N}.tmp";
        try
        {
            File.WriteAllText(temporary, content);
            File.Move(temporary, path, overwrite: true);
        }
        finally
        {
            if (File.Exists(temporary))
            {
                File.Delete(temporary);
            }
        }
    }

    private static void AddDefaultAlias(List<FontAlias> aliases, string family, string fallbacks)
    {
        if (aliases.Any(alias => string.Equals(alias.Family, family, StringComparison.OrdinalIgnoreCase)))
        {
            return;
        }

        aliases.Add(new FontAlias(family, fallbacks));
    }
}
