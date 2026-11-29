using System.Collections.ObjectModel;
using System.ComponentModel;

namespace KindleEpubFixer.WinUI.Models;

public sealed class EpubTask(string filePath) : INotifyPropertyChanged
{
    private string _status = "等待修复";

    public event PropertyChangedEventHandler? PropertyChanged;

    public string FilePath { get; } = filePath;
    public string Name { get; } = Path.GetFileName(filePath);
    public string DetailsLabel => $"查看 {Name} 的详情";
    public ObservableCollection<string> Logs { get; } = new();
    public string Output { get; set; } = string.Empty;
    public bool IsComplete { get; set; }

    public string Status
    {
        get => _status;
        set
        {
            if (_status != value)
            {
                _status = value;
                PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(nameof(Status)));
            }
        }
    }
}
