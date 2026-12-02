// Underlords Eras: a launcher that downloads old Dota Underlords builds from Steam
// (with the player's own account) and starts them offline.
// C# 5 / .NET Framework 4.8 / WPF, built with Windows' own csc.exe (see ..\build.ps1).
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Media.Effects;
using System.Windows.Media.Imaging;
using System.IO.Compression;
using System.Net;
using System.Web.Script.Serialization;
using Microsoft.Win32;

namespace UnderlordsEras
{
    public class Era
    {
        public string Id, Letter, Title, Dates, Description, Folder;
        public string ContentManifest, BinaryManifest;   // depots 1046931 and 1046932
        public double SizeGB;
        public Color Color;
        public bool NeedsNetFix, IsFinal, IsBonus;
    }

    public static class Eras
    {
        public const int App = 1046930, ContentDepot = 1046931, BinaryDepot = 1046932;
        // Era B's program files hold a networking library new enough for today's Steam certificates.
        public const string NetFixManifest = "6984120033699658419";

        public static readonly List<Era> All = new List<Era>
        {
            new Era { Id = "A", Letter = "A", Title = "Launch", Dates = "June - July 2019", Folder = "A-2019-07-24",
                Description = "The game as it launched. 60 heroes, the original alliances (Beast, Elemental, Mech, Orc...) and items. No Underlords.",
                ContentManifest = "6559561588163025132", BinaryManifest = "6751642830667845540", SizeGB = 1.4,
                Color = Color.FromRgb(0x2E, 0x7D, 0x32), NeedsNetFix = true },
            new Era { Id = "B", Letter = "B", Title = "Alliance Rework", Dates = "Aug - Oct 2019", Folder = "B-2019-10-11",
                Description = "60 heroes. Savage, Primordial, Inventor and Brawny replace the launch alliances. Placeable items arrive. No Underlords.",
                ContentManifest = "1236207942644507567", BinaryManifest = "6984120033699658419", SizeGB = 1.5,
                Color = Color.FromRgb(0x15, 0x65, 0xC0) },
            new Era { Id = "C", Letter = "C", Title = "Big Update", Dates = "Oct - Nov 2019", Folder = "C-2019-11-23",
                Description = "72 heroes. Brutal, Champion, Healer and Insect join. The first Underlords, Anessix and Hobgen, picked before the match.",
                ContentManifest = "5263265719703103772", BinaryManifest = "357220349588640394", SizeGB = 2.1,
                Color = Color.FromRgb(0x6A, 0x1B, 0x9A) },
            new Era { Id = "D", Letter = "D", Title = "Spirit Brothers", Dates = "Nov 2019 - Feb 2020", Folder = "D-2019-12-06",
                Description = "77 heroes, the biggest pool ever. Spirit Brothers alliance. The last version of the 2019 game.",
                ContentManifest = "7254468734665276844", BinaryManifest = "9091311481901982252", SizeGB = 2.2,
                Color = Color.FromRgb(0xC6, 0x28, 0x28) },
            new Era { Id = "BETA", Letter = "S1", Title = "Season 1 Beta", Dates = "December 2019", Folder = "S1BETA-2019-12-30",
                Description = "Bonus: Valve's Season 1 beta. A unique 63-hero pool, new items, Jull, and the Underlord picked at round 10.",
                ContentManifest = "3977300640610964397", BinaryManifest = "7810521746406809525", SizeGB = 2.3,
                Color = Color.FromRgb(0x45, 0x5A, 0x64), IsBonus = true },
            new Era { Id = "E", Letter = "E", Title = "Season 1", Dates = "Feb - Aug 2020", Folder = "E-2020-08-22",
                Description = "63 heroes. White Spire, City Crawl, all four Underlords (Anessix, Hobgen, Jull, Enno) and the Season 1 items.",
                ContentManifest = "8466122932224181991", BinaryManifest = "8850055381257164957", SizeGB = 2.9,
                Color = Color.FromRgb(0xEF, 0x6C, 0x00) },
            new Era { Id = "F", Letter = "F", Title = "Final", Dates = "Aug 2020 onwards", Folder = null,
                Description = "62 heroes. The game as Valve left it. This is your normal Steam game, so it plays online too.",
                SizeGB = 0, Color = Color.FromRgb(0xB0, 0x8D, 0x2A), IsFinal = true },
        };
    }

    // ------------------------------------------------------------------ Steam helpers
    public static class Steam
    {
        public static string SteamPath()
        {
            try
            {
                using (var k = Registry.CurrentUser.OpenSubKey(@"Software\Valve\Steam"))
                {
                    var p = k == null ? null : k.GetValue("SteamPath") as string;
                    if (!string.IsNullOrEmpty(p) && Directory.Exists(p)) return p.Replace('/', '\\');
                }
            }
            catch { }
            foreach (var p in new[] { @"C:\Program Files (x86)\Steam", @"C:\Program Files\Steam" })
                if (Directory.Exists(p)) return p;
            return null;
        }

        public static List<string> Libraries()
        {
            var list = new List<string>();
            var sp = SteamPath();
            if (sp == null) return list;
            list.Add(sp);
            var vdf = Path.Combine(sp, @"steamapps\libraryfolders.vdf");
            try
            {
                foreach (Match m in Regex.Matches(File.ReadAllText(vdf), "\"path\"\\s+\"([^\"]+)\""))
                {
                    var p = m.Groups[1].Value.Replace(@"\\", @"\");
                    if (!list.Any(x => string.Equals(x.TrimEnd('\\'), p.TrimEnd('\\'), StringComparison.OrdinalIgnoreCase)))
                        list.Add(p);
                }
            }
            catch { }
            return list;
        }

        public static string UnderlordsInstall()
        {
            foreach (var lib in Libraries())
            {
                var acf = Path.Combine(lib, @"steamapps\appmanifest_1046930.acf");
                var dir = Path.Combine(lib, @"steamapps\common\Underlords");
                if (File.Exists(acf) && Directory.Exists(dir)) return dir;
            }
            return null;
        }

        public static bool IsRunning() { return Process.GetProcessesByName("steam").Length > 0; }
        public static bool GameRunning() { return Process.GetProcessesByName("underlords").Length > 0; }

        // Account names Steam knows on this PC, most recent first.
        public static List<string> KnownAccounts()
        {
            var res = new List<string>();
            var sp = SteamPath();
            if (sp == null) return res;
            try
            {
                var t = File.ReadAllText(Path.Combine(sp, @"config\loginusers.vdf"));
                string recent = null;
                foreach (Match m in Regex.Matches(t, "\"\\d+\"\\s*\\{([^}]*)\\}"))
                {
                    var body = m.Groups[1].Value;
                    var an = Regex.Match(body, "\"AccountName\"\\s+\"([^\"]+)\"");
                    if (!an.Success) continue;
                    if (Regex.IsMatch(body, "\"MostRecent\"\\s+\"1\"")) recent = an.Groups[1].Value;
                    else res.Add(an.Groups[1].Value);
                }
                if (recent != null) res.Insert(0, recent);
            }
            catch { }
            return res;
        }

        public static void Open(string url)
        {
            try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); } catch { }
        }

