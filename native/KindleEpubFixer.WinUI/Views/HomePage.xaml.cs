using KindleEpubFixer.WinUI.Models;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Animation;
using KindleEpubFixer.WinUI.Services;
using KindleEpubFixer.WinUI.ViewModels;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.ApplicationModel.DataTransfer;
using Windows.Storage;
using Windows.Storage.Pickers;
using Windows.UI.ViewManagement;
using WinRT.Interop;

namespace KindleEpubFixer.WinUI.Views;

public sealed partial class HomePage : UserControl
{
    private readonly MainWindow _window;
    private readonly BackendRunner _backend = new();
    private CancellationTokenSource? _cancellation;
    private bool _detailsOpen;
    private Storyboard? _resultTransition;
    private bool _closingResult;
    private string _loadedOutputDirectory = string.Empty;

    public HomePage(MainWindow window)
    {
        _window = window;
        InitializeComponent();
        RefreshOutputHint();
    }

    public HomePageViewModel ViewModel { get; } = new();

    internal void CancelForShutdown() => _cancellation?.Cancel();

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
            e.DragUIOverride.Caption = "添加到修复列表";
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
        DismissResult();
        if (added < candidates.Length)
        {
            ShowResult("已跳过部分文件", "只能添加列表中尚未包含的 EPUB 文件。", InfoBarSeverity.Informational);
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
        var partial = 0;
        var hasWarnings = false;
        DismissResult();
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

                var completed = succeeded + partial + failed;
                BatchStatus.Text = $"正在修复第 {completed + 1} / {pending.Length} 本";
                task.Status = "正在修复";
                task.Logs.Clear();
                var validationWarning = false;
                string? partialDetails = null;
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
                        progress =>
                        {
                            partialDetails ??= progress.PartialDetails;
                            OverallProgress.Value = (completed + Math.Clamp(progress.Progress, 0, 100) / 100.0) * 100 / pending.Length;
                        },
                        cancellation.Token);

                    task.Output = output;
                    task.IsComplete = true;
                    task.Status = partialDetails is not null ? "部分完成 · 请查看详情" : validationWarning ? "已修复 · 有校验提示" : "已修复";
                    hasWarnings |= validationWarning;
                    if (partialDetails is null) succeeded++; else partial++;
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

