using System;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Interop;

// Only inspect synthetic controls belonging to this invisible, nonactivating window.
internal static class SelectionFixture
{
    [DllImport("user32.dll")] private static extern IntPtr GetForegroundWindow();

    [STAThread]
    private static int Main()
    {
        int result = 1;
        var panel = new StackPanel();
        const string selected = "Läs bara detta. Read only this. 🦊";
        var field = new TextBox { Text = "Before " + selected + " After" };
        field.Select(7, selected.Length);
        var caret = new TextBox { Text = "Not selected" };
        caret.Select(2, 0);
        var password = new PasswordBox { Password = "Synthetic secret" };
        password.SelectAll();
        var large = new TextBox { Text = new string('x', 200001) };
        large.SelectAll();
        int i = 0;
        foreach (var control in new Control[] { field, caret, password, large }) {
            AutomationProperties.SetAutomationId(control, "test" + i++);
            panel.Children.Add(control);
        }
        var window = new Window {
            Content = panel, ShowActivated = false, ShowInTaskbar = false, Opacity = 0,
            Width = 260, Height = 140, WindowStyle = WindowStyle.None
        };
        window.Loaded += delegate {
            var handle = new WindowInteropHelper(window).Handle;
            var worker = new Thread(delegate() {
                try {
                    if (GetForegroundWindow() == handle) throw new Exception("Test took focus");
                    var root = AutomationElement.FromHandle(handle);
                    var expected = new[] { 0, 1, 2, 3 };
                    for (int j = 0; j < expected.Length; ++j) {
                        var element = root.FindFirst(TreeScope.Descendants,
                            new PropertyCondition(AutomationElement.AutomationIdProperty, "test" + j));
                        if (element == null) throw new Exception("Missing fixture " + j);
                        string text;
                        int status = SelectionBridge.ReadSelection(element, root, out text);
                        if (status != expected[j] || text != (j == 0 ? selected : ""))
                            throw new Exception("Unexpected result for " + j + ": " + status + ", length " + text.Length);
                        if (j == 0) SelectionBridge.WriteSelection(text);
                    }
                    if (GetForegroundWindow() == handle) throw new Exception("Reader took focus");
                    result = 0;
                } catch (Exception e) {
                    Console.Error.WriteLine(e);
                } finally {
                    window.Dispatcher.BeginInvoke(new Action(window.Close));
                }
            });
            worker.SetApartmentState(ApartmentState.MTA);
            worker.Start();
        };
        new Application().Run(window);
        return result;
    }
}
