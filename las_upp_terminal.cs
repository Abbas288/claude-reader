using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Management;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Automation;
using Microsoft.Win32.SafeHandles;

internal static class Terminalbrygga
{
    private static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
    private static readonly int[] Farger = { 24, 29, 54, 94, 88, 30 };
    private static readonly Regex Markorer = new Regex("\u2063[\u200b\u200c]{48}\u2063", RegexOptions.Compiled);

    internal sealed class Bindning
    {
        public string Element { get; set; }
        public int Farg { get; set; }
        public uint Klient { get; set; }
        public long Skapad { get; set; }
    }

    private sealed class Processrad
    {
        public uint Pid, Foralder;
        public string Exe;
    }

    private sealed class Klaud
    {
        public bool ArClaude, Interaktiv;
        public uint Pid;
        public string Slot, Terminal, Program;
        public long Skapad;
    }

    private sealed class Flik
    {
        public string Terminal, Element, Namn;
        public string[] Paneltitlar;
    }

    private sealed class LevandeFlik
    {
        public int Farg;
        public bool FargSatt;
        public DateTime SenasteMarkering;
        public string Fallback;
    }

    [MTAThread]
    private static int Main(string[] args)
    {
        Console.OutputEncoding = new UTF8Encoding(false);
        uint pid;
        if (args.Length < 2 || !uint.TryParse(args[1], out pid) || pid == 0) return 2;
        try
        {
            if ((args.Length == 2 || args.Length == 3) && args[0] == "--identifiera")
            {
                var prover = new Dictionary<uint, Klaud>();
                var tabell = Processlista();
                var minne = args.Length == 3 ? LasBindningar(args[2]) : new Dictionary<string, Bindning>();
                foreach (var rad in Anor(pid, tabell))
                {
                    if (!ClaudeEllerNode(rad)) continue;
                    var slot = Terminalplats(rad.Pid, tabell);
                    Bindning k;
                    if (slot != null && minne.TryGetValue(slot, out k) && k.Klient == rad.Pid && k.Skapad == Skapad(rad.Pid))
                    {
                        Console.WriteLine(slot);
                        return 0;
                    }
                    var app = Undersok(rad, tabell, prover);
                    if (!app.ArClaude) continue;
                    if (app.Interaktiv) Console.WriteLine(app.Slot);
                    break;
                }
                return 0;
            }
            string provprogram = null;
#if PROV
            if (args.Length == 4) provprogram = args[3];
#endif
            if ((args.Length != 3 && provprogram == null) || args[0] != "--bevaka") return 2;
            var ut = Console.Out;
            FreeConsole();
            Console.SetOut(ut);
            using (var agare = Process.GetProcessById((int)pid))
                Bevaka(agare, args[2], provprogram);
            return 0;
        }
        catch (Exception ex)
        {
            if (!(ex is IOException || ex is ArgumentException || ex is InvalidOperationException)) throw;
            return 1;
        }
    }

