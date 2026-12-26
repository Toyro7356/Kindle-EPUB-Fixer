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

using var catalog = JsonDocument.Parse("""
    {"event":"volumes","original_title":"【完结】 作品","title":"作品","resource_posts":null,
     "volumes":[{"id":"7","title":"１巻（2024-03-25 完本）","chapter_count":5,
                 "export_label":"01","number_detected":true,"front_matter_detection":"title"},
                {"id":"8","title":"番外","chapter_count":2,"export_label":"番外","number_detected":false},
                {"id":"9","title":"外传 第３巻（下）【台版】","chapter_count":2,
                 "export_label":"外传 03 下 台版","number_detected":true},
                {"id":"10","title":"第4～第6卷 合集","chapter_count":6,"export_label":"04–06 合集","number_detected":true}]}
    """);
var result = BackendRunner.ReadSourceCatalog(catalog.RootElement);
if (result.Title != "作品" || result.OriginalTitle != "【完结】 作品" ||
    result.Volumes is not [{ Id: "7", ExportLabel: "01", NumberDetected: true, FrontMatterDetection: "title" },
                           { Id: "8", ExportLabel: "番外", NumberDetected: false },
                           { Id: "9", Title: "外传 第３巻（下）【台版】", ExportLabel: "外传 03 下 台版", NumberDetected: true },
                           { Id: "10", ExportLabel: "04–06 合集", NumberDetected: true }])
    throw new InvalidDataException("Incorrect title or volume labels");
Console.WriteLine("Desktop title and volume mapping OK");

using var nested = JsonDocument.Parse("""
    {"title":"作品","original_title":"作品 | 完结","chapter_count":3,
     "recognition":{"summary":"置信度高 · 真白萌详情区书名"},"conflicts":["文件夹名称不同"],
     "volumes":[{"id":"12","title":"第一卷","ancestors":[{"title":"外传"}],
                 "chapter_count":3,"export_label":"01","number_detected":true,
                 "recognition":{"summary":"置信度中 · 卷号"}}]}
    """);
var grouped = BackendRunner.ReadSourceCatalog(nested.RootElement);
if (!grouped.Evidence.Contains("置信度高") || !grouped.Evidence.Contains("文件夹名称不同") ||
    grouped.ChapterCount != 3 || grouped.Volumes is not [{ Id: "12", ParentPath: "外传", Evidence: "置信度中 · 卷号" }])
    throw new InvalidDataException("Missing directory context or evidence");
var preview = new System.Diagnostics.ProcessStartInfo();
BackendRunner.AddVolumeArguments(preview, ["12", "esj-43"], true);
if (!preview.ArgumentList.SequenceEqual(new[] { "--novel-volume=12", "--novel-volume=esj-43", "--novel-split-volumes" }))
    throw new InvalidDataException("Inconsistent volume arguments");
Console.WriteLine("Desktop catalog context and quotation arguments OK");