                OverallProgress.Value = (succeeded + partial + failed) * 100.0 / pending.Length;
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
            ShowResult("已取消修复", $"已修复 {succeeded} 本，部分完成 {partial} 本，失败 {failed} 本。其余文件可继续修复。", InfoBarSeverity.Warning);
        }
        else if (failed > 0 || partial > 0 || hasWarnings)
        {
            ShowResult("修复结束，请查看详情", $"已修复 {succeeded} 本，部分完成 {partial} 本，失败 {failed} 本。", succeeded + partial == 0 ? InfoBarSeverity.Error : InfoBarSeverity.Warning);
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

    private void SelectAll_Click(object sender, RoutedEventArgs e)
    {
        if (TaskList.SelectedItems.Count == ViewModel.Tasks.Count)
        {
            TaskList.SelectedItems.Clear();
        }
        else
        {
            TaskList.SelectAll();
        }
    }

    private void RemoveSelected_Click(object sender, RoutedEventArgs e) => RemoveTasks(TaskList.SelectedItems.OfType<EpubTask>());

    private void RemoveTasks(IEnumerable<EpubTask> tasks)
    {
        if (_cancellation is null)
        {
            foreach (var task in tasks.ToArray())
            {
                ViewModel.Tasks.Remove(task);
            }
            DismissResult();
            UpdateQueue();
        }
    }

    private void ClearList_Click(object sender, RoutedEventArgs e)
    {
        if (_cancellation is null)
        {
            ViewModel.Tasks.Clear();
            DismissResult();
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
        details.Click += async (_, _) => await OpenDetailsAsync(task);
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
            Text = targets.Length > 1 ? $"移除所选 {targets.Length} 本" : "从列表移除",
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

    private async void Details_Click(object sender, RoutedEventArgs e)
    {
        if (sender is HyperlinkButton { Tag: EpubTask task })
        {
            await OpenDetailsAsync(task);
        }
    }

    private async Task OpenDetailsAsync(EpubTask task)
    {
        if (_detailsOpen)
        {
            return;
        }

        _detailsOpen = true;
        try
        {
            var dialog = new TaskDetailsDialog(task) { XamlRoot = XamlRoot, RequestedTheme = ActualTheme };
            if (await dialog.ShowDetailsAsync() == ContentDialogResult.Primary)
            {
                await OpenOutputAsync(task);
            }
        }
        finally
        {
            _detailsOpen = false;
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
        ListSummary.Text = selected switch
        {
            0 => count == 0 ? string.Empty : $"共 {count} 本",
            _ when selected == count => $"已全选 {count} 本",
            _ => $"已选 {selected} 本，共 {count} 本",
        };
        EmptyState.Visibility = count == 0 ? Visibility.Visible : Visibility.Collapsed;
        TaskList.Visibility = count > 0 ? Visibility.Visible : Visibility.Collapsed;
        AddButton.IsEnabled = !running;
        SelectAllButton.Label = count > 0 && selected == count ? "取消全选" : "全选";
        SelectAllButton.IsEnabled = count > 0 && !running;
        RemoveButton.IsEnabled = selected > 0 && !running;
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
        _closingResult = false;
        var alreadyOpen = ResultBar.IsOpen;
        ResultBar.Title = title;
        ResultBar.Message = message;
        ResultBar.Severity = severity;
        ResultHost.Visibility = Visibility.Visible;
        ResultBar.IsOpen = true;
        AnimateResult(show: true, alreadyOpen);
    }

    private void ResultBar_Closing(InfoBar sender, InfoBarClosingEventArgs args)
    {
        if (new UISettings().AnimationsEnabled && (!_closingResult || _resultTransition is not null))
        {
            args.Cancel = true;
            if (!_closingResult)
            {
                DispatcherQueue.TryEnqueue(DismissResult);
            }
        }
        else
        {
            ResultHost.Visibility = Visibility.Collapsed;
        }
    }

    private void DismissResult()
    {
        if (ResultBar.IsOpen && !_closingResult)
        {
            _closingResult = true;
            AnimateResult(show: false, alreadyOpen: true);
        }
    }

    private void AnimateResult(bool show, bool alreadyOpen)
    {
        var opacity = alreadyOpen ? ResultBar.Opacity : 0;
        var offset = alreadyOpen ? ResultOffset.Y : -8;
        _resultTransition?.Stop();
        if (!new UISettings().AnimationsEnabled)
        {
            Finish();
            return;
        }

        var transition = new Storyboard();
        _resultTransition = transition;
        transition.Children.Add(CreateAnimation(ResultBar, "Opacity", opacity, show ? 1 : 0));
        transition.Children.Add(CreateAnimation(ResultOffset, "Y", offset, show ? 0 : -8));
        transition.Completed += (_, _) => Finish();
        transition.Begin();

        DoubleAnimation CreateAnimation(DependencyObject target, string property, double from, double to)
        {
            var animation = new DoubleAnimation
            {
                From = from,
                To = to,
                Duration = new Duration(TimeSpan.FromMilliseconds(show ? 180 : 130)),
                EasingFunction = new CubicEase { EasingMode = show ? EasingMode.EaseOut : EasingMode.EaseIn },
                EnableDependentAnimation = true,
            };
            Storyboard.SetTarget(animation, target);
            Storyboard.SetTargetProperty(animation, property);
            return animation;
        }

        void Finish()
        {
            _resultTransition?.Stop();
            _resultTransition = null;
            ResultBar.Opacity = 1;
            ResultOffset.Y = 0;
            if (!show)
            {
                ResultBar.IsOpen = false;
                ResultHost.Visibility = Visibility.Collapsed;
                _closingResult = false;
            }
        }
    }

    private void ResultHost_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        ResultClip.Rect = new Windows.Foundation.Rect(0, 0, e.NewSize.Width, e.NewSize.Height);
    }
}