    private static void Bevaka(Process agare, string minnesfil, string provprogram)
    {
        var bindningar = LasBindningar(minnesfil);
        var prover = new Dictionary<uint, Klaud>();
        var levande = new Dictionary<string, LevandeFlik>();
        string foregaende = null;
        bool oskrivet = false;
        while (!agare.HasExited)
        {
            var tabell = Processlista();
            var kandidater = new Dictionary<string, Klaud>();
            foreach (var rad in tabell.Values.Where(ClaudeEllerNode))
            {
                if (!Anor(rad.Pid, tabell).Any(ArTerminal)) continue;
                var app = Undersok(rad, tabell, prover);
                if (app.Interaktiv && (provprogram == null || string.Equals(app.Program, provprogram, StringComparison.OrdinalIgnoreCase))
                    && !kandidater.ContainsKey(app.Slot)) kandidater.Add(app.Slot, app);
            }
            foreach (var gammal in prover.Keys.Where(pid => !tabell.ContainsKey(pid)).ToArray()) prover.Remove(gammal);
            foreach (var gammal in levande.Keys.Where(k => !kandidater.ContainsKey(k)).ToArray()) levande.Remove(gammal);
            foreach (var gammal in bindningar.Keys.Where(k => !kandidater.ContainsKey(k) && !PlatsFinns(k, tabell)).ToArray())
            {
                bindningar.Remove(gammal);
                oskrivet = true;
            }

            var terminaler = new HashSet<string>(kandidater.Values.Select(k => k.Terminal));
            var flikar = LasFlikar(tabell, terminaler);
            var visning = new Dictionary<string, string>();
            var anslutna = new HashSet<string>();
            foreach (var par in kandidater.OrderBy(pair => pair.Value.Skapad).ThenBy(pair => pair.Key))
            {
                var slot = par.Key;
                var app = par.Value;
                Bindning bindning;
                bindningar.TryGetValue(slot, out bindning);
                LevandeFlik tillstand;
                if (!levande.TryGetValue(slot, out tillstand))
                {
                    var upptagna = new HashSet<int>(levande.Values.Select(l => l.Farg));
                    upptagna.UnionWith(bindningar.Where(b => b.Key != slot).Select(b => b.Value.Farg));
                    int farg = bindning != null && Farger.Contains(bindning.Farg)
                        ? bindning.Farg : Farger.FirstOrDefault(f => !upptagna.Contains(f));
                    if (farg == 0) farg = Farger[levande.Count % Farger.Length];
                    tillstand = new LevandeFlik { Farg = farg };
                    levande[slot] = tillstand;
                }
                var markor = Markor(slot);
                var flik = Matcha(flikar, app.Terminal, bindning, markor, anslutna);
                var element = flik != null ? flik.Element : bindning != null ? bindning.Element : null;
                if (bindning == null || bindning.Element != element || bindning.Klient != app.Pid ||
                    bindning.Skapad != app.Skapad)
                {
                    bindningar[slot] = new Bindning {
                        Element = element, Farg = tillstand.Farg, Klient = app.Pid, Skapad = app.Skapad
                    };
                    oskrivet = true;
                }
                if (flik != null)
                {
                    anslutna.Add(flik.Element);
                    var namn = UtanMarkor(flik.Namn);
                    if (namn.Length > 0) tillstand.Fallback = namn;
                }
                var nu = DateTime.UtcNow;
                var nyMarkering = flik == null && flikar.Any(f => f.Terminal == app.Terminal) &&
                                  nu - tillstand.SenasteMarkering >= TimeSpan.FromSeconds(4);
                if (!tillstand.FargSatt || nyMarkering || (flik != null && tillstand.SenasteMarkering != DateTime.MinValue))
                {
                    var styra = nyMarkering ? markor : null;
                    var titel = UppdateraKonsol(app, tillstand, styra, flik != null);
                    if (flik == null && !string.IsNullOrWhiteSpace(titel)) tillstand.Fallback = UtanMarkor(titel);
                    if (nyMarkering) tillstand.SenasteMarkering = nu;
                    if (flik != null && titel != null) tillstand.SenasteMarkering = DateTime.MinValue;
                }
                visning[slot] = tillstand.Fallback ?? "";
            }
            if (oskrivet) oskrivet = !SparaBindningar(minnesfil, bindningar);
            var data = Json.Serialize(visning);
            if (data != foregaende)
            {
                Console.WriteLine(data);
                Console.Out.Flush();
                foregaende = data;
            }
            Thread.Sleep(500);
        }
    }

    private static Flik Matcha(List<Flik> flikar, string terminal, Bindning bindning,
                               string markor, HashSet<string> anslutna)
    {
        var mojliga = flikar.Where(f => f.Terminal == terminal && !anslutna.Contains(f.Element));
        if (bindning != null)
        {
            var fore = mojliga.FirstOrDefault(f => f.Element == bindning.Element);
            if (fore != null) return fore;
        }
        var titlar = mojliga.Where(f => f.Namn.Contains(markor)).Take(2).ToArray();
        if (titlar.Length == 1) return titlar[0];
        var aktiva = mojliga.Where(f => f.Paneltitlar.Count(t => t.Contains(markor)) == 1 &&
                                        f.Paneltitlar.Count(t => Markorer.IsMatch(t)) == 1).Take(2).ToArray();
        return aktiva.Length == 1 ? aktiva[0] : null;
    }

    private static string Markor(string slot)
    {
        using (var sha = SHA256.Create())
        {
            var data = sha.ComputeHash(Encoding.ASCII.GetBytes(slot));
            var kod = new StringBuilder("\u2063");
            foreach (byte b in data.Take(6))
                for (int bit = 0; bit < 8; bit++)
                    kod.Append((b & (1 << bit)) == 0 ? '\u200b' : '\u200c');
            return kod.Append('\u2063').ToString();
        }
    }

