using KindleEpubFixer.WinUI.Models;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.ApplicationModel.DataTransfer;

namespace KindleEpubFixer.WinUI.Views;

public sealed partial class TaskDetailsDialog : ContentDialog
{
    private readonly EpubTask _task;

    public TaskDetailsDialog(EpubTask task)
    {
        _task = task;
        InitializeComponent();
        BookName.Text = task.Name;
        InputPath.Text = task.FilePath;
        RefreshStatus();
        RefreshLogs();
    }

    internal async Task<ContentDialogResult> ShowDetailsAsync()
    {
        var root = XamlRoot;
        UpdateScrollHeight();
        root.Changed += OnRootChanged;
        _task.PropertyChanged += OnStatusChanged;
        _task.Logs.CollectionChanged += OnLogsChanged;
        try
        {
            return await ShowAsync();
        }
        finally
        {
            root.Changed -= OnRootChanged;
            _task.PropertyChanged -= OnStatusChanged;
            _task.Logs.CollectionChanged -= OnLogsChanged;
        }
    }

    private void OnRootChanged(XamlRoot sender, XamlRootChangedEventArgs args) => UpdateScrollHeight();

    private void UpdateScrollHeight() => DetailsScroll.MaxHeight = Math.Clamp(XamlRoot.Size.Height - 160, 96, 420);

    private void OnStatusChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs args) => RefreshStatus();

    private void OnLogsChanged(object? sender, System.Collections.Specialized.NotifyCollectionChangedEventArgs args) => RefreshLogs();

    private void RefreshStatus()
    {
        StatusText.Text = _task.Status;
        OutputPath.Text = _task.Output;
        OutputPanel.Visibility = _task.IsComplete ? Visibility.Visible : Visibility.Collapsed;
        PrimaryButtonText = _task.IsComplete ? "打开输出文件夹" : string.Empty;
        DefaultButton = _task.IsComplete ? ContentDialogButton.Primary : ContentDialogButton.Close;
    }

    private void RefreshLogs()
    {
        CopyLogButton.Visibility = _task.Logs.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
        LogText.Text = _task.Logs.Count > 0
            ? string.Join(Environment.NewLine, _task.Logs)
            : "开始修复后会在此显示日志。";
    }

    private void CopyLog_Click(object sender, RoutedEventArgs e)
    {
        var data = new DataPackage();
        data.SetText(LogText.Text);
        Clipboard.SetContent(data);
    }
}
