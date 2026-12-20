using KindleEpubFixer.WinUI.Services;
using System.Text.Json;

foreach (var (payload, expected) in new (string, string?)[]
{
    ("""{"event":"done","output":"legacy.epub"}""", null),
    ("""{"status":"success","outputs":["a.epub","b.epub"]}""", null),
    ("""{"status":"partial","missing_chapters":["第三章"],"errors":[]}""", "缺少 1 章（第三章）"),
    ("""{"status":"partial","errors":["字体缺失"]}""", "字体缺失")
})
{
    using var data = JsonDocument.Parse(payload);
    if (BackendProgress.PartialMessage(data.RootElement) != expected)
        throw new InvalidDataException("Incorrect desktop status");
}
Console.WriteLine("Desktop status mapping OK");