    private static string UtanMarkor(string namn)
    {
        return Markorer.Replace(namn ?? "", "").Trim();
    }

    private static Dictionary<string, Bindning> LasBindningar(string fil)
    {
        try
        {
            var data = Json.Deserialize<Dictionary<string, Bindning>>(File.ReadAllText(fil));
            return data == null ? new Dictionary<string, Bindning>() :
                data.Where(b => b.Value != null)
                    .ToDictionary(b => b.Key, b => b.Value);
        }
        catch (Exception ex)
        {
            if (!(ex is IOException || ex is UnauthorizedAccessException ||
                  ex is ArgumentException || ex is InvalidOperationException)) throw;
            return new Dictionary<string, Bindning>();
        }
    }

    private static bool SparaBindningar(string fil, Dictionary<string, Bindning> bindningar)
    {
        string temporar = fil + ".tmp";
        try
        {
            File.WriteAllText(temporar, Json.Serialize(bindningar), new UTF8Encoding(false));
            if (File.Exists(fil)) File.Replace(temporar, fil, null);
            else File.Move(temporar, fil);
            return true;
        }
        catch (Exception ex)
        {
            if (!(ex is IOException || ex is UnauthorizedAccessException)) throw;
            return false;
        }
    }

    private static List<Flik> LasFlikar(Dictionary<uint, Processrad> tabell, HashSet<string> terminaler)
    {
        var ut = new List<Flik>();
        if (terminaler.Count == 0) return ut;
        var agare = new Dictionary<uint, string>();
        foreach (var rad in tabell.Values.Where(ArTerminal))
        {
            string terminal = Identitet(rad.Pid);
            if (terminal != null && terminaler.Contains(terminal)) agare[rad.Pid] = terminal;
        }
        var fonstren = new List<KeyValuePair<IntPtr, string>>();
        EnumWindows((handtag, _) =>
        {
            uint pid;
            GetWindowThreadProcessId(handtag, out pid);
            string terminal;
            if (!agare.TryGetValue(pid, out terminal)) return true;
            var klass = new StringBuilder(96);
            GetClassNameW(handtag, klass, klass.Capacity);
            if (klass.ToString() == "CASCADIA_HOSTING_WINDOW_CLASS")
                fonstren.Add(new KeyValuePair<IntPtr, string>(handtag, terminal));
            return true;
        }, IntPtr.Zero);
        foreach (var par in fonstren)
        {
            try
            {
                var fonster = AutomationElement.FromHandle(par.Key);
                var paneler = fonster.FindAll(TreeScope.Descendants,
                    new PropertyCondition(AutomationElement.ClassNameProperty, "TermControl"));
                string[] paneltitlar = paneler.Cast<AutomationElement>()
                    .Select(p => p.Current.HelpText ?? "").ToArray();
                var objekt = fonster.FindAll(TreeScope.Descendants,
                    new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.TabItem));
                foreach (AutomationElement f in objekt)
                {
                    object monster;
                    if (!f.TryGetCurrentPattern(SelectionItemPattern.Pattern, out monster)) continue;
                    ut.Add(new Flik {
                        Terminal = par.Value, Element = par.Value + "/" + String.Join(",", f.GetRuntimeId()),
                        Namn = f.Current.Name ?? "",
                        Paneltitlar = ((SelectionItemPattern)monster).Current.IsSelected ? paneltitlar : new string[0]
                    });
                }
            }
            catch (Exception ex)
            {
                if (!(ex is ElementNotAvailableException || ex is COMException || ex is InvalidOperationException)) throw;
            }
        }
        return ut;
    }

    private static string UppdateraKonsol(Klaud app, LevandeFlik flik, string markor, bool ansluten)
    {
        if (Skapad(app.Pid) != app.Skapad || !AttachConsole(app.Pid)) return null;
        try
        {
            SetConsoleCtrlHandler(IntPtr.Zero, true);
            var buf = new StringBuilder(1024);
            GetConsoleTitleW(buf, (uint)buf.Capacity);
            string titel = buf.ToString();
            string ren = Markorer.Replace(titel, "");
            if (markor != null && !titel.Contains(markor))
                SetConsoleTitleW(ren + markor);
            else if (ansluten && Markorer.IsMatch(titel))
                SetConsoleTitleW(ren);
            if (!flik.FargSatt) flik.FargSatt = SattFargen(flik.Farg);
            return titel;
        }
        finally { FreeConsole(); }
    }

    private static bool SattFargen(int index)
    {
        using (var fil = CreateFileW("CONOUT$", 0xc0000000, 3, IntPtr.Zero, 3, 0, IntPtr.Zero))
        {
            uint lage, aktuellt;
            if (fil.IsInvalid || !GetConsoleMode(fil, out lage)) return false;
            uint vt = lage | 5;
            if (vt != lage && !SetConsoleMode(fil, vt)) return false;
            try
            {
                uint antal;
                string sekvens = "\u001b[2;15;" + index.ToString(CultureInfo.InvariantCulture) + ",|";
                return WriteConsoleW(fil, sekvens, (uint)sekvens.Length, out antal, IntPtr.Zero) && antal == sekvens.Length;
            }
            finally
            {
                if (vt != lage && GetConsoleMode(fil, out aktuellt) && aktuellt == vt) SetConsoleMode(fil, lage);
            }
        }
    }

    private static Klaud Undersok(Processrad rad, Dictionary<uint, Processrad> tabell,
                                  Dictionary<uint, Klaud> prover)
    {
        var skapad = Skapad(rad.Pid);
        Klaud tidigare;
        if (prover.TryGetValue(rad.Pid, out tidigare) && tidigare.Skapad == skapad) return tidigare;
        var ut = new Klaud { Pid = rad.Pid, Skapad = skapad };
        if (skapad <= 0) return ut;
        var anor = Anor(rad.Pid, tabell).ToArray();
        var terminal = Array.FindIndex(anor, ArTerminal);
        if (terminal <= 0) return ut;
        try
        {
            var kommandorad = Kommandorad(rad.Pid);
            string[] args = DelaKommandorad(kommandorad);
            if (args.Length == 0) return ut;
            ut.Program = args.FirstOrDefault();
            ut.ArClaude = rad.Exe.Equals("claude.exe", StringComparison.OrdinalIgnoreCase) ||
                args.Skip(1).Any(a => a.Replace('/', '\\').EndsWith(@"\@anthropic-ai\claude-code\cli.js", StringComparison.OrdinalIgnoreCase));
            ut.Interaktiv = ut.ArClaude && args.Length > 0 &&
                !args.Skip(1).Any(a => a == "-p" || a == "--print" || a == "--headless" ||
                                      a == "--mcp-server" || a.StartsWith("--output-format", StringComparison.Ordinal));
            if (ut.Interaktiv)
            {
                ut.Slot = Identitet(anor[terminal-1].Pid);
                ut.Terminal = Identitet(anor[terminal].Pid);
                ut.Interaktiv = ut.Slot != null && ut.Terminal != null;
            }
            prover[rad.Pid] = ut;
        }
        catch (Exception ex)
        {
            if (!(ex is ManagementException || ex is UnauthorizedAccessException || ex is COMException)) throw;
        }
        return ut;
    }

    private static string Kommandorad(uint pid)
    {
        using (var sokare = new ManagementObjectSearcher(
            "SELECT CommandLine FROM Win32_Process WHERE ProcessId=" + pid.ToString(CultureInfo.InvariantCulture)))
        using (var resultat = sokare.Get())
            foreach (ManagementObject rad in resultat)
                using (rad) { return rad["CommandLine"] as string; }
        return null;
    }

    private static string[] DelaKommandorad(string rad)
    {
        if (string.IsNullOrEmpty(rad)) return new string[0];
        int antal;
        var data = CommandLineToArgvW(rad, out antal);
        if (data == IntPtr.Zero) return new string[0];
        try
        {
            var args = new string[antal];
            for (int i = 0; i < antal; i++) args[i] = Marshal.PtrToStringUni(Marshal.ReadIntPtr(data, i * IntPtr.Size));
            return args;
        }
        finally { LocalFree(data); }
    }

    private static bool ClaudeEllerNode(Processrad rad)
    {
        return rad.Exe.Equals("claude.exe", StringComparison.OrdinalIgnoreCase) ||
               rad.Exe.Equals("node.exe", StringComparison.OrdinalIgnoreCase);
    }

    private static bool ArTerminal(Processrad rad)
    {
        return rad.Exe.Equals("WindowsTerminal.exe", StringComparison.OrdinalIgnoreCase);
    }

    private static string Terminalplats(uint pid, Dictionary<uint, Processrad> tabell)
    {
        var anor = Anor(pid, tabell).ToArray();
        int terminal = Array.FindIndex(anor, ArTerminal);
        return terminal > 0 ? Identitet(anor[terminal-1].Pid) : null;
    }

    private static bool PlatsFinns(string slot, Dictionary<uint, Processrad> tabell)
    {
        uint pid;
        var delar = slot.Split(':');
        return delar.Length == 2 && uint.TryParse(delar[0], out pid) && Terminalplats(pid, tabell) == slot;
    }

    private static IEnumerable<Processrad> Anor(uint pid, Dictionary<uint, Processrad> tabell)
    {
        Processrad rad;
        for (int i = 0; i < 32 && tabell.TryGetValue(pid, out rad); i++)
        {
            yield return rad;
            if (rad.Foralder == pid) yield break;
            pid = rad.Foralder;
        }
    }

    private static string Identitet(uint pid)
    {
        long start = Skapad(pid);
        return start > 0 ? pid.ToString(CultureInfo.InvariantCulture) + ":" + start.ToString(CultureInfo.InvariantCulture) : null;
    }

    private static long Skapad(uint pid)
    {
        using (var process = OpenProcess(0x1000, false, pid))
        {
            long start, slut, kernel, anvandare;
            return !process.IsInvalid && GetProcessTimes(process, out start, out slut, out kernel, out anvandare) ? start : 0;
        }
    }

    private static Dictionary<uint, Processrad> Processlista()
    {
        var lista = new Dictionary<uint, Processrad>();
        using (var handtag = CreateToolhelp32Snapshot(2, 0))
        {
            var post = new Processpost { Storlek = (uint)Marshal.SizeOf(typeof(Processpost)) };
            if (handtag.IsInvalid || !Process32FirstW(handtag, ref post)) return lista;
            do
            {
                lista[post.Pid] = new Processrad { Pid = post.Pid, Foralder = post.Foralder, Exe = post.Exe };
            } while (Process32NextW(handtag, ref post));
        }
        return lista;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct Processpost
    {
        public uint Storlek, Anvandning, Pid;
        public UIntPtr Heap;
        public uint Modul, Tradar, Foralder;
        public int Prioritet;
        public uint Flaggor;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)] public string Exe;
    }

    [DllImport("kernel32.dll")] private static extern SafeFileHandle CreateToolhelp32Snapshot(uint flaggor, uint pid);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] private static extern bool Process32FirstW(SafeFileHandle h, ref Processpost post);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] private static extern bool Process32NextW(SafeFileHandle h, ref Processpost post);
    [DllImport("kernel32.dll")] private static extern SafeFileHandle OpenProcess(uint behover, bool arv, uint pid);
    [DllImport("kernel32.dll")] private static extern bool GetProcessTimes(SafeFileHandle h, out long start, out long slut, out long kernel, out long anvandare);
    [DllImport("kernel32.dll")] private static extern bool AttachConsole(uint pid);
    [DllImport("kernel32.dll")] private static extern bool FreeConsole();
    [DllImport("kernel32.dll")] private static extern bool SetConsoleCtrlHandler(IntPtr handler, bool add);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] private static extern uint GetConsoleTitleW(StringBuilder s, uint antal);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] private static extern bool SetConsoleTitleW(string titel);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] private static extern SafeFileHandle CreateFileW(string namn, uint behov, uint delning, IntPtr sak, uint oppna, uint flaggor, IntPtr mall);
    [DllImport("kernel32.dll")] private static extern bool GetConsoleMode(SafeFileHandle h, out uint lage);
    [DllImport("kernel32.dll")] private static extern bool SetConsoleMode(SafeFileHandle h, uint lage);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] private static extern bool WriteConsoleW(SafeFileHandle h, string text, uint antal, out uint skrivna, IntPtr reserverat);
    [DllImport("shell32.dll", CharSet = CharSet.Unicode)] private static extern IntPtr CommandLineToArgvW(string rad, out int antal);
    [DllImport("kernel32.dll")] private static extern IntPtr LocalFree(IntPtr adress);
    [DllImport("user32.dll")] private static extern bool EnumWindows(Fonsterbesok besok, IntPtr extra);
    private delegate bool Fonsterbesok(IntPtr handtag, IntPtr extra);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr handtag, out uint pid);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetClassNameW(IntPtr handtag, StringBuilder klass, int antal);
}
