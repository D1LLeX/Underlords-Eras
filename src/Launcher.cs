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

        // The signed-in Steam user's account ID (the game identifies players by it), or 0.
        public static uint ActiveAccount()
        {
            try
            {
                using (var k = Registry.CurrentUser.OpenSubKey(@"Software\Valve\Steam\ActiveProcess"))
                {
                    var v = k == null ? null : k.GetValue("ActiveUser");
                    if (v is int) return unchecked((uint)(int)v);
                }
            }
            catch { }
            return 0;
        }

        // The signed-in user's Steam display name (from Steam's loginusers.vdf), or null.
        public static string PersonaName()
        {
            var sp = SteamPath();
            if (sp == null) return null;
            try
            {
                var t = File.ReadAllText(Path.Combine(sp, @"config\loginusers.vdf"));
                var acct = ActiveAccount();
                string first = null;
                foreach (Match m in Regex.Matches(t, "\"(\\d+)\"\\s*\\{([^}]*)\\}"))
                {
                    var pn = Regex.Match(m.Groups[2].Value, "\"PersonaName\"\\s+\"([^\"]*)\"");
                    if (!pn.Success) continue;
                    if (first == null) first = pn.Groups[1].Value;
                    ulong id;
                    if (acct != 0 && ulong.TryParse(m.Groups[1].Value, out id) && (uint)(id & 0xFFFFFFFF) == acct) return pn.Groups[1].Value;
                }
                return first;
            }
            catch { return null; }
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
        public const string CurrentVersion = "1.4.12";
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

    // ------------------------------------------------------------------ Hero Builder (advanced features)
    // The editor and tools ship in HeroBuilder\ (Python's official portable package + our scripts).
    // Everything the tools read comes from this PC: the player's Underlords install and the era builds
    // this launcher downloaded. The original game files are backed up before anything is changed.
    public class CustomBuild { public string Name, Base, Author; }

    public static class HeroBuilder
    {
        public static string Home { get { return Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "HeroBuilder"); } }
        public static string Python { get { return Path.Combine(Home, @"python\python.exe"); } }
        static string Tool(string name) { return Path.Combine(Home, @"tools\herobuilder\" + name); }
        public static string Data { get { return Path.Combine(Settings.Dir, "HeroBuilder"); } }
        public static string EditorDir { get { return Path.Combine(Data, "editor"); } }
        public static string Editor { get { return Path.Combine(EditorDir, "builder.html"); } }
        static string ConfigPath { get { return Path.Combine(Data, "config.json"); } }

        public static bool Available { get { return File.Exists(Python) && File.Exists(Tool("apply.py")); } }

        public static bool Enabled
        {
            get { return Settings.Get("AdvancedFeatures", "0") == "1"; }
            set { Settings.Set("AdvancedFeatures", value ? "1" : "0"); }
        }

        static List<Era> InstalledEras(params string[] ids)
        {
            return ids.Select(id => Eras.All.First(x => x.Id == id)).Where(Builds.Installed).ToList();
        }

        public static string WriteConfig()
        {
            var game = Steam.UnderlordsInstall();
            if (game == null) throw new Exception("Dota Underlords isn't installed in Steam.");
            var eraBuilds = new Dictionary<string, object>();
            foreach (var e in InstalledEras("A", "B", "C", "D", "E")) eraBuilds[e.Id] = Builds.FolderOf(e);
            var cfg = new Dictionary<string, object>
            {
                { "game", game },
                { "originals", Path.Combine(Data, "originals") },
                { "work", Path.Combine(Data, "work") },
                { "out", EditorDir },
                { "era_builds", eraBuilds },
                { "image_builds", InstalledEras("E", "BETA", "D", "C", "B", "A").Select(Builds.FolderOf).ToArray() },
                { "hero_asset_builds", InstalledEras("BETA", "D").Select(Builds.FolderOf).ToArray() },
            };
            Directory.CreateDirectory(Data);
            File.WriteAllText(ConfigPath, new JavaScriptSerializer().Serialize(cfg), new UTF8Encoding(false));
            return ConfigPath;
        }

        // One command-line argument, quoted the Windows way (CommandLineToArgvW rules): backslashes are literal
        // except before a quote, where they are doubled, so a value ending in '\' (a LAN friend's name, a folder)
        // can't run into the next argument.
        static string Quote(string s)
        {
            var sb = new StringBuilder("\"");
            int bs = 0;
            foreach (var ch in s ?? "")
            {
                if (ch == '\\') { bs++; continue; }
                if (ch == '"') { sb.Append('\\', bs * 2 + 1); sb.Append('"'); bs = 0; continue; }
                sb.Append('\\', bs); bs = 0; sb.Append(ch);
            }
            sb.Append('\\', bs * 2);
            return sb.Append('"').ToString();
        }

        // Runs one of the tools with the bundled Python; every output line goes to onLine. Returns the exit code.
        public static int Run(string tool, string[] args, Action<string> onLine)
        {
            return RunScript(Tool(tool), args, onLine);
        }

        // Same, for a script anywhere under HeroBuilder\tools (e.g. "lan_patch.py").
        public static int RunInTools(string relPath, string[] args, Action<string> onLine)
        {
            return RunScript(Path.Combine(Home, "tools", relPath), args, onLine);
        }

        static int RunScript(string script, string[] args, Action<string> onLine)
        {
            var cfg = WriteConfig();
            var psi = new ProcessStartInfo(Python)
            {
                UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8, WorkingDirectory = Home,
                Arguments = "-I -u -X utf8 " + Quote(script) + string.Concat(args.Select(a => " " + Quote(a))),
            };
            psi.EnvironmentVariables["UE_CONFIG"] = cfg;
            using (var p = new Process { StartInfo = psi })
            {
                p.OutputDataReceived += (s, e) => { if (e.Data != null && onLine != null) onLine(e.Data); };
                p.ErrorDataReceived += (s, e) => { if (e.Data != null && onLine != null) onLine(e.Data); };
                p.Start();
                p.BeginOutputReadLine(); p.BeginErrorReadLine();
                p.WaitForExit();
                return p.ExitCode;
            }
        }

        // The editor is made again when the installed eras or the tools change.
        static string Signature()
        {
            var eras = string.Join(",", Eras.All.Where(e => !e.IsFinal && Builds.Installed(e)).Select(e => e.Id).ToArray());
            return Updater.CurrentVersion + "|" + eras + "|" + File.GetLastWriteTimeUtc(Tool("builder.html")).Ticks + "|" + File.GetLastWriteTimeUtc(Tool("catalog.py")).Ticks;
        }
        static string SignatureFile { get { return Path.Combine(EditorDir, "made-for.txt"); } }
        public static bool EditorReady
        {
            get { try { return File.Exists(Editor) && File.Exists(SignatureFile) && File.ReadAllText(SignatureFile) == Signature(); } catch { return false; } }
        }
        public static void MarkEditorReady() { File.WriteAllText(SignatureFile, Signature()); }

        // The custom build installed in the player's game, or null for the normal game.
        public static CustomBuild Installed()
        {
            var game = Steam.UnderlordsInstall();
            if (game == null) return null;
            var m = Path.Combine(game, @"game\dac_mods\underlords-build-installed.json");
            if (!File.Exists(m)) return null;
            try
            {
                var d = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(m));
                object n, b, a;
                d.TryGetValue("name", out n); d.TryGetValue("base", out b); d.TryGetValue("author", out a);
                return new CustomBuild { Name = (n as string) ?? "(no name)", Base = b as string, Author = a as string };
            }
            catch { return new CustomBuild { Name = "(unknown)" }; }
        }

        public const string Warning =
            "Advanced features add the Hero Builder: make your own version of Dota Underlords (heroes, costs, alliances, " +
            "abilities, items) and install it into the game on this PC.\n\n" +
            "Please read first:\n" +
            "• It changes Dota Underlords' files on your PC. Valve's Steam Subscriber Agreement may not allow that, " +
            "so you use it at your own risk.\n" +
            "• Custom builds are for offline play against bots. The normal game must be restored before playing online; " +
            "the launcher reminds you and does it for you.\n" +
            "• You can turn this off again at any time.\n\n" +
            "Turn on advanced features?";
    }

    public class HeroBuilderWindow : Window
    {
        readonly MainWindow main;
        readonly TextBlock state;
        readonly TextBox log;
        readonly WrapPanel buttons;
        bool busy;

        public HeroBuilderWindow(MainWindow main)
        {
            this.main = main; Owner = main;
            Title = "Hero Builder"; Width = 760; Height = 640; MinWidth = 420; MinHeight = 380;
            Background = Look.Bg; WindowStartupLocation = WindowStartupLocation.CenterOwner;
            var dock = new DockPanel { Margin = new Thickness(22, 18, 22, 18) };
            Content = dock;
            var head = new StackPanel();
            DockPanel.SetDock(head, Dock.Top);
            head.Children.Add(new TextBlock { Text = "HERO BUILDER", FontFamily = Look.Headline, FontSize = 36, Foreground = Look.Gold });
            head.Children.Add(new TextBlock
            {
                Text = "Make your own version of the game: heroes, costs, tiers, alliances, abilities, items and loot. Then install it here and play it offline against bots.",
                FontFamily = Look.Body, FontSize = 14, Foreground = Look.Dim, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 2, 0, 14),
            });
            state = new TextBlock { FontFamily = Look.Body, FontSize = 15, Foreground = Look.Text, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 0, 0, 12) };
            head.Children.Add(state);
            buttons = new WrapPanel();
            head.Children.Add(buttons);
            head.Children.Add(new TextBlock
            {
                Text = "1. OPEN THE EDITOR: it opens in your web browser. Make your changes, then click Export build; your browser saves a .uebuild.json file (usually in Downloads).\n" +
                       "2. INSTALL A BUILD: pick that file (or one a friend sent you). Then PLAY IT.\n" +
                       "3. RESTORE NORMAL GAME puts the original files back. The launcher also offers this before you play online.",
                FontFamily = Look.Body, FontSize = 13, Foreground = Look.Dim, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 14, 0, 0),
            });
            dock.Children.Add(head);
            log = new TextBox
            {
                IsReadOnly = true, FontFamily = new FontFamily("Consolas"), FontSize = 12, Background = Look.Card, Foreground = Look.Text,
                BorderThickness = new Thickness(0), Padding = new Thickness(8), Margin = new Thickness(0, 14, 0, 0),
                VerticalScrollBarVisibility = ScrollBarVisibility.Auto, TextWrapping = TextWrapping.Wrap,
            };
            dock.Children.Add(log);
            Refresh();
        }

        void Refresh()
        {
            var b = HeroBuilder.Installed();
            state.Text = b == null
                ? "Your game: the normal game (era F). Online play works as usual."
                : string.Format("Your game: custom build “{0}” (starts from era {1}{2}). Play it offline; restore the normal game before playing online.",
                                b.Name, b.Base, string.IsNullOrEmpty(b.Author) ? "" : ", by " + b.Author);
            buttons.Children.Clear();
            AddButton("OPEN THE EDITOR", true, OpenEditor);
            AddButton("INSTALL A BUILD", false, InstallBuild);
            if (b != null)
            {
                AddButton("PLAY IT", true, () => main.PlayCustom());
                AddButton("RESTORE NORMAL GAME", false, RestoreClicked);
            }
        }

        void AddButton(string text, bool primary, Action action)
        {
            var btn = Look.MakeButton(text, primary);
            btn.Margin = new Thickness(0, 0, 8, 8);
            btn.Click += (s, e) => { if (busy) MessageBox.Show(this, "Please wait, the Hero Builder is still working.", "Hero Builder"); else action(); };
            buttons.Children.Add(btn);
        }

        void Log(string line)
        {
            Dispatcher.BeginInvoke(new Action(() => { log.AppendText(line + "\r\n"); log.ScrollToEnd(); }));
        }

        async Task<bool> RunTool(string tool, params string[] args)
        {
            busy = true; Cursor = System.Windows.Input.Cursors.Wait;
            var code = -1;
            try { code = await Task.Run(() => HeroBuilder.Run(tool, args, Log)); }
            catch (Exception ex) { Log("Error: " + ex.Message); }
            busy = false; Cursor = null;
            return code == 0;
        }

        async Task<bool> Backup()
        {
            Log("Checking your game files...");
            if (await RunTool("apply.py", "backup")) return true;
            MessageBox.Show(this, "Your game files couldn't be backed up, so nothing was changed. The messages in this window say why.", "Hero Builder");
            return false;
        }

        async void OpenEditor()
        {
            if (!HeroBuilder.EditorReady)
            {
                if (!await Backup()) return;
                Log("Preparing the editor from your game files. This takes about a minute the first time...");
                if (!await RunTool("catalog.py"))
                {
                    MessageBox.Show(this, "The editor couldn't be prepared. The messages in this window say why.", "Hero Builder");
                    return;
                }
                HeroBuilder.MarkEditorReady();
                Log("The editor is ready.");
            }
            Log("Opening the editor in your web browser.");
            Steam.Open(HeroBuilder.Editor);
        }

        async void InstallBuild()
        {
            var downloads = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Downloads");
            var dlg = new OpenFileDialog
            {
                Title = "Choose a Hero Builder build",
                Filter = "Hero Builder builds (*.uebuild.json)|*.uebuild.json|All files (*.*)|*.*",
                InitialDirectory = Directory.Exists(downloads) ? downloads : null,
            };
            if (dlg.ShowDialog(this) != true) return;
            if (Steam.GameRunning()) { MessageBox.Show(this, "Close Dota Underlords first, then try again.", "Hero Builder"); return; }
            if (!await Backup()) return;
            Log("Installing " + Path.GetFileName(dlg.FileName) + "...");
            var ok = await RunTool("apply.py", "install", dlg.FileName);
            Refresh();
            if (!ok)
            {
                MessageBox.Show(this, "The build couldn't be installed. The lines starting with ERROR in this window say why. Your game wasn't changed.", "Hero Builder");
                return;
            }
            if (MessageBox.Show(this, "Installed. Play it now?\n\nIn the game choose Play › Standard › Bot Match, with a normal difficulty (not Hardcore XP).",
                                "Hero Builder", MessageBoxButton.YesNo) == MessageBoxResult.Yes)
                main.PlayCustom();
        }

        async void RestoreClicked()
        {
            if (Steam.GameRunning()) { MessageBox.Show(this, "Close Dota Underlords first, then try again.", "Hero Builder"); return; }
            Log("Restoring the normal game...");
            var ok = await RunTool("apply.py", "restore");
            Refresh();
            MessageBox.Show(this, ok ? "The normal game is back. Online play works as usual."
                                     : "Restoring didn't work. In Steam, right-click Dota Underlords › Properties › Installed Files › Verify integrity of game files.",
                            "Hero Builder");
        }
    }

    // An in-game style popup: dims the launcher window and shows a framed panel with a title in the game's headline font.
    public class GameDialog : Window
    {
        public string Result;   // the label of the button pressed, or null (Esc)
        public readonly Border Panel;
        public static readonly Brush WarningBrush = new SolidColorBrush(Color.FromRgb(0xF0, 0x5A, 0x3C));

        public static string Ask(Window owner, string title, string text, Brush titleBrush, params string[] buttons)
        {
            var d = new GameDialog(owner, title, text, titleBrush, buttons);
            d.ShowDialog();
            return d.Result;
        }

        public GameDialog(Window owner, string title, string text, Brush titleBrush, string[] buttons)
        {
            WindowStyle = WindowStyle.None; AllowsTransparency = true; ResizeMode = ResizeMode.NoResize; ShowInTaskbar = false;
            Background = new SolidColorBrush(Color.FromArgb(0xB4, 0x05, 0x03, 0x08));
            Title = title;
            if (owner != null && owner.IsLoaded)
            {
                Owner = owner;
                WindowStartupLocation = WindowStartupLocation.Manual;
                if (owner.WindowState == WindowState.Maximized)
                {
                    var wa = SystemParameters.WorkArea;
                    Left = wa.Left; Top = wa.Top; Width = wa.Width; Height = wa.Height;
                }
                else { Left = owner.Left; Top = owner.Top; Width = owner.ActualWidth; Height = owner.ActualHeight; }
            }
            else { WindowStartupLocation = WindowStartupLocation.CenterScreen; Width = 760; Height = 560; }

            var stack = new StackPanel();
            stack.Children.Add(new TextBlock
            {
                Text = title.ToUpper(), FontFamily = Look.Headline, FontSize = 44, Foreground = titleBrush ?? Look.Gold,
                HorizontalAlignment = HorizontalAlignment.Center, TextAlignment = TextAlignment.Center, TextWrapping = TextWrapping.Wrap,
                Effect = new DropShadowEffect { BlurRadius = 10, ShadowDepth = 2, Opacity = 0.7 },
            });
            var accent = (titleBrush as SolidColorBrush) != null ? ((SolidColorBrush)titleBrush).Color : Color.FromRgb(0xE8, 0xC1, 0x5A);
            var fade = new LinearGradientBrush { StartPoint = new Point(0, 0), EndPoint = new Point(1, 0) };
            fade.GradientStops.Add(new GradientStop(Color.FromArgb(0, accent.R, accent.G, accent.B), 0));
            fade.GradientStops.Add(new GradientStop(accent, 0.5));
            fade.GradientStops.Add(new GradientStop(Color.FromArgb(0, accent.R, accent.G, accent.B), 1));
            stack.Children.Add(new Border { Height = 2, Background = fade, Margin = new Thickness(0, 6, 0, 18) });
            stack.Children.Add(new TextBlock
            {
                Text = text, FontFamily = Look.Body, FontSize = 15, Foreground = Look.Text, TextWrapping = TextWrapping.Wrap, LineHeight = 22,
            });
            var row = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Center, Margin = new Thickness(0, 24, 0, 0) };
            for (var i = 0; i < buttons.Length; i++)
            {
                var label = buttons[i];
                var b = Look.MakeButton(label, i == 0);
                b.Margin = new Thickness(6, 0, 6, 0);
                b.Click += (s, e) => { Result = label; Close(); };
                if (i == 0) b.IsDefault = true;
                row.Children.Add(b);
            }
            stack.Children.Add(row);

            var bg = new LinearGradientBrush(Color.FromRgb(0x2C, 0x23, 0x36), Color.FromRgb(0x15, 0x11, 0x1A), 90);
            Panel = new Border
            {
                Child = stack, Background = bg, BorderBrush = new SolidColorBrush(accent), BorderThickness = new Thickness(2),
                CornerRadius = new CornerRadius(6), Padding = new Thickness(34, 26, 34, 26), MaxWidth = 600,
                Margin = new Thickness(20), HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center,
                Effect = new DropShadowEffect { BlurRadius = 40, ShadowDepth = 0, Opacity = 0.9, Color = Colors.Black },
            };
            Content = new Grid { Children = { Panel } };
            KeyDown += (s, e) => { if (e.Key == System.Windows.Input.Key.Escape) { Result = null; Close(); } };
        }
    }

    public class MainWindow : Window
    {
        readonly List<EraCard> cards = new List<EraCard>();
        readonly TextBlock steamInfo, folderInfo;

        public const double CardSpace = 350;    // EraCard width 330 + margins

        public MainWindow()
        {
            Look.LoadGameFonts();
            Title = "Underlords Eras " + Updater.CurrentVersion;
            Background = Look.Bg;
            // no title bar: the window keeps its resize edges; the header drags it; CLOSE is in the footer
            WindowStyle = WindowStyle.None; ResizeMode = ResizeMode.CanResize;
            System.Windows.Shell.WindowChrome.SetWindowChrome(this, new System.Windows.Shell.WindowChrome
            {
                CaptionHeight = 0, ResizeBorderThickness = new Thickness(6), GlassFrameThickness = new Thickness(0),
                CornerRadius = new CornerRadius(0), UseAeroCaptionButtons = false,
            });
            // start wide enough for three columns of cards, and as tall as the cards need (up to the screen)
            var wa = SystemParameters.WorkArea;
            Width = Math.Min(3 * CardSpace + 20 + SystemParameters.VerticalScrollBarWidth + 4, wa.Width);
            MinWidth = 420; MinHeight = 400; MaxHeight = wa.Height;
            SizeToContent = SizeToContent.Height;
            WindowStartupLocation = WindowStartupLocation.Manual;
            Left = wa.Left + (wa.Width - Width) / 2; Top = wa.Top;
            ContentRendered += (s, e) =>
            {
                SizeToContent = SizeToContent.Manual; MaxHeight = double.PositiveInfinity;
                Left = wa.Left + (wa.Width - ActualWidth) / 2; Top = wa.Top + Math.Max(0, (wa.Height - ActualHeight) / 2);
            };

            var root = new Grid { ClipToBounds = true };
            var frame = new Border { BorderBrush = new SolidColorBrush(Color.FromRgb(0x3A, 0x31, 0x44)), BorderThickness = new Thickness(1) };
            var dock = new DockPanel();
            frame.Child = dock;
            root.Children.Add(frame);
            Content = root;

            var head = new StackPanel { Margin = new Thickness(20, 16, 20, 4), Background = Brushes.Transparent };
            head.MouseLeftButtonDown += (s, e) =>
            {
                if (e.ClickCount == 2) WindowState = WindowState == WindowState.Maximized ? WindowState.Normal : WindowState.Maximized;
                else if (e.ButtonState == System.Windows.Input.MouseButtonState.Pressed) { try { DragMove(); } catch { } }
            };
            DockPanel.SetDock(head, Dock.Top);
            head.Children.Add(new TextBlock { Text = "UNDERLORDS ERAS", FontFamily = Look.Headline, FontSize = 40, Foreground = Look.Gold });
            head.Children.Add(new TextBlock { Text = "Pick a moment in Dota Underlords history. Install it once, then press Play. Old eras play offline against bots.",
                                              FontFamily = Look.Body, FontSize = 14, Foreground = Look.Dim, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 0, 150, 0) });
            updateBar = new Border { Background = new SolidColorBrush(Color.FromRgb(0x3A, 0x31, 0x44)), CornerRadius = new CornerRadius(8),
                                     Padding = new Thickness(14, 8, 14, 8), Margin = new Thickness(0, 10, 150, 0), Visibility = Visibility.Collapsed };
            updateText = new TextBlock { FontFamily = Look.Body, FontSize = 14, Foreground = Look.Text, VerticalAlignment = VerticalAlignment.Center, TextWrapping = TextWrapping.Wrap };
            updateBar.Child = updateText;
            head.Children.Add(updateBar);
            dock.Children.Add(head);

            var foot = new DockPanel { Margin = new Thickness(20, 6, 20, 12), LastChildFill = false };
            DockPanel.SetDock(foot, Dock.Bottom);
            var left = new StackPanel { VerticalAlignment = VerticalAlignment.Center };
            steamInfo = new TextBlock { FontFamily = Look.Body, FontSize = 12.5, Foreground = Look.Dim, TextWrapping = TextWrapping.Wrap };
            folderInfo = new TextBlock { FontFamily = Look.Body, FontSize = 12.5, Foreground = Look.Dim, TextWrapping = TextWrapping.Wrap };
            left.Children.Add(steamInfo); left.Children.Add(folderInfo);
            var right = new WrapPanel { HorizontalAlignment = HorizontalAlignment.Right };
            heroButton = Look.MakeButton("HERO BUILDER", true); heroButton.Click += (s, e) => OpenHeroBuilder(); right.Children.Add(heroButton);
            lanButton = Look.MakeButton("LAN PLAY", true); lanButton.Click += (s, e) => OpenLan(); right.Children.Add(lanButton);
            advancedButton = Look.MakeButton("ADVANCED", false); advancedButton.Click += (s, e) => ToggleAdvanced(); right.Children.Add(advancedButton);
            var help = Look.MakeButton("HELP", false); help.Click += (s, e) => OpenHelp(); right.Children.Add(help);
            var folder = Look.MakeButton("INSTALL FOLDER", false); folder.Click += (s, e) => ChangeFolder(); right.Children.Add(folder);
            var upd = Look.MakeButton("CHECK FOR UPDATES", false); upd.Click += (s, e) => CheckForUpdates(false); right.Children.Add(upd);
            var close = Look.MakeButton("CLOSE", false);
            close.Background = new SolidColorBrush(Color.FromRgb(0xC6, 0x28, 0x28)); close.Foreground = Brushes.White; close.Margin = new Thickness(0);
            close.Click += (s, e) => Close();
            right.Children.Add(close);
            foreach (Button b in right.Children) b.Margin = new Thickness(8, 4, 0, 4);
            // status lines above, buttons below (right-aligned, wrapping): side by side, the buttons left the
            // status text no width in a narrow window and it wrapped letter by letter, crushing the cards
            var footGrid = new Grid();
            footGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            footGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            left.Margin = new Thickness(0, 0, 0, 2);
            Grid.SetRow(left, 0); Grid.SetRow(right, 1);
            footGrid.Children.Add(left); footGrid.Children.Add(right);
            foot.LastChildFill = true;
            foot.Children.Add(footGrid);
            dock.Children.Add(foot);

            var wrap = new WrapPanel { Margin = new Thickness(10), HorizontalAlignment = HorizontalAlignment.Center };
            foreach (var e in Eras.All) { var c = new EraCard(e, this); cards.Add(c); wrap.Children.Add(c); }
            dock.Children.Add(new ScrollViewer { Content = wrap, VerticalScrollBarVisibility = ScrollBarVisibility.Auto });

            root.Children.Add(MakeRibbon());

            UpdateFooter();
            var t = new System.Windows.Threading.DispatcherTimer { Interval = TimeSpan.FromSeconds(3) };
            t.Tick += (s, e) => UpdateFooter();
            t.Start();
            Updater.CleanUp();
            ContentRendered += (s, e) => CheckForUpdates(true);
            // a LAN host's patched server.dll left behind (launcher closed during the match): put it back
            ContentRendered += (s, e) =>
            {
                if (Lan.NeedsRestore && HeroBuilder.Available && !Steam.GameRunning()) Task.Run(() => Lan.Restore(null));
            };
            Closing += (s, e) =>
            {
                if (AnyBusy() && GameDialog.Ask(this, "Still downloading", "A download is still running. Stop it and close the launcher?", GameDialog.WarningBrush, "STOP AND CLOSE", "KEEP RUNNING") != "STOP AND CLOSE")
                    e.Cancel = true;
            };
        }

        public static bool AutoConfirmUpdate;   // --update-yes (testing)
        Button heroButton, advancedButton, lanButton;
        readonly Border updateBar;
        readonly TextBlock updateText;
        Border ribbon;
        ReleaseInfo pending;
        bool updating;

        // The pulsing "UPDATES AVAILABLE" ribbon across the top-right corner.
        FrameworkElement MakeRibbon()
        {
            var bg = new LinearGradientBrush { StartPoint = new Point(0, 0), EndPoint = new Point(0, 1) };
            bg.GradientStops.Add(new GradientStop(Color.FromRgb(0xF6, 0xD7, 0x7A), 0));
            bg.GradientStops.Add(new GradientStop(Color.FromRgb(0xE8, 0xB4, 0x3C), 0.55));
            bg.GradientStops.Add(new GradientStop(Color.FromRgb(0xB8, 0x80, 0x1E), 1));
            var glow = new DropShadowEffect { Color = Color.FromRgb(0xFF, 0xC8, 0x50), BlurRadius = 8, ShadowDepth = 0, Opacity = 0.95 };
            var scale = new ScaleTransform(1, 1);
            var tg = new TransformGroup();
            tg.Children.Add(scale);
            tg.Children.Add(new RotateTransform(45));
            ribbon = new Border
            {
                Width = 320, Height = 40, Background = bg, Cursor = System.Windows.Input.Cursors.Hand,
                BorderBrush = new SolidColorBrush(Color.FromArgb(0x90, 0x40, 0x28, 0x00)), BorderThickness = new Thickness(0, 2, 0, 2),
                HorizontalAlignment = HorizontalAlignment.Right, VerticalAlignment = VerticalAlignment.Top,
                // centre of the ribbon 78 px in from the corner, so the text sits across it
                Margin = new Thickness(0, 78 - 20, 78 - 160, 0),
                RenderTransformOrigin = new Point(0.5, 0.5), RenderTransform = tg, Effect = glow,
                ToolTip = "A new version of Underlords Eras is available. Click to update.",
                Visibility = Visibility.Collapsed,
                Child = new TextBlock
                {
                    Text = "UPDATES AVAILABLE", FontFamily = Look.Headline, FontSize = 16, Foreground = new SolidColorBrush(Color.FromRgb(0x24, 0x14, 0x00)),
                    HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center,
                },
            };
            var pulse = new System.Windows.Media.Animation.DoubleAnimation(6, 30, TimeSpan.FromSeconds(0.85))
            { AutoReverse = true, RepeatBehavior = System.Windows.Media.Animation.RepeatBehavior.Forever };
            glow.BeginAnimation(DropShadowEffect.BlurRadiusProperty, pulse);
            var grow = new System.Windows.Media.Animation.DoubleAnimation(1, 1.06, TimeSpan.FromSeconds(0.85))
            { AutoReverse = true, RepeatBehavior = System.Windows.Media.Animation.RepeatBehavior.Forever };
            scale.BeginAnimation(ScaleTransform.ScaleXProperty, grow);
            scale.BeginAnimation(ScaleTransform.ScaleYProperty, grow);
            ribbon.MouseLeftButtonUp += (s, e) => PromptUpdate();
            return ribbon;
        }

        public bool AnyBusy() { return updating || cards.Any(c => c.Busy); }

        // quiet = the automatic check at start: show the ribbon if there's an update, nothing else
        async void CheckForUpdates(bool quiet)
        {
            if (updating) return;
            ReleaseInfo r = null;
            string error = null;
            try { r = await Task.Run(() => Updater.Latest()); } catch (Exception ex) { error = ex.Message; }
            if (Updater.IsNewer(r))
            {
                pending = r;
                ribbon.Visibility = Visibility.Visible;
                if (AutoConfirmUpdate) DoUpdate();
                else if (!quiet) PromptUpdate();
                return;
            }
            if (quiet) return;
            if (error != null) GameDialog.Ask(this, "No connection", "Couldn't check for updates. Check your internet connection and try again.\n\n(" + error + ")", GameDialog.WarningBrush, "OK");
            else GameDialog.Ask(this, "Up to date", "You have the latest version of Underlords Eras (" + Updater.CurrentVersion + ").", null, "OK");
        }

        void PromptUpdate()
        {
            if (pending == null || updating) return;
            if (cards.Any(c => c.Busy)) { GameDialog.Ask(this, "Please wait", "An era is still downloading. Update when it has finished.", null, "OK"); return; }
            var notes = (pending.Notes ?? "").Trim();
            if (notes.Length > 600) notes = notes.Substring(0, 600) + "...";
            var text = "Version " + pending.Version + " of Underlords Eras is available. You have " + Updater.CurrentVersion + "."
                       + (notes.Length > 0 ? "\n\nWhat's new:\n" + notes : "")
                       + "\n\nThe launcher downloads it and restarts by itself. Your installed eras and settings stay as they are.";
            if (GameDialog.Ask(this, "Update available", text, null, "INSTALL UPDATE", "LATER") == "INSTALL UPDATE") DoUpdate();
        }

        async void DoUpdate()
        {
            if (pending == null) return;
            updating = true;
            ribbon.Visibility = Visibility.Collapsed;
            updateBar.Visibility = Visibility.Visible;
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
                updateBar.Visibility = Visibility.Collapsed;
                ribbon.Visibility = Visibility.Visible;
                GameDialog.Ask(this, "Update failed", "The update didn't work: " + error + "\n\nNothing was changed. Try again later from the ribbon.", GameDialog.WarningBrush, "OK");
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
            var on = HeroBuilder.Enabled && HeroBuilder.Available;
            heroButton.Visibility = on ? Visibility.Visible : Visibility.Collapsed;
            lanButton.Visibility = on ? Visibility.Visible : Visibility.Collapsed;
            advancedButton.Visibility = HeroBuilder.Available ? Visibility.Visible : Visibility.Collapsed;
            advancedButton.Content = on ? "ADVANCED: ON" : "ADVANCED";
            var cb = on ? HeroBuilder.Installed() : null;
            if (cb != null) folderInfo.Text += "    Custom build installed: \u201c" + cb.Name + "\u201d (offline only)";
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
            // a LAN host's patch left on this era's copy would leave empty friend seats in a solo bot match
            if (Lan.NeedsRestore && HeroBuilder.Available)
            {
                Cursor = System.Windows.Input.Cursors.Wait;
                Lan.Restore(null);
                Cursor = null;
            }
            var exe = Builds.ExeOf(e);
            try
            {
                Process.Start(new ProcessStartInfo(exe, "-dac_offline -consolelog") { WorkingDirectory = Path.GetDirectoryName(exe), UseShellExecute = false });
            }
            catch (Exception ex) { MessageBox.Show(this, "Couldn't start the game: " + ex.Message, "Underlords Eras"); }
        }

        public async void PlayFinal()
        {
            if (!ReadyToPlay()) return;
            if (Lan.NeedsRestore && HeroBuilder.Available)
            {
                Cursor = System.Windows.Input.Cursors.Wait;
                var lanOut = new StringBuilder();
                var lanCode = await Task.Run(() => Lan.Restore(l => { lock (lanOut) lanOut.AppendLine(l); }));
                Cursor = null;
                if (lanCode != 0) { MessageBox.Show(this, "Your game still has the LAN host change and it couldn't be undone, so the game wasn't started:\n\n" + lanOut + "\nIn Steam, verify the game files instead.", "Underlords Eras"); return; }
            }
            var cb = HeroBuilder.Installed();
            if (cb != null)
            {
                var r = MessageBox.Show(this, "Your game has the custom build \u201c" + cb.Name + "\u201d installed. It's for offline play only.\n\n" +
                    "Yes: restore the normal game, then play (online works).\nNo: play the custom build offline.\nCancel: do nothing.",
                    "Underlords Eras", MessageBoxButton.YesNoCancel, MessageBoxImage.Question);
                if (r == MessageBoxResult.Cancel) return;
                if (r == MessageBoxResult.No) { PlayCustom(); return; }
                if (!HeroBuilder.Available) { MessageBox.Show(this, "The Hero Builder files are missing from the launcher folder, so the normal game can't be restored here. In Steam, verify the game files instead.", "Underlords Eras"); return; }
                Cursor = System.Windows.Input.Cursors.Wait;
                var output = new StringBuilder();
                var code = await Task.Run(() => HeroBuilder.Run("apply.py", new[] { "restore" }, l => { lock (output) output.AppendLine(l); }));
                Cursor = null;
                UpdateFooter();
                if (code != 0) { MessageBox.Show(this, "The normal game couldn't be restored, so it wasn't started:\n\n" + output + "\nIn Steam, verify the game files instead.", "Underlords Eras"); return; }
            }
            Steam.Open("steam://rungameid/1046930");
        }

        // Starts the player's own (modded) Underlords offline.
        public void PlayCustom()
        {
            if (!ReadyToPlay()) return;
            try { Process.Start(new ProcessStartInfo(Path.Combine(Steam.SteamPath(), "steam.exe"), "-applaunch " + Eras.App + " -dac_offline") { UseShellExecute = false }); }
            catch (Exception ex) { MessageBox.Show(this, "Couldn't start the game: " + ex.Message, "Underlords Eras"); }
        }

        void ToggleAdvanced()
        {
            if (!HeroBuilder.Enabled)
            {
                if (GameDialog.Ask(this, "Warning", HeroBuilder.Warning, GameDialog.WarningBrush, "TURN ON", "CANCEL") != "TURN ON") return;
                HeroBuilder.Enabled = true;
            }
            else
            {
                if (HeroBuilder.Installed() != null) { GameDialog.Ask(this, "Custom build installed", "A custom build is still installed. Open the Hero Builder and press RESTORE NORMAL GAME first, then turn advanced features off.", null, "OK"); return; }
                if (GameDialog.Ask(this, "Advanced features", "Turn advanced features off? The Hero Builder button goes away; you can turn it on again any time.", null, "TURN OFF", "CANCEL") != "TURN OFF") return;
                HeroBuilder.Enabled = false;
            }
            UpdateFooter();
        }

        public void OpenLan(bool hostNow = false)
        {
            if (Steam.UnderlordsInstall() == null) { MessageBox.Show(this, "Dota Underlords needs to be installed in Steam first (it's free).", "Underlords Eras"); return; }
            if (!Lan.Warned)
            {
                if (GameDialog.Ask(this, "LAN Play", Lan.Warning, GameDialog.WarningBrush, "CONTINUE", "CANCEL") != "CONTINUE") return;
                Lan.Warned = true;
            }
            var lw = new LanWindow(this);
            if (hostNow) lw.ContentRendered += (s, e) => lw.HostNow();
            lw.ShowDialog();
            UpdateFooter();
        }

        public void OpenHeroBuilder()
        {
            if (Steam.UnderlordsInstall() == null) { MessageBox.Show(this, "Dota Underlords needs to be installed in Steam first (it's free).", "Underlords Eras"); return; }
            new HeroBuilderWindow(this).ShowDialog();
            UpdateFooter();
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
            if (args.Length >= 2 && args[0] == "--hb")
            {
                var logPath = Path.Combine(Settings.Dir, "hb-test.log");
                Directory.CreateDirectory(Settings.Dir);
                var sb = new StringBuilder();
                int code;
                try { code = HeroBuilder.Run(args[1], args.Skip(2).ToArray(), l => { lock (sb) sb.AppendLine(l); }); }
                catch (Exception ex) { sb.AppendLine("launcher error: " + ex.Message); code = -1; }
                sb.AppendLine("exit " + code);
                File.WriteAllText(logPath, sb.ToString());
                return;
            }
            var w = new MainWindow();
            // --install <era id>: press INSTALL on that era once the window is up (testing)
            if (args.Length == 2 && args[0] == "--install")
            {
                var id = args[1];
                w.ContentRendered += (s, e) => { var c = w.Card(id); if (c != null) c.StartInstall(); };
            }
            // --herobuilder: open the Hero Builder window once the main window is up (testing)
            if (args.Length == 1 && args[0] == "--herobuilder") w.ContentRendered += (s, e) => w.OpenHeroBuilder();
            // --lan: open the LAN Play window once the main window is up (testing)
            if (args.Length == 1 && args[0] == "--lan") w.ContentRendered += (s, e) => w.OpenLan();
            // --lan host: open it and press HOST (lobby test; the game starts only on START)
            if (args.Length == 2 && args[0] == "--lan" && args[1] == "host") w.ContentRendered += (s, e) => w.OpenLan(true);
            // --signin: show the QR sign-in window even if a sign-in is remembered (testing)
            if (args.Length == 1 && args[0] == "--signin")
                w.ContentRendered += (s, e) => new SignInWindow(w).ShowDialog();
            // --snapshot <file.png> [warning|update]: save a picture of the window (or of a popup) after 4 s and exit (docs, testing)
            if (args.Length >= 2 && args[0] == "--snapshot")
            {
                var file = args[1];
                var which = args.Length >= 3 ? args[2] : null;
                w.ContentRendered += (s, e) =>
                {
                    var timer = new System.Windows.Threading.DispatcherTimer { Interval = TimeSpan.FromSeconds(4) };
                    timer.Tick += (s2, e2) =>
                    {
                        timer.Stop();
                        FrameworkElement el = (FrameworkElement)w.Content;
                        if (which == "lan")
                        {
                            var lw = new LanWindow(w);
                            lw.Show();
                            lw.UpdateLayout();
                            el = (FrameworkElement)lw.Content;
                        }
                        else if (which == "lanwarning")
                        {
                            var d = new GameDialog(w, "LAN Play", Lan.Warning, GameDialog.WarningBrush, new[] { "CONTINUE", "CANCEL" });
                            d.Show();
                            d.UpdateLayout();
                            el = (FrameworkElement)d.Content;
                        }
                        else if (which != null)
                        {
                            var d = which == "warning"
                                ? new GameDialog(w, "Warning", HeroBuilder.Warning, GameDialog.WarningBrush, new[] { "TURN ON", "CANCEL" })
                                : new GameDialog(w, "Update available", "Version 1.3.0 of Underlords Eras is available. You have " + Updater.CurrentVersion + ".\n\nWhat's new:\nExample release notes.\n\nThe launcher downloads it and restarts by itself. Your installed eras and settings stay as they are.", null, new[] { "INSTALL UPDATE", "LATER" });
                            d.Show();
                            d.UpdateLayout();
                            el = (FrameworkElement)d.Content;
                        }
                        w.Dispatcher.BeginInvoke(new Action(() =>
                        {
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
                    };
                    timer.Start();
                };
            }
            app.Run(w);
        }
    }
}
