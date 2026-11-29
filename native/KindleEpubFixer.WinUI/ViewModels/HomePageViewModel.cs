using System.Collections.ObjectModel;
using KindleEpubFixer.WinUI.Models;

namespace KindleEpubFixer.WinUI.ViewModels;

public sealed class HomePageViewModel
{
    public ObservableCollection<EpubTask> Tasks { get; } = new();

    public bool AddFile(string path)
    {
        if (!string.Equals(Path.GetExtension(path), ".epub", StringComparison.OrdinalIgnoreCase))
        {
            return false;
        }

        var resolved = Path.GetFullPath(path);
        if (Tasks.Any(task => string.Equals(task.FilePath, resolved, StringComparison.OrdinalIgnoreCase)))
        {
            return false;
        }

        Tasks.Add(new EpubTask(resolved));
        return true;
    }
}