        public static bool Start()
        {
            var sp = SteamPath();
            if (sp == null) return false;
            var exe = Path.Combine(sp, "steam.exe");
            if (!File.Exists(exe)) return false;
            Process.Start(exe);
            return true;
        }
    }

    // ------------------------------------------------------------------ settings
    public static class Settings
    {
        public static readonly string Dir = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Underlords Eras");
        static string FilePath { get { return Path.Combine(Dir, "settings.txt"); } }
        static Dictionary<string, string> values;

        static Dictionary<string, string> Load()
        {
            if (values != null) return values;
            values = new Dictionary<string, string>();
            try
            {
                foreach (var line in File.ReadAllLines(FilePath))
                {
                    var i = line.IndexOf('=');
                    if (i > 0) values[line.Substring(0, i)] = line.Substring(i + 1);
                }
            }
            catch { }
            return values;
        }

        public static string Get(string key, string def)
        {
            string v;
            return Load().TryGetValue(key, out v) && v.Length > 0 ? v : def;
        }

        public static void Set(string key, string value)
        {
            Load()[key] = value ?? "";
            Directory.CreateDirectory(Dir);
            File.WriteAllLines(FilePath, values.Select(kv => kv.Key + "=" + kv.Value).ToArray());
        }

        public static string InstallRoot
        {
            get { return Get("InstallRoot", Path.Combine(Dir, "Eras")); }
            set { Set("InstallRoot", value); }
        }

        public static string Account
        {
            get { return Get("Account", null); }
            set { Set("Account", value); }
        }
    }

    // ------------------------------------------------------------------ DepotDownloader
    public class DDResult
    {
        public int ExitCode;
        public bool NeedsSignIn, Finished;
        public string Output = "";
        public string Error;
    }

    public static class DD
    {
        public static string Exe
        {
            get
            {
                var here = AppDomain.CurrentDomain.BaseDirectory;
                foreach (var p in new[] { Path.Combine(here, @"tools\DepotDownloader.exe"), Path.Combine(here, "DepotDownloader.exe") })
                    if (File.Exists(p)) return p;
                return Path.Combine(here, @"tools\DepotDownloader.exe");
            }
        }

        static readonly Regex Percent = new Regex(@"^\s*(\d{1,3}\.\d\d)%");
        static readonly string[] SignInSigns = { "password", "InvalidPassword", "AccessDenied", "Expired", "TwoFactor", "2FA", "Steam Guard", "auth code" };

        static string Quote(string a) { return a.IndexOf(' ') >= 0 ? "\"" + a + "\"" : a; }

        // Runs DepotDownloader; onLine gets each output line, onPercent the depot's progress (0-100).
        public static DDResult Run(IEnumerable<string> args, Action<string> onLine, Action<double> onPercent,
                                   CancellationToken cancel, Action<Process> started = null)
        {
            var res = new DDResult();
            var psi = new ProcessStartInfo(Exe, string.Join(" ", args.Select(Quote)))
            {
                UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardOutput = true, RedirectStandardError = true, RedirectStandardInput = true,
                StandardOutputEncoding = Encoding.GetEncoding(28591), StandardErrorEncoding = Encoding.GetEncoding(28591),
            };
            var log = new StringBuilder();
            using (var p = Process.Start(psi))
            {
                if (started != null) started(p);
                p.StandardInput.Close();   // any prompt gets end-of-input instead of waiting forever
                var errTask = Task.Run(() => p.StandardError.ReadToEnd());
                var line = new StringBuilder();
                var r = p.StandardOutput;
                int c;
                while ((c = r.Read()) >= 0)
                {
                    if (cancel.IsCancellationRequested) { try { p.Kill(); } catch { } break; }
                    if (c == '\r') continue;
                    if (c == '\n')
                    {
                        var s = line.ToString(); line.Clear();
                        log.AppendLine(s);
                        var m = Percent.Match(s);
                        if (m.Success && onPercent != null) onPercent(double.Parse(m.Groups[1].Value, System.Globalization.CultureInfo.InvariantCulture));
                        if (onLine != null) onLine(s);
                        continue;
                    }
                    line.Append((char)c);
                    // a password prompt has no newline: stop as soon as one appears
                    if (line.Length > 8 && line.ToString().IndexOf("password", StringComparison.OrdinalIgnoreCase) >= 0
                        && line.ToString().TrimEnd().EndsWith(":"))
                    {
                        res.NeedsSignIn = true;
                        try { p.Kill(); } catch { }
                        break;
                    }
                }
                p.WaitForExit();
                log.Append(line);
                string err = "";
                try { err = errTask.Wait(5000) ? errTask.Result : ""; } catch { }
                log.Append(err);
                res.ExitCode = p.ExitCode;
            }
            res.Output = log.ToString();
            res.Finished = res.Output.Contains("Total downloaded");
            if (!res.Finished && SignInSigns.Any(s => res.Output.IndexOf(s, StringComparison.OrdinalIgnoreCase) >= 0))
                res.NeedsSignIn = true;
            if (!res.Finished && !res.NeedsSignIn)
            {
                var lines = res.Output.Split('\n').Select(x => x.Trim()).Where(x => x.Length > 0).ToList();
                var bad = lines.LastOrDefault(x => x.IndexOf("error", StringComparison.OrdinalIgnoreCase) >= 0
                                                 || x.IndexOf("fail", StringComparison.OrdinalIgnoreCase) >= 0
                                                 || x.IndexOf("exception", StringComparison.OrdinalIgnoreCase) >= 0);
                res.Error = bad ?? (lines.Count > 0 ? lines.Last() : "DepotDownloader stopped without a message.");
            }
            return res;
        }

        public static List<string> BaseArgs(string account, int depot, string manifest, string dir)
        {
            return new List<string> { "-app", Eras.App.ToString(), "-depot", depot.ToString(), "-manifest", manifest,
                                      "-username", account, "-remember-password", "-dir", dir, "-max-downloads", "16" };
        }

        // Quick check that a remembered sign-in works for this account name.
        public static bool CanUse(string account, CancellationToken cancel)
        {
            var tmp = Path.Combine(Path.GetTempPath(), "UnderlordsEras-check");
            var a = BaseArgs(account, Eras.BinaryDepot, Eras.NetFixManifest, tmp);
            a.Add("-manifest-only");
            var r = Run(a, null, null, cancel);
            try { Directory.Delete(tmp, true); } catch { }
            return r.Finished;
        }
    }


    // ------------------------------------------------------------------ self-update from GitHub Releases
    public class ReleaseInfo { public Version Version; public string Tag, ZipUrl, Notes; }

    public static class Updater
    {
        public const string CurrentVersion = "1.0.0";
        public const string Repo = "D1LLeX/Underlords-Eras";     // public repo that holds the launcher releases
        public const string ZipName = "Underlords-Eras.zip";       // release asset name

        static string Feed
        {
            // settings key UpdateFeed overrides the GitHub URL (for testing: a local JSON file in the same format)
            get { return Settings.Get("UpdateFeed", "https://api.github.com/repos/" + Repo + "/releases/latest"); }
        }

        static WebClient Client()
        {
            ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
            var wc = new WebClient();
            wc.Headers[HttpRequestHeader.UserAgent] = "UnderlordsEras/" + CurrentVersion;
            return wc;
        }

        static Version Parse(string tag)
        {
            Version v;
            var t = Regex.Match(tag ?? "", @"\d+(\.\d+){1,3}").Value;
            return Version.TryParse(t, out v) ? v : null;
        }

        // Latest release, or null if there is none / no zip attached. Throws on network errors.
        public static ReleaseInfo Latest()
        {
            string json;
            using (var wc = Client()) json = wc.DownloadString(Feed);
            var d = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(json);
            object tagO, assetsO, bodyO;
            d.TryGetValue("tag_name", out tagO); d.TryGetValue("assets", out assetsO); d.TryGetValue("body", out bodyO);
            var v = Parse(tagO as string);
            if (v == null) return null;
            string url = null;
            var assets = assetsO as System.Collections.IEnumerable;
            if (assets != null)
                foreach (var a in assets)
                {
                    var ad = a as Dictionary<string, object>;
                    if (ad == null) continue;
                    var name = ad.ContainsKey("name") ? ad["name"] as string : null;
                    if (name != null && name.EndsWith(".zip", StringComparison.OrdinalIgnoreCase))
                    { url = ad["browser_download_url"] as string; if (string.Equals(name, ZipName, StringComparison.OrdinalIgnoreCase)) break; }
                }
            if (url == null) return null;
            return new ReleaseInfo { Version = v, Tag = tagO as string, ZipUrl = url, Notes = bodyO as string };
        }

        public static bool IsNewer(ReleaseInfo r) { return r != null && r.Version > new Version(CurrentVersion); }

        static string AppDir { get { return AppDomain.CurrentDomain.BaseDirectory; } }

        // Downloads and installs the release over the running launcher. Returns the new exe path.
        public static string Install(ReleaseInfo r, Action<int> progress)
        {
            var tmp = Path.Combine(Path.GetTempPath(), "UnderlordsEras-update");
            if (Directory.Exists(tmp)) Directory.Delete(tmp, true);
            Directory.CreateDirectory(tmp);
            var zip = Path.Combine(tmp, "update.zip");
            using (var wc = Client())
            {
                var done = new ManualResetEvent(false);
                Exception err = null;
                wc.DownloadProgressChanged += (s, e) => { if (progress != null) progress(e.ProgressPercentage); };
                wc.DownloadFileCompleted += (s, e) => { err = e.Error; done.Set(); };
                wc.DownloadFileAsync(new Uri(r.ZipUrl), zip);
                done.WaitOne();
                if (err != null) throw err;
            }
            var unz = Path.Combine(tmp, "files");
            ZipFile.ExtractToDirectory(zip, unz);
            var exe = Directory.GetFiles(unz, "Underlords Eras.exe", SearchOption.AllDirectories).FirstOrDefault();
            if (exe == null) throw new Exception("the update doesn't contain Underlords Eras.exe.");
            var src = Path.GetDirectoryName(exe);
            foreach (var f in Directory.GetFiles(src, "*", SearchOption.AllDirectories))
            {
                var rel = f.Substring(src.Length).TrimStart('\\');
                var dst = Path.Combine(AppDir, rel);
                Directory.CreateDirectory(Path.GetDirectoryName(dst));
                if (File.Exists(dst))
                {
                    if (new FileInfo(dst).Length == new FileInfo(f).Length && File.ReadAllBytes(dst).SequenceEqual(File.ReadAllBytes(f))) continue;
                    // a running program can't be overwritten, but it can be renamed
                    var old = dst + ".old";
                    if (File.Exists(old)) File.Delete(old);
                    File.Move(dst, old);
                }
                File.Copy(f, dst);
            }
            try { Directory.Delete(tmp, true); } catch { }
            return Path.Combine(AppDir, "Underlords Eras.exe");
        }

        // Deletes the *.old files a previous update left behind.
        public static void CleanUp()
        {
            try
            {
                foreach (var f in Directory.GetFiles(AppDir, "*.old", SearchOption.AllDirectories))
                    try { File.Delete(f); } catch { }
            }
            catch { }
        }
    }

    // ------------------------------------------------------------------ install / play
    public static class Builds
    {
        public static string FolderOf(Era e) { return Path.Combine(Settings.InstallRoot, e.Folder); }
        static string Marker(Era e) { return Path.Combine(FolderOf(e), "underlords-eras-installed.txt"); }
        public static string ExeOf(Era e) { return Path.Combine(FolderOf(e), @"game\bin\win64\underlords.exe"); }

        public static bool Installed(Era e)
        {
            if (e.IsFinal) return Steam.UnderlordsInstall() != null;
            return File.Exists(Marker(e)) && File.Exists(ExeOf(e));
        }

        public static void MarkInstalled(Era e)
        {
            File.WriteAllText(Marker(e), "era=" + e.Id + "\r\ncontent=" + e.ContentManifest + "\r\nbinaries=" + e.BinaryManifest
                              + "\r\ninstalled=" + DateTime.Now.ToString("yyyy-MM-dd HH:mm") + "\r\n");
        }

        public static void Remove(Era e)
        {
            var d = FolderOf(e);
            if (Directory.Exists(d)) Directory.Delete(d, true);
        }

        public static double FreeGB(string path)
        {
            try
            {
                var root = Path.GetPathRoot(Path.GetFullPath(path));
                return new DriveInfo(root).AvailableFreeSpace / 1073741824.0;
            }
            catch { return double.MaxValue; }
        }
    }

    // ------------------------------------------------------------------ UI
    public static class Look
    {
        public static FontFamily Headline = new FontFamily("Segoe UI Black");
        public static FontFamily Body = new FontFamily("Segoe UI");
        public static readonly Brush Bg = new SolidColorBrush(Color.FromRgb(0x16, 0x12, 0x1C));
        public static readonly Brush Card = new SolidColorBrush(Color.FromRgb(0x24, 0x1E, 0x2C));
        public static readonly Brush Text = new SolidColorBrush(Color.FromRgb(0xEE, 0xE8, 0xF2));
        public static readonly Brush Dim = new SolidColorBrush(Color.FromRgb(0xA8, 0x9F, 0xB2));
        public static readonly Brush Gold = new SolidColorBrush(Color.FromRgb(0xE8, 0xC1, 0x5A));
        public static readonly Brush Bad = new SolidColorBrush(Color.FromRgb(0xFF, 0x8A, 0x80));

        // Use the game's own fonts from the player's Underlords install (not shipped with the launcher).
        public static void LoadGameFonts()
        {
            var dirs = new List<string>();
            var inst = Steam.UnderlordsInstall();
            if (inst != null) dirs.Add(Path.Combine(inst, @"game\dac\panorama\fonts"));
            foreach (var e in Eras.All.Where(x => !x.IsFinal))
                dirs.Add(Path.Combine(Builds.FolderOf(e), @"game\dac\panorama\fonts"));
            foreach (var d in dirs)
            {
                try
                {
                    if (!File.Exists(Path.Combine(d, "ravenhook.otf"))) continue;
                    var baseUri = new Uri(d.TrimEnd('\\') + "\\");
                    Headline = new FontFamily(baseUri, "./#Ravenhook");
                    if (File.Exists(Path.Combine(d, "radiance-regular.otf")))
                        Body = new FontFamily(baseUri, "./#Radiance");
                    return;
                }
                catch { }
            }
        }

        public static Button MakeButton(string text, bool primary)
        {
            var b = new Button
            {
                Content = text, Padding = new Thickness(18, 8, 18, 8), Margin = new Thickness(0, 0, 8, 0),
                FontFamily = Headline, FontSize = 18, Cursor = System.Windows.Input.Cursors.Hand,
                Foreground = primary ? Brushes.Black : Text,
                Background = primary ? Gold : new SolidColorBrush(Color.FromRgb(0x3A, 0x31, 0x44)),
                BorderThickness = new Thickness(0),
            };
            return b;
        }
    }

    public class EraCard : Border
    {
        public readonly Era Era;
        readonly MainWindow main;
        readonly TextBlock status;
        readonly ProgressBar bar;
        readonly StackPanel buttons;
        CancellationTokenSource cts;
        public bool Busy { get { return cts != null; } }

        public EraCard(Era era, MainWindow main)
        {
            Era = era; this.main = main;
            Width = 330; Margin = new Thickness(10); CornerRadius = new CornerRadius(10);
            Background = Look.Card; ClipToBounds = true;

            var stack = new StackPanel();
            Child = stack;

            // picture: the era's letter in the game's headline font on the era's colour
            var tile = new Grid { Height = 150 };
            var c2 = Color.FromRgb((byte)(era.Color.R * 0.45), (byte)(era.Color.G * 0.45), (byte)(era.Color.B * 0.45));
            tile.Background = new LinearGradientBrush(era.Color, c2, 45);
            var letter = new TextBlock
            {
                Text = era.Letter, FontFamily = Look.Headline, FontSize = era.Letter.Length > 1 ? 96 : 120,
                Foreground = Brushes.White, HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center,
                Effect = new DropShadowEffect { BlurRadius = 12, ShadowDepth = 3, Opacity = 0.6 },
            };
            tile.Children.Add(letter);
            if (era.IsBonus)
                tile.Children.Add(new Border
                {
                    Background = Look.Gold, CornerRadius = new CornerRadius(4), Padding = new Thickness(8, 2, 8, 2),
                    HorizontalAlignment = HorizontalAlignment.Right, VerticalAlignment = VerticalAlignment.Top, Margin = new Thickness(10),
                    Child = new TextBlock { Text = "BONUS", FontFamily = Look.Headline, FontSize = 14, Foreground = Brushes.Black },
                });
            stack.Children.Add(tile);

            var body = new StackPanel { Margin = new Thickness(16, 12, 16, 16) };
            stack.Children.Add(body);
            body.Children.Add(new TextBlock { Text = era.Title.ToUpper(), FontFamily = Look.Headline, FontSize = 24, Foreground = Look.Text });
            body.Children.Add(new TextBlock { Text = era.Dates, FontFamily = Look.Body, FontSize = 13, Foreground = Look.Gold, Margin = new Thickness(0, 0, 0, 6) });
            body.Children.Add(new TextBlock { Text = era.Description, FontFamily = Look.Body, FontSize = 13, Foreground = Look.Dim, TextWrapping = TextWrapping.Wrap, Height = 54 });
            status = new TextBlock { FontFamily = Look.Body, FontSize = 12.5, Foreground = Look.Text, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 8, 0, 6) };
            body.Children.Add(status);
            bar = new ProgressBar { Height = 8, Minimum = 0, Maximum = 100, Visibility = Visibility.Collapsed, Margin = new Thickness(0, 0, 0, 8),
                                    Foreground = Look.Gold, Background = new SolidColorBrush(Color.FromRgb(0x3A, 0x31, 0x44)), BorderThickness = new Thickness(0) };
            body.Children.Add(bar);
            buttons = new StackPanel { Orientation = Orientation.Horizontal };
            body.Children.Add(buttons);
            Refresh();
        }

        void SetStatus(string text, bool bad = false)
        {
            status.Text = text;
            status.Foreground = bad ? Look.Bad : Look.Text;
        }

        public void Refresh()
        {
            buttons.Children.Clear();
            bar.Visibility = Visibility.Collapsed;
            if (Era.IsFinal)
            {
                if (Builds.Installed(Era))
                {
                    SetStatus("Installed in Steam.");
                    var play = Look.MakeButton("PLAY", true); play.Click += (s, e) => main.PlayFinal(); buttons.Children.Add(play);
                }
                else
                {
                    SetStatus("Not in your Steam library yet. It's free.");
                    var get = Look.MakeButton("GET IN STEAM", true); get.Click += (s, e) => Steam.Open("steam://install/1046930"); buttons.Children.Add(get);
                }
                return;
            }
            if (Builds.Installed(Era))
            {
                SetStatus("Installed. Plays offline against bots.");
                var play = Look.MakeButton("PLAY", true); play.Click += (s, e) => main.Play(Era); buttons.Children.Add(play);
                var rm = Look.MakeButton("REMOVE", false); rm.Click += (s, e) => RemoveClicked(); buttons.Children.Add(rm);
            }
            else
            {
                SetStatus(string.Format("Not installed. Download: about {0:0.0} GB from Steam.", Era.SizeGB));
                var inst = Look.MakeButton("INSTALL", true); inst.Click += (s, e) => InstallClicked(); buttons.Children.Add(inst);
            }
        }

        void RemoveClicked()
        {
            if (MessageBox.Show(main, "Remove era " + Era.Letter + " (" + Era.Title + ") from this PC?\n\nYou can install it again later.",
                                "Underlords Eras", MessageBoxButton.YesNo, MessageBoxImage.Question) != MessageBoxResult.Yes) return;
            if (Steam.GameRunning()) { MessageBox.Show(main, "Close Dota Underlords first.", "Underlords Eras"); return; }
            try { Builds.Remove(Era); } catch (Exception ex) { MessageBox.Show(main, "Couldn't remove it: " + ex.Message, "Underlords Eras"); }
            Refresh();
        }

        public void StartInstall() { InstallClicked(); }

        async void InstallClicked()
        {
            if (main.AnyBusy()) { MessageBox.Show(main, "Another era is still downloading. Please wait for it to finish.", "Underlords Eras"); return; }
            if (!File.Exists(DD.Exe)) { MessageBox.Show(main, "The download tool is missing (tools\\DepotDownloader.exe). Please unzip the whole Underlords Eras folder again.", "Underlords Eras"); return; }
            if (Steam.UnderlordsInstall() == null)
            {
                if (MessageBox.Show(main, "Dota Underlords needs to be in your Steam library first (it's free).\n\nOpen Steam to get it now?",
                                    "Underlords Eras", MessageBoxButton.YesNo) == MessageBoxResult.Yes)
                    Steam.Open("steam://install/1046930");
                return;
            }
            var root = Settings.InstallRoot;
            var free = Builds.FreeGB(root);
            if (free < Era.SizeGB + 1)
            {
                MessageBox.Show(main, string.Format("Not enough free space. Era {0} needs about {1:0.0} GB, and the drive has {2:0.0} GB free.\n\nFree some space, or choose another folder at the bottom of the window.",
                                Era.Letter, Era.SizeGB + 1, free), "Underlords Eras");
                return;
            }
            var account = await main.EnsureSignedIn();
            if (account == null) return;

            cts = new CancellationTokenSource();
            buttons.Children.Clear();
            var cancel = Look.MakeButton("CANCEL", false); cancel.Click += (s, e) => { if (cts != null) cts.Cancel(); }; buttons.Children.Add(cancel);
            bar.Value = 0; bar.Visibility = Visibility.Visible;
            SetStatus("Starting download...");

            var dir = Builds.FolderOf(Era);
            var token = cts.Token;
            string error = null;
            bool signIn = false;
            double w1 = Math.Min(0.4, 0.7 / Math.Max(1, Era.SizeGB));
            try
            {
                Directory.CreateDirectory(dir);
                var steps = new[]
                {
                    Tuple.Create(Eras.BinaryDepot, Era.BinaryManifest, 0.0, w1, "Downloading program files"),
                    Tuple.Create(Eras.ContentDepot, Era.ContentManifest, w1, 1 - w1, "Downloading game files"),
                };
                foreach (var st in steps)
                {
                    if (token.IsCancellationRequested) break;
                    var step = st;
                    Dispatcher.Invoke(new Action(() => SetStatus(step.Item5 + "...")));
                    var r = await Task.Run(() => DD.Run(DD.BaseArgs(account, step.Item1, step.Item2, dir), null,
                        pct => Dispatcher.BeginInvoke(new Action(() =>
                        {
                            bar.Value = 100 * (step.Item3 + step.Item4 * pct / 100);
                            status.Text = string.Format("{0}... {1:0}%", step.Item5, bar.Value);
                        })), token));
                    if (token.IsCancellationRequested) break;
                    if (r.NeedsSignIn) { signIn = true; break; }
                    if (!r.Finished) { error = r.Error; break; }
                }
                if (!token.IsCancellationRequested && error == null && !signIn)
                {
                    File.WriteAllText(Path.Combine(dir, @"game\bin\win64\steam_appid.txt"), Eras.App.ToString());
                    if (Era.NeedsNetFix)
                    {
                        SetStatus("Applying the networking fix...");
                        error = await Task.Run(() => ApplyNetFix(account, dir, token));
                    }
                    if (error == null && !token.IsCancellationRequested)
                    {
                        if (!File.Exists(Builds.ExeOf(Era))) error = "The download finished, but the game program is missing.";
                        else Builds.MarkInstalled(Era);
                    }
                }
            }
            catch (Exception ex) { error = ex.Message; }
            var cancelled = token.IsCancellationRequested;
            cts = null;
            Refresh();
            if (cancelled) SetStatus("Download cancelled. Press INSTALL to continue where it stopped.");
            else if (signIn)
            {
                Settings.Account = null;
                SetStatus("Steam sign-in needed again. Press INSTALL to continue.", true);
            }
            else if (error != null) SetStatus("Download failed: " + error + "\nPress INSTALL to try again; it continues where it stopped.", true);
            else SetStatus("Installed. Plays offline against bots.");
        }

        static string ApplyNetFix(string account, string dir, CancellationToken token)
        {
            var tmp = Path.Combine(Path.GetTempPath(), "UnderlordsEras-netfix");
            var list = Path.Combine(Path.GetTempPath(), "UnderlordsEras-netfix.txt");
            File.WriteAllText(list, @"game\bin\win64\steamnetworkingsockets.dll" + "\r\n");
            var a = DD.BaseArgs(account, Eras.BinaryDepot, Eras.NetFixManifest, tmp);
            a.Add("-filelist"); a.Add(list);
            var r = DD.Run(a, null, null, token);
            var src = Path.Combine(tmp, @"game\bin\win64\steamnetworkingsockets.dll");
            if (!r.Finished || !File.Exists(src)) return "couldn't download the networking fix (" + (r.Error ?? "unknown") + ").";
            var dst = Path.Combine(dir, @"game\bin\win64\steamnetworkingsockets.dll");
            if (File.Exists(dst) && !File.Exists(dst + ".orig")) File.Copy(dst, dst + ".orig");
            File.Copy(src, dst, true);
            try { Directory.Delete(tmp, true); File.Delete(list); } catch { }
            return null;
        }
    }

    // Shows DepotDownloader's QR code as a picture, for the Steam phone app.
    public class SignInWindow : Window
    {
        readonly Image qr = new Image { Width = 300, Height = 300, Margin = new Thickness(0, 12, 0, 12) };
        readonly TextBlock info;
        readonly CancellationTokenSource cts = new CancellationTokenSource();
        public string Account;

        public SignInWindow(Window owner)
        {
            Owner = owner; Title = "Sign in to Steam"; Width = 440; SizeToContent = SizeToContent.Height;
            WindowStartupLocation = WindowStartupLocation.CenterOwner; ResizeMode = ResizeMode.NoResize; Background = Look.Bg;
            var s = new StackPanel { Margin = new Thickness(24) };
            Content = s;
            s.Children.Add(new TextBlock { Text = "SIGN IN WITH THE STEAM APP", FontFamily = Look.Headline, FontSize = 22, Foreground = Look.Text });
            s.Children.Add(new TextBlock
            {
                Text = "Downloads come from Steam with your own account. This is needed only once.\n\n"
                     + "1. Open the Steam app on your phone.\n2. Tap the shield (Steam Guard) and choose to scan a QR code.\n3. Point your phone at the code below and approve.",
                FontFamily = Look.Body, FontSize = 13.5, Foreground = Look.Dim, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 8, 0, 0),
            });
            RenderOptions.SetBitmapScalingMode(qr, BitmapScalingMode.NearestNeighbor);
            var frame = new Border { Background = Brushes.White, HorizontalAlignment = HorizontalAlignment.Center, Margin = new Thickness(0, 12, 0, 0), Child = qr };
            s.Children.Add(frame);
            info = new TextBlock { Text = "Getting a code from Steam...", FontFamily = Look.Body, FontSize = 13, Foreground = Look.Text, TextWrapping = TextWrapping.Wrap, HorizontalAlignment = HorizontalAlignment.Center };
            s.Children.Add(info);
            var cancel = Look.MakeButton("CANCEL", false); cancel.HorizontalAlignment = HorizontalAlignment.Center; cancel.Margin = new Thickness(0, 16, 0, 0);
            cancel.Click += (o, e) => { cts.Cancel(); DialogResult = false; };
            s.Children.Add(cancel);
            Closing += (o, e) => cts.Cancel();
            Loaded += async (o, e) => await RunSignIn();
        }

        async Task RunSignIn()
        {
            var tmp = Path.Combine(Path.GetTempPath(), "UnderlordsEras-signin");
            var args = new List<string> { "-app", Eras.App.ToString(), "-depot", Eras.BinaryDepot.ToString(), "-manifest", Eras.NetFixManifest,
                                          "-qr", "-remember-password", "-dir", tmp, "-manifest-only" };
            var grid = new List<string>();
            bool inQr = false;
            string seenName = null;
            var token = cts.Token;
            var r = await Task.Run(() => DD.Run(args, line =>
            {
                if (line.IndexOf("QR code", StringComparison.OrdinalIgnoreCase) >= 0) { inQr = true; grid.Clear(); return; }
                var m = Regex.Match(line, "Logging '([^']+)' into Steam");
                if (m.Success) seenName = m.Groups[1].Value;
                if (!inQr) return;
                if (line.Length > 0 && line.All(ch => ch == ' ' || ch > 127)) { grid.Add(line); return; }
                // end of the QR block
                inQr = false;
                var rows = grid.ToList();
                Dispatcher.BeginInvoke(new Action(() =>
                {
                    var img = Render(rows);
                    qr.Source = img;
                    info.Text = "Waiting for you to scan the code...";
                    try
                    {
                        var enc = new PngBitmapEncoder(); enc.Frames.Add(BitmapFrame.Create(img));
                        Directory.CreateDirectory(Settings.Dir);
                        using (var f = File.Create(Path.Combine(Settings.Dir, "last-qr.png"))) enc.Save(f);
                    }
                    catch { }
                }));
            }, null, token));
            try { Directory.Delete(tmp, true); } catch { }
            try { Directory.CreateDirectory(Settings.Dir); File.WriteAllText(Path.Combine(Settings.Dir, "last-signin.log"), r.Output); } catch { }
            if (token.IsCancellationRequested) return;
            if (!r.Finished)
            {
                info.Foreground = Look.Bad;
                info.Text = "Sign-in didn't complete: " + (r.Error ?? "unknown") + "\nClose this window and press INSTALL to try again.";
                return;
            }
            info.Text = "Signed in. Checking...";
            // Find the account name the remembered sign-in is stored under.
            var candidates = new List<string>();
            if (seenName != null) candidates.Add(seenName);
            candidates.AddRange(Steam.KnownAccounts().Where(a => !candidates.Contains(a)));
            foreach (var c in candidates)
            {
                var name = c;
                if (await Task.Run(() => DD.CanUse(name, token))) { Account = name; DialogResult = true; return; }
            }
            var typed = AskName();
            if (typed != null && await Task.Run(() => DD.CanUse(typed, token))) { Account = typed; DialogResult = true; return; }
            info.Foreground = Look.Bad;
            info.Text = "Signed in, but the account name couldn't be confirmed. Close this window and try again.";
        }

        string AskName()
        {
            var w = new Window { Owner = this, Title = "Steam account name", Width = 380, SizeToContent = SizeToContent.Height,
                                 WindowStartupLocation = WindowStartupLocation.CenterOwner, ResizeMode = ResizeMode.NoResize };
            var s = new StackPanel { Margin = new Thickness(16) };
            s.Children.Add(new TextBlock { Text = "Type your Steam account name (the name you sign in with, not your password):", TextWrapping = TextWrapping.Wrap });
            var tb = new TextBox { Margin = new Thickness(0, 8, 0, 8) };
            s.Children.Add(tb);
            var ok = new Button { Content = "OK", Width = 80, IsDefault = true, HorizontalAlignment = HorizontalAlignment.Right };
            ok.Click += (o, e) => w.DialogResult = true;
            s.Children.Add(ok);
            w.Content = s;
            return w.ShowDialog() == true && tb.Text.Trim().Length > 0 ? tb.Text.Trim() : null;
        }

        // Each QR module is two characters wide and one line tall in DepotDownloader's output.
        static BitmapSource Render(List<string> rows)
        {
            if (rows.Count == 0) return null;
            int h = rows.Count, w = rows.Max(r => r.Length) / 2;
            if (w == 0) return null;
            const int s = 6;
            var dv = new DrawingVisual();
            using (var dc = dv.RenderOpen())
            {
                dc.DrawRectangle(Brushes.White, null, new Rect(0, 0, w * s, h * s));
                for (int y = 0; y < h; y++)
                    for (int x = 0; x < w; x++)
                    {
                        var i = x * 2;
                        if (i < rows[y].Length && rows[y][i] != ' ')
                            dc.DrawRectangle(Brushes.Black, null, new Rect(x * s, y * s, s, s));
                    }
            }
            var bmp = new RenderTargetBitmap(w * s, h * s, 96, 96, PixelFormats.Pbgra32);
            bmp.Render(dv);
            return bmp;
        }
    }

    public class MainWindow : Window
    {
        readonly List<EraCard> cards = new List<EraCard>();
        readonly TextBlock steamInfo, folderInfo;

        public MainWindow()
        {
            Look.LoadGameFonts();
            Title = "Underlords Eras " + Updater.CurrentVersion; Width = 1110; Height = 860; MinWidth = 420; MinHeight = 400;
            Background = Look.Bg; WindowStartupLocation = WindowStartupLocation.CenterScreen;
            var dock = new DockPanel();
            Content = dock;

            var head = new StackPanel { Margin = new Thickness(20, 16, 20, 4) };
            DockPanel.SetDock(head, Dock.Top);
            head.Children.Add(new TextBlock { Text = "UNDERLORDS ERAS", FontFamily = Look.Headline, FontSize = 40, Foreground = Look.Gold });
            head.Children.Add(new TextBlock { Text = "Pick a moment in Dota Underlords history. Install it once, then press Play. Old eras play offline against bots.",
                                              FontFamily = Look.Body, FontSize = 14, Foreground = Look.Dim, TextWrapping = TextWrapping.Wrap });
            updateBar = new Border { Background = new SolidColorBrush(Color.FromRgb(0x3A, 0x31, 0x44)), CornerRadius = new CornerRadius(8),
                                     Padding = new Thickness(14, 8, 14, 8), Margin = new Thickness(0, 10, 0, 0), Visibility = Visibility.Collapsed };
            var ub = new DockPanel();
            updateButton = Look.MakeButton("UPDATE", true); updateButton.Click += (s, e) => DoUpdate();
            DockPanel.SetDock(updateButton, Dock.Right);
            ub.Children.Add(updateButton);
            updateText = new TextBlock { FontFamily = Look.Body, FontSize = 14, Foreground = Look.Text, VerticalAlignment = VerticalAlignment.Center, TextWrapping = TextWrapping.Wrap };
            ub.Children.Add(updateText);
            updateBar.Child = ub;
            head.Children.Add(updateBar);
            dock.Children.Add(head);

            var foot = new DockPanel { Margin = new Thickness(20, 6, 20, 12), LastChildFill = false };
            DockPanel.SetDock(foot, Dock.Bottom);
            var left = new StackPanel();
            steamInfo = new TextBlock { FontFamily = Look.Body, FontSize = 12.5, Foreground = Look.Dim };
            folderInfo = new TextBlock { FontFamily = Look.Body, FontSize = 12.5, Foreground = Look.Dim };
            left.Children.Add(steamInfo); left.Children.Add(folderInfo);
            DockPanel.SetDock(left, Dock.Left);
            foot.Children.Add(left);
            var right = new StackPanel { Orientation = Orientation.Horizontal };
            DockPanel.SetDock(right, Dock.Right);
            var help = Look.MakeButton("HELP", false); help.Click += (s, e) => OpenHelp(); right.Children.Add(help);
            var folder = Look.MakeButton("INSTALL FOLDER", false); folder.Click += (s, e) => ChangeFolder(); right.Children.Add(folder);
            var upd = Look.MakeButton("CHECK FOR UPDATES", false); upd.Click += (s, e) => CheckForUpdates(false); right.Children.Add(upd);
            foot.Children.Add(right);
            dock.Children.Add(foot);

            var wrap = new WrapPanel { Margin = new Thickness(10), HorizontalAlignment = HorizontalAlignment.Center };
            foreach (var e in Eras.All) { var c = new EraCard(e, this); cards.Add(c); wrap.Children.Add(c); }
            dock.Children.Add(new ScrollViewer { Content = wrap, VerticalScrollBarVisibility = ScrollBarVisibility.Auto });

            UpdateFooter();
            var t = new System.Windows.Threading.DispatcherTimer { Interval = TimeSpan.FromSeconds(3) };
            t.Tick += (s, e) => UpdateFooter();
            t.Start();
            Updater.CleanUp();
            ContentRendered += (s, e) => CheckForUpdates(!AutoConfirmUpdate);
            Closing += (s, e) =>
            {
                if (AnyBusy() && MessageBox.Show(this, "A download is still running. Stop it and close?", "Underlords Eras", MessageBoxButton.YesNo) != MessageBoxResult.Yes)
                    e.Cancel = true;
            };
        }

        public static bool AutoConfirmUpdate;   // --update-yes (testing)
        readonly Border updateBar;
        readonly TextBlock updateText;
        readonly Button updateButton;
        ReleaseInfo pending;
        bool updating;

        public bool AnyBusy() { return updating || cards.Any(c => c.Busy); }

        // quiet = the automatic check at start: no message unless there's an update
        async void CheckForUpdates(bool quiet)
        {
            if (updating) return;
            ReleaseInfo r = null;
            string error = null;
            try { r = await Task.Run(() => Updater.Latest()); } catch (Exception ex) { error = ex.Message; }
            if (Updater.IsNewer(r))
            {
                pending = r;
                updateText.Text = "Version " + r.Version + " of Underlords Eras is available (you have " + Updater.CurrentVersion + ").";
                updateButton.Visibility = Visibility.Visible;
                updateBar.Visibility = Visibility.Visible;
                if (!quiet) DoUpdate();
                return;
            }
            if (quiet) return;
            if (error != null) MessageBox.Show(this, "Couldn't check for updates. Check your internet connection and try again.\n\n(" + error + ")", "Underlords Eras");
            else MessageBox.Show(this, "You have the latest version (" + Updater.CurrentVersion + ").", "Underlords Eras");
        }

        async void DoUpdate()
        {
            if (pending == null) return;
            if (cards.Any(c => c.Busy)) { MessageBox.Show(this, "Wait for the download to finish, then update.", "Underlords Eras"); return; }
            if (!AutoConfirmUpdate && MessageBox.Show(this, "Update Underlords Eras to version " + pending.Version + " now?\n\nThe launcher restarts by itself. Your installed eras stay as they are.",
                                "Underlords Eras", MessageBoxButton.YesNo) != MessageBoxResult.Yes) return;
            updating = true;
            updateButton.Visibility = Visibility.Collapsed;
            updateText.Text = "Downloading the update...";
            var r = pending;
            string exe = null, error = null;
            try
            {
                exe = await Task.Run(() => Updater.Install(r, pct => Dispatcher.BeginInvoke(new Action(() => updateText.Text = "Downloading the update... " + pct + "%"))));
            }
            catch (Exception ex) { error = ex.Message; }
            updating = false;
            if (error != null)
            {
                updateText.Text = "The update failed: " + error + " Try again later.";
                updateButton.Visibility = Visibility.Visible;
                return;
            }
            updateText.Text = "Updated. Restarting...";
            try { Process.Start(new ProcessStartInfo(exe) { WorkingDirectory = Path.GetDirectoryName(exe), UseShellExecute = false }); } catch { }
            Application.Current.Shutdown();
        }
        public EraCard Card(string id) { return cards.FirstOrDefault(c => c.Era.Id == id); }

        void UpdateFooter()
        {
            if (Steam.SteamPath() == null) steamInfo.Text = "Steam: not found on this PC. Install Steam first (store.steampowered.com).";
            else steamInfo.Text = "Steam: " + (Steam.IsRunning() ? "running" : "not running (it starts when you press Play)")
                                  + (Settings.Account != null ? "    Signed in for downloads as: " + Settings.Account : "");
            folderInfo.Text = "Install folder: " + Settings.InstallRoot;
        }

        void ChangeFolder()
        {
            if (AnyBusy()) { MessageBox.Show(this, "Wait for the download to finish first.", "Underlords Eras"); return; }
            using (var d = new System.Windows.Forms.FolderBrowserDialog { Description = "Choose where the eras are installed. Already installed eras stay where they are.", SelectedPath = Settings.InstallRoot })
            {
                if (d.ShowDialog() != System.Windows.Forms.DialogResult.OK) return;
                var path = d.SelectedPath;
                if (!path.EndsWith("Underlords Eras", StringComparison.OrdinalIgnoreCase)) path = Path.Combine(path, "Underlords Eras");
                Settings.InstallRoot = path;
            }
            foreach (var c in cards) c.Refresh();
            UpdateFooter();
        }

        void OpenHelp()
        {
            var f = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "Read me first.html");
            if (File.Exists(f)) Steam.Open(f); else MessageBox.Show(this, "The help page (Read me first.html) is missing from the folder.", "Underlords Eras");
        }

        // Returns the account name to download with, signing in with a QR code if needed.
        public async Task<string> EnsureSignedIn()
        {
            var acc = Settings.Account;
            if (acc != null) return acc;
            // An existing remembered sign-in (e.g. the PC already used DepotDownloader) is reused.
            foreach (var a in Steam.KnownAccounts())
            {
                var name = a;
                if (await Task.Run(() => DD.CanUse(name, CancellationToken.None))) { Settings.Account = name; UpdateFooter(); return name; }
            }
            var w = new SignInWindow(this);
            if (w.ShowDialog() == true && w.Account != null) { Settings.Account = w.Account; UpdateFooter(); return w.Account; }
            return null;
        }

        bool ReadyToPlay()
        {
            if (Steam.GameRunning()) { MessageBox.Show(this, "Dota Underlords is already running. Close it first, then press Play again.", "Underlords Eras"); return false; }
            if (Steam.SteamPath() == null) { MessageBox.Show(this, "Steam isn't installed on this PC. Install Steam from store.steampowered.com first.", "Underlords Eras"); return false; }
            if (!Steam.IsRunning())
            {
                Steam.Start();
                MessageBox.Show(this, "Starting Steam. Wait until Steam has opened and you're signed in, then press Play again.", "Underlords Eras");
                return false;
            }
            return true;
        }

        public void Play(Era e)
        {
            if (!ReadyToPlay()) return;
            var exe = Builds.ExeOf(e);
            try
            {
                Process.Start(new ProcessStartInfo(exe, "-dac_offline -consolelog") { WorkingDirectory = Path.GetDirectoryName(exe), UseShellExecute = false });
            }
            catch (Exception ex) { MessageBox.Show(this, "Couldn't start the game: " + ex.Message, "Underlords Eras"); }
        }

        public void PlayFinal()
        {
            if (!ReadyToPlay()) return;
            Steam.Open("steam://rungameid/1046930");
        }
    }

    public static class Program
    {
        [STAThread]
        public static void Main(string[] args)
        {
            var app = new Application();
            app.DispatcherUnhandledException += (s, e) =>
            {
                MessageBox.Show("Something went wrong: " + e.Exception.Message, "Underlords Eras");
                e.Handled = true;
            };
            if (args.Length == 1 && args[0] == "--update-yes") MainWindow.AutoConfirmUpdate = true;
            var w = new MainWindow();
            // --install <era id>: press INSTALL on that era once the window is up (testing)
            if (args.Length == 2 && args[0] == "--install")
            {
                var id = args[1];
                w.ContentRendered += (s, e) => { var c = w.Card(id); if (c != null) c.StartInstall(); };
            }
            // --signin: show the QR sign-in window even if a sign-in is remembered (testing)
            if (args.Length == 1 && args[0] == "--signin")
                w.ContentRendered += (s, e) => new SignInWindow(w).ShowDialog();
            // --snapshot <file.png>: save a picture of the window and exit (for docs and testing)
            if (args.Length == 2 && args[0] == "--snapshot")
            {
                var file = args[1];
                w.ContentRendered += (s, e) => w.Dispatcher.BeginInvoke(new Action(() =>
                {
                    var el = (FrameworkElement)w.Content;
                    var bmp = new RenderTargetBitmap((int)el.ActualWidth, (int)el.ActualHeight, 96, 96, PixelFormats.Pbgra32);
                    var dv = new DrawingVisual();
                    using (var dc = dv.RenderOpen())
                    {
                        dc.DrawRectangle(Look.Bg, null, new Rect(0, 0, el.ActualWidth, el.ActualHeight));
                        dc.DrawRectangle(new VisualBrush(el), null, new Rect(0, 0, el.ActualWidth, el.ActualHeight));
                    }
                    bmp.Render(dv);
                    var enc = new PngBitmapEncoder();
                    enc.Frames.Add(BitmapFrame.Create(bmp));
                    using (var f = File.Create(file)) enc.Save(f);
                    app.Shutdown();
                }), System.Windows.Threading.DispatcherPriority.ApplicationIdle);
            }
            app.Run(w);
        }
    }
}
