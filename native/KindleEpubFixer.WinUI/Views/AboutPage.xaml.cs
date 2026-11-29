using Microsoft.UI.Xaml.Controls;
using System.Reflection;

namespace KindleEpubFixer.WinUI.Views;

public sealed partial class AboutPage : UserControl
{
    public AboutPage() => InitializeComponent();

    public string VersionText => $"版本 {typeof(AboutPage).Assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion.Split('+')[0]}";
}
