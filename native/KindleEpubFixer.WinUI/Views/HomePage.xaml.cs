using System.Collections.Specialized;
using System.ComponentModel;
using KindleEpubFixer.WinUI.Models;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using KindleEpubFixer.WinUI.Services;
using KindleEpubFixer.WinUI.ViewModels;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.ApplicationModel.DataTransfer;
using Windows.Storage;
using Windows.Storage.Pickers;
using WinRT.Interop;

namespace KindleEpubFixer.WinUI.Views;

public sealed partial class HomePage : UserControl
{
    private readonly MainWindow _window;
    private readonly BackendRunner _backend = new();
    private CancellationTokenSource? _cancellation;
    private EpubTask? _detailTask;
    private string _loadedOutputDirectory = string.Empty;

    public HomePage(MainWindow window)
    {
        _window = window;
        InitializeComponent();
        RefreshOutputHint();
    }

    public HomePageViewModel ViewModel { get; } = new();

    public void RefreshOutputHint()
    {
        var directory = _window.Settings.DefaultOutputDirectory;
        if (OutputDirectoryBox.Text == _loadedOutputDirectory)
        {
            OutputDirectoryBox.Text = directory;
        }
        _loadedOutputDirectory = directory;
        UpdateOutputButtons();
    }

    private async void AddFiles_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            var picker = new FileOpenPicker();
            picker.FileTypeFilter.Add(".epub");
            InitializeWithWindow.Initialize(picker, WindowNative.GetWindowHandle(_window));
            AddFiles(await picker.PickMultipleFilesAsync());
        }
        catch (Exception ex)
        {
            ShowResult("无法打开文件选择器", ex.Message, InfoBarSeverity.Error);
        }
    }

    private void Queue_DragOver(object sender, DragEventArgs e)
    {
        if (_cancellation is null && e.DataView.Contains(StandardDataFormats.StorageItems))
        {
            e.AcceptedOperation = DataPackageOperation.Copy;
            e.DragUIOverride.Caption = "添加到 EPUB 队列";
        }
    }

    private async void Queue_Drop(object sender, DragEventArgs e)
    {
        if (e.DataView.Contains(StandardDataFormats.StorageItems))
        {
            var deferral = e.GetDeferral();
            try
            {
                AddFiles((await e.DataView.GetStorageItemsAsync()).OfType<StorageFile>());
            }
            catch (Exception ex)
            {
                ShowResult("无法读取拖入的文件", ex.Message, InfoBarSeverity.Error);
            }
            finally
            {
                deferral.Complete();
            }
        }
    }

    private void AddFiles(IEnumerable<StorageFile> files)
    {
        if (_cancellation is not null)
        {
            return;
        }

        var candidates = files.ToArray();
        if (candidates.Length == 0)
        {
            return;
        }

        var added = candidates.Count(file => ViewModel.AddFile(file.Path));
        ResultBar.IsOpen = false;
        if (added < candidates.Length)
        {
            ShowResult("部分文件未加入队列", "只接受尚未加入队列的 EPUB 文件。", InfoBarSeverity.Informational);
        }
        UpdateQueue();
    }

    private async void StartButton_Click(object sender, RoutedEventArgs e)
    {
        var pending = ViewModel.Tasks.Where(task => !task.IsComplete).ToArray();
        if (_cancellation is not null || pending.Length == 0)
        {
            return;
        }

        if (!TrySaveOutput())
        {
            return;
        }

        using var cancellation = new CancellationTokenSource();
        _cancellation = cancellation;
        var outputDirectory = _window.Settings.DefaultOutputDirectory;
        var succeeded = 0;
        var failed = 0;
        var hasWarnings = false;
        ResultBar.IsOpen = false;
        OverallProgress.Value = 0;
        OverallProgress.Visibility = Visibility.Visible;
        BatchStatus.Visibility = Visibility.Visible;
        CancelButton.IsEnabled = true;
        UpdateQueue();
        try
        {
            foreach (var task in pending)
            {
                if (cancellation.IsCancellationRequested)
                {
                    break;
                }

                var completed = succeeded + failed;
                BatchStatus.Text = $"正在修复第 {completed + 1} / {pending.Length} 本";
                task.Status = "正在修复";
                task.Logs.Clear();
                var validationWarning = false;
                try
                {
                    var output = await _backend.ProcessAsync(
                        task.FilePath,
                        outputDirectory,
                        message =>
                        {
                            task.Logs.Add(ConversionLog.Format(message));
                            validationWarning |= ConversionLog.IsWarning(message);
                        },
                        progress => OverallProgress.Value = (completed + Math.Clamp(progress.Progress, 0, 100) / 100.0) * 100 / pending.Length,
                        cancellation.Token);

                    task.Output = output;
                    task.IsComplete = true;
                    task.Status = validationWarning ? "已修复 · 有校验提示" : "已修复";
                    hasWarnings |= validationWarning;
                    succeeded++;
                }
                catch (OperationCanceledException)
                {
                    task.Status = "已取消";
                    break;
                }
                catch (Exception ex)
                {
                    task.Logs.Add(ConversionLog.Format($"[Error] {ex.Message}"));
                    task.Status = "修复失败";
                    failed++;
                }

                OverallProgress.Value = (succeeded + failed) * 100.0 / pending.Length;
            }
        }
        finally
        {
            _cancellation = null;
            OverallProgress.Visibility = Visibility.Collapsed;
            BatchStatus.Visibility = Visibility.Collapsed;
            UpdateQueue();
        }

        if (cancellation.IsCancellationRequested)
        {
            ShowResult("已取消修复", $"已修复 {succeeded} 本，失败 {failed} 本。其余文件可继续修复。", InfoBarSeverity.Warning);
        }
        else if (failed > 0 || hasWarnings)
        {
            ShowResult("修复结束，请查看详情", $"已修复 {succeeded} 本，失败 {failed} 本。", succeeded == 0 ? InfoBarSeverity.Error : InfoBarSeverity.Warning);
        }
        else
        {
            ShowResult("修复完成", $"已修复 {succeeded} 本。可从文件详情打开输出位置。", InfoBarSeverity.Success);
        }
    }

    private void Cancel_Click(object sender, RoutedEventArgs e)
    {
        CancelButton.IsEnabled = false;
        BatchStatus.Text = "正在取消修复…";
        _cancellation?.Cancel();
    }

    private void SelectAll_Click(object sender, RoutedEventArgs e) => TaskList.SelectAll();

    private void RemoveSelected_Click(object sender, RoutedEventArgs e) => RemoveTasks(TaskList.SelectedItems.OfType<EpubTask>());

    private void RemoveTasks(IEnumerable<EpubTask> tasks)
    {
        if (_cancellation is null)
        {
            foreach (var task in tasks.ToArray())
            {
                if (task == _detailTask)
                {
                    CloseDetails();
                }
                ViewModel.Tasks.Remove(task);
            }
            ResultBar.IsOpen = false;
            UpdateQueue();
        }
    }

    private void ClearList_Click(object sender, RoutedEventArgs e)
    {
        if (_cancellation is null)
        {
            CloseDetails();
            ViewModel.Tasks.Clear();
            ResultBar.IsOpen = false;
            UpdateQueue();
        }
    }

    private void TaskList_SelectionChanged(object sender, SelectionChangedEventArgs e) => UpdateQueue();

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
                OutputDirectoryBox.Text = folder.Path;
                TrySaveOutput();
            }
        }
        catch (Exception ex)
        {
            ShowResult("无法选择输出文件夹", ex.Message, InfoBarSeverity.Error);
        }
    }

    private void ResetOutput_Click(object sender, RoutedEventArgs e)
    {
        OutputDirectoryBox.Text = string.Empty;
        TrySaveOutput();
    }

    private void SaveOutput_Click(object sender, RoutedEventArgs e) => TrySaveOutput();

    private void OutputDirectoryBox_TextChanged(object sender, TextChangedEventArgs e)
    {
        if (SaveOutputButton is not null && ResetOutputButton is not null)
        {
            UpdateOutputButtons();
        }
    }

    private void UpdateOutputButtons()
    {
        var directory = OutputDirectoryBox.Text.Trim();
        SaveOutputButton.IsEnabled = _cancellation is null && directory != _window.Settings.DefaultOutputDirectory;
        ResetOutputButton.IsEnabled = _cancellation is null && (directory.Length > 0 || _loadedOutputDirectory.Length > 0);
    }

    private bool TrySaveOutput()
    {
        var directory = OutputDirectoryBox.Text.Trim();
        var previous = _window.Settings.DefaultOutputDirectory;
        try
        {
            if (directory.Length > 0)
            {
                if (!Path.IsPathFullyQualified(directory))
                {
                    throw new ArgumentException("请填写完整的文件夹路径，或使用「浏览…」选择。");
                }
                directory = Path.GetFullPath(directory);
                if (File.Exists(directory))
                {
                    throw new ArgumentException("所选路径指向文件，请选择文件夹。");
                }
            }
            if (directory != previous)
            {
                _window.Settings.DefaultOutputDirectory = directory;
                _window.Settings.SaveAppSettings();
            }
            OutputDirectoryBox.Text = directory;
            _loadedOutputDirectory = directory;
            UpdateOutputButtons();
            return true;
        }
        catch (Exception ex)
        {
            _window.Settings.DefaultOutputDirectory = previous;
            ShowResult("无法保存输出位置", ex.Message, InfoBarSeverity.Error);
            return false;
        }
    }

    private void RemoveSelected_Invoked(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        RemoveTasks(TaskList.SelectedItems.OfType<EpubTask>());
        args.Handled = true;
    }

    private void SelectAll_Invoked(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        TaskList.SelectAll();
        args.Handled = true;
    }

    private void TaskList_ContextRequested(UIElement sender, ContextRequestedEventArgs args)
    {
        var element = args.OriginalSource as DependencyObject
            ?? FocusManager.GetFocusedElement(XamlRoot) as DependencyObject;
        ListViewItem? row = null;
        while (element is not null && element != TaskList)
        {
            if (element is ListViewItem item)
            {
                row = item;
                break;
            }
            element = VisualTreeHelper.GetParent(element);
        }
        if (row is null || TaskList.ItemFromContainer(row) is not EpubTask task)
        {
            return;
        }

        var menu = new MenuFlyout();
        var details = new MenuFlyoutItem { Text = "查看详情", Icon = new SymbolIcon(Symbol.Document) };
        details.Click += (_, _) => OpenDetails(task);
        menu.Items.Add(details);
        if (task.IsComplete)
        {
            var output = new MenuFlyoutItem { Text = "打开输出文件夹", Icon = new SymbolIcon(Symbol.Folder) };
            output.Click += async (_, _) => await OpenOutputAsync(task);
            menu.Items.Add(output);
        }

        var selected = TaskList.SelectedItems.Contains(task);
        var targets = selected ? TaskList.SelectedItems.OfType<EpubTask>().ToArray() : [task];
        var remove = new MenuFlyoutItem
        {
            Text = targets.Length > 1 ? $"移除所选 {targets.Length} 项" : "移出队列",
            Icon = new SymbolIcon(Symbol.Remove),
            IsEnabled = _cancellation is null,
        };
        remove.Click += (_, _) => RemoveTasks(targets);
        menu.Items.Add(new MenuFlyoutSeparator());
        menu.Items.Add(remove);
        if (args.TryGetPosition(row, out var position))
        {
            menu.ShowAt(row, position);
        }
        else
        {
            menu.ShowAt(row);
        }
        args.Handled = true;
    }

    private void Details_Click(object sender, RoutedEventArgs e)
    {
        if (sender is HyperlinkButton { Tag: EpubTask task })
        {
            OpenDetails(task);
        }
    }

    private void OpenDetails(EpubTask task)
    {
        CloseDetails();
        _detailTask = task;
        task.PropertyChanged += Detail_PropertyChanged;
        task.Logs.CollectionChanged += Detail_LogsChanged;
        QueueCard.Visibility = Visibility.Collapsed;
        QueueCommands.Visibility = Visibility.Collapsed;
        OutputControls.Visibility = Visibility.Collapsed;
        BatchControls.Visibility = Visibility.Collapsed;
        DetailsCard.Visibility = Visibility.Visible;
        DetailName.Text = task.Name;
        DetailInput.Text = task.FilePath;
        RefreshDetails();
        BackToQueueButton.Focus(FocusState.Programmatic);
        UpdateQueue();
    }

    private void CloseDetails_Click(object sender, RoutedEventArgs e)
    {
        var task = _detailTask;
        CloseDetails();
        UpdateQueue();
        if (task is not null && TaskList.ContainerFromItem(task) is ListViewItem row)
        {
            row.Focus(FocusState.Programmatic);
        }
    }

    private void CloseDetails()
    {
        if (_detailTask is not null)
        {
            _detailTask.PropertyChanged -= Detail_PropertyChanged;
            _detailTask.Logs.CollectionChanged -= Detail_LogsChanged;
        }
        _detailTask = null;
        QueueCard.Visibility = Visibility.Visible;
        QueueCommands.Visibility = Visibility.Visible;
        OutputControls.Visibility = Visibility.Visible;
        BatchControls.Visibility = Visibility.Visible;
        DetailsCard.Visibility = Visibility.Collapsed;
    }

    private void Detail_PropertyChanged(object? sender, PropertyChangedEventArgs args) => RefreshDetails();

    private void Detail_LogsChanged(object? sender, NotifyCollectionChangedEventArgs args) => RefreshDetails();

    private void RefreshDetails()
    {
        if (_detailTask is not { } task)
        {
            return;
        }
        DetailStatus.Text = task.Status;
        DetailOutput.Text = task.Output;
        DetailOutputPanel.Visibility = task.IsComplete ? Visibility.Visible : Visibility.Collapsed;
        CopyDetailLogButton.IsEnabled = task.Logs.Count > 0;
        DetailLog.Text = task.Logs.Count == 0 ? "开始修复后会在此显示日志。" : string.Join(Environment.NewLine, task.Logs);
    }

    private void CopyDetailLog_Click(object sender, RoutedEventArgs e)
    {
        if (_detailTask is { Logs.Count: > 0 } task)
        {
            var data = new DataPackage();
            data.SetText(string.Join(Environment.NewLine, task.Logs));
            Clipboard.SetContent(data);
        }
    }

    private async void OpenDetailOutput_Click(object sender, RoutedEventArgs e)
    {
        if (_detailTask is { } task)
        {
            await OpenOutputAsync(task);
        }
    }

    private async Task OpenOutputAsync(EpubTask task)
    {
        var directory = Path.GetDirectoryName(task.Output);
        if (directory is null || !Directory.Exists(directory) || !await Windows.System.Launcher.LaunchFolderPathAsync(directory))
        {
            ShowResult("无法打开输出文件夹", task.Output, InfoBarSeverity.Warning);
        }
    }

    private void UpdateQueue()
    {
        var count = ViewModel.Tasks.Count;
        var selected = TaskList.SelectedItems.Count;
        var running = _cancellation is not null;
        QueueTitle.Text = count == 0 ? "文件队列" : $"文件队列（{count}）";
        if (selected > 0)
        {
            QueueTitle.Text += $" · 已选 {selected}";
        }
        EmptyState.Visibility = count == 0 ? Visibility.Visible : Visibility.Collapsed;
        TaskList.Visibility = count > 0 ? Visibility.Visible : Visibility.Collapsed;
        AddButton.IsEnabled = !running;
        SelectAllButton.IsEnabled = count > selected && !running && _detailTask is null;
        RemoveButton.IsEnabled = selected > 0 && !running && _detailTask is null;
        ClearButton.IsEnabled = count > 0 && !running;
        OutputDirectoryBox.IsEnabled = !running;
        BrowseOutputButton.IsEnabled = !running;
        UpdateOutputButtons();
        StartButton.Visibility = running ? Visibility.Collapsed : Visibility.Visible;
        StartButton.IsEnabled = ViewModel.Tasks.Any(task => !task.IsComplete);
        CancelButton.Visibility = running ? Visibility.Visible : Visibility.Collapsed;
    }

    private void ShowResult(string title, string message, InfoBarSeverity severity)
    {
        ResultBar.Title = title;
        ResultBar.Message = message;
        ResultBar.Severity = severity;
        ResultBar.IsOpen = true;
    }
}
