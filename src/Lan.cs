// Underlords Eras: LAN play (advanced features).
//
// How it works (details: docs\lan.md):
//  * The host's game runs its own small server (as every offline game does). The launcher starts it with
//    `+map "<empty>"`, which opens it to the network on UDP 27015, and patches server.dll
//    (tools\lan_patch.py) so the match has one open human seat per friend instead of a bot.
//  * Friends' games stay unchanged. They connect the game's own network layer to the host with the
//    console command `dac_connect <host IP>`, which Valve's online client also uses.
//  * The launcher drives both games through VConsole (the game's remote console, TCP 29000 on this PC
//    only) and coordinates the PCs with a small lobby: UDP/TCP port 27099 on the local network.
// C# 5 (Windows' own csc.exe): no string interpolation, no ?. operator.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace UnderlordsEras
{
    // ------------------------------------------------------------------ VConsole (the game's remote console)
    // Packets: 4-byte type, 4-byte version (0x00D30000 in this game), 2-byte total length (big-endian),
    // 2-byte handle, payload. CMND payload = command + NUL. PRNT payload = 28-byte header + text + NUL.
    public class VCon : IDisposable
    {
        readonly TcpClient tcp;
        readonly NetworkStream ns;
        readonly object writeLock = new object();
        public event Action<string> Line;
        public bool Connected { get { return tcp.Connected; } }

        VCon(TcpClient t)
        {
            tcp = t; ns = t.GetStream();
            var th = new Thread(ReadLoop) { IsBackground = true, Name = "VCon" };
            th.Start();
        }

        public static VCon TryConnect(int port)
        {
            try
            {
                var t = new TcpClient();
                var ar = t.BeginConnect(IPAddress.Loopback, port, null, null);
                if (!ar.AsyncWaitHandle.WaitOne(1500) || !t.Connected) { t.Close(); return null; }
                t.EndConnect(ar);
                return new VCon(t);
            }
            catch { return null; }
        }

        bool ReadExact(byte[] buf, int n)
        {
            var got = 0;
            while (got < n)
            {
                var r = ns.Read(buf, got, n - got);
                if (r <= 0) return false;
                got += r;
            }
            return true;
        }

        void ReadLoop()
        {
            var hdr = new byte[12];
            try
            {
                while (true)
                {
                    if (!ReadExact(hdr, 12)) break;
                    var len = (hdr[8] << 8) | hdr[9];
                    if (len < 12) break;
                    var payload = new byte[len - 12];
                    if (!ReadExact(payload, payload.Length)) break;
                    if (hdr[0] == 'P' && hdr[1] == 'R' && hdr[2] == 'N' && hdr[3] == 'T' && payload.Length > 28)
                    {
                        var end = Array.IndexOf(payload, (byte)0, 28);
                        if (end < 0) end = payload.Length;
                        var text = Encoding.UTF8.GetString(payload, 28, end - 28);
                        var h = Line;
                        if (h != null) foreach (var l in text.Split('\n')) if (l.Trim().Length > 0) h(l.TrimEnd('\r'));
                    }
                }
            }
            catch { }
        }

        public void Send(string command)
        {
            var body = Encoding.UTF8.GetBytes(command + "\0");
            var len = 12 + body.Length;
            var pkt = new byte[len];
            pkt[0] = (byte)'C'; pkt[1] = (byte)'M'; pkt[2] = (byte)'N'; pkt[3] = (byte)'D';
            pkt[4] = 0x00; pkt[5] = 0xD3; pkt[6] = 0; pkt[7] = 0;
            pkt[8] = (byte)(len >> 8); pkt[9] = (byte)(len & 0xFF);
            Buffer.BlockCopy(body, 0, pkt, 12, body.Length);
            lock (writeLock) ns.Write(pkt, 0, pkt.Length);
        }

        public void Dispose() { try { tcp.Close(); } catch { } }
    }

    // ------------------------------------------------------------------ shared LAN helpers
    public static class Lan
    {
        public const int VConPort = 29000;      // this PC only
        public const int LobbyPort = 27099;     // launcher <-> launcher, local network
        public const int GamePort = 27015;      // the host's game server
        public const string PatchTool = "lan_patch.py";

        // The name this player shows in the match (LAN window box; default: Steam name, else PC name).
        public static string MyName
        {
            get
            {
                var n = Settings.Get("LanName", null);
                if (string.IsNullOrWhiteSpace(n)) n = Steam.PersonaName();
                if (string.IsNullOrWhiteSpace(n)) n = Environment.MachineName;
                return Clean(n);
            }
            set { Settings.Set("LanName", Clean(value)); }
        }

        // Names travel in '|'-separated lines and go into the game (max 59 bytes there).
        public static string Clean(string s)
        {
            s = (s ?? "").Replace("|", "/").Replace("\r", " ").Replace("\n", " ").Replace("\"", "'").Trim();
            while (Encoding.UTF8.GetByteCount(s) > 59) s = s.Substring(0, s.Length - 1);
            return s;
        }

        // Remembered while the host's server.dll is patched, so a launcher closed mid-game still puts it back later.
        public static bool Patched
        {
            get { return Settings.Get("LanPatched", "0") == "1"; }
            set { Settings.Set("LanPatched", value ? "1" : "0"); }
        }

        public static bool Warned
        {
            get { return Settings.Get("LanWarned", "0") == "1"; }
            set { Settings.Set("LanWarned", value ? "1" : "0"); }
        }

        // Puts the original server.dll back (the game must be closed). Returns the tool's exit code.
        public static int Restore(Action<string> onLine)
        {
            var code = HeroBuilder.RunInTools(PatchTool, new[] { "restore" }, onLine);
            if (code == 0) Patched = false;
            return code;
        }

        public static string BuildLabel()
        {
            var cb = HeroBuilder.Installed();
            return cb == null ? "normal game (era F)" : "custom build “" + cb.Name + "”";
        }

        // This PC's IPv4 addresses on the local network.
        public static List<string> MyAddresses()
        {
            var res = new List<string>();
            try
            {
                foreach (var ni in NetworkInterface.GetAllNetworkInterfaces())
                {
                    if (ni.OperationalStatus != OperationalStatus.Up || ni.NetworkInterfaceType == NetworkInterfaceType.Loopback) continue;
                    foreach (var ua in ni.GetIPProperties().UnicastAddresses)
                        if (ua.Address.AddressFamily == AddressFamily.InterNetwork && !IPAddress.IsLoopback(ua.Address))
                        {
                            var s = ua.Address.ToString();
                            if (!s.StartsWith("169.254.")) res.Add(s);
                        }
                }
            }
            catch { }
            return res;
        }

        // Starts the final game through Steam, offline, with VConsole on.
        public static void LaunchGame(string extra)
        {
            var args = "-applaunch " + Eras.App + " -dac_offline -vconsole -vconport " + VConPort + " " + extra;
            Process.Start(new ProcessStartInfo(Path.Combine(Steam.SteamPath(), "steam.exe"), args) { UseShellExecute = false });
        }

        // Waits for the game's VConsole (up to `seconds`).
        public static VCon WaitForVCon(int seconds, CancellationToken ct)
        {
            var until = DateTime.UtcNow.AddSeconds(seconds);
            while (DateTime.UtcNow < until && !ct.IsCancellationRequested)
            {
                var v = VCon.TryConnect(VConPort);
                if (v != null) return v;
                Thread.Sleep(1000);
            }
            return null;
        }

        // Lobby discovery: broadcast "UELAN?" and collect "UELAN!|name|build|seats|joined" replies.
        public class HostInfo { public string Address, Name, Build; public int Seats, Joined; public override string ToString() { return Name + "  (" + Address + ")  " + Build; } }

        public static List<HostInfo> Discover(int ms)
        {
            var res = new List<HostInfo>();
            try
            {
                using (var u = new UdpClient(0))
                {
                    u.EnableBroadcast = true;
                    var q = Encoding.ASCII.GetBytes("UELAN?");
                    u.Send(q, q.Length, new IPEndPoint(IPAddress.Broadcast, LobbyPort));
                    var until = DateTime.UtcNow.AddMilliseconds(ms);
                    while (DateTime.UtcNow < until)
                    {
                        u.Client.ReceiveTimeout = Math.Max(50, (int)(until - DateTime.UtcNow).TotalMilliseconds);
                        IPEndPoint from = null;
                        byte[] data;
                        try { data = u.Receive(ref from); } catch (SocketException) { break; }
                        var p = Encoding.UTF8.GetString(data).Split('|');
                        if (p.Length < 5 || p[0] != "UELAN!") continue;
                        var addr = from.Address.ToString();
                        if (res.Any(h => h.Address == addr)) continue;
                        int seats, joined;
                        int.TryParse(p[3], out seats); int.TryParse(p[4], out joined);
                        res.Add(new HostInfo { Address = addr, Name = p[1], Build = p[2], Seats = seats, Joined = joined });
                    }
                }
            }
            catch { }
            return res;
        }

        public const string Warning =
            "LAN play lets friends on the same network play one match together, with bots in the other seats.\n\n" +
            "• The host's game files are changed for the match (server.dll, client.dll) and put back when the host's game closes. " +
            "Friends' games are not changed.\n" +
            "• It runs everyone's game offline (no Valve servers), and it's for the final game (era F) only. " +
            "Everyone needs the same game: the normal game, or the same Hero Builder build.\n" +
            "• Valve's Steam Subscriber Agreement may not allow hosting network play yourself, so you use it at your own risk.\n" +
            "• Windows may ask to allow Underlords Eras and Dota Underlords on private networks: allow it.";
    }

    // ------------------------------------------------------------------ the host's lobby (launcher side)
    // TCP lines:  joiner -> host  HELLO name|build|version      READY
    //             host -> joiner  WELCOME name|build  |  NO reason  |  LAUNCH  |  GO  |  BYE
    public class LanLobby : IDisposable
    {
        public class Guest { public TcpClient Tcp; public StreamWriter W; public string Name, Address, Build; public uint Account; public bool Ready; }

        readonly TcpListener tcp;
        readonly UdpClient udp;
        public readonly List<Guest> Guests = new List<Guest>();
        public event Action Changed;
        public event Action<string> Log;
        public bool Started;     // the host pressed START: no new guests
        public int Seats { get { lock (Guests) return Guests.Count; } }
        volatile bool closed;

        public LanLobby()
        {
            tcp = new TcpListener(IPAddress.Any, Lan.LobbyPort);
            tcp.Start();
            udp = new UdpClient(new IPEndPoint(IPAddress.Any, Lan.LobbyPort)) { EnableBroadcast = true };
            new Thread(AcceptLoop) { IsBackground = true }.Start();
            new Thread(UdpLoop) { IsBackground = true }.Start();
        }

        void Say(string s) { var h = Log; if (h != null) h(s); }
        void Fire() { var h = Changed; if (h != null) h(); }

        void UdpLoop()
        {
            while (!closed)
            {
                try
                {
                    IPEndPoint from = null;
                    var data = udp.Receive(ref from);
                    if (Encoding.ASCII.GetString(data) != "UELAN?" || Started) continue;
                    var reply = Encoding.UTF8.GetBytes("UELAN!|" + Lan.MyName + "|" + Lan.BuildLabel().Replace("|", "/") + "|7|" + Seats);
                    udp.Send(reply, reply.Length, from);
                }
                catch { if (closed) return; }
            }
        }

        void AcceptLoop()
        {
            while (!closed)
            {
                TcpClient c;
                try { c = tcp.AcceptTcpClient(); } catch { return; }
                new Thread(() => Serve(c)) { IsBackground = true }.Start();
            }
        }

        void Serve(TcpClient c)
        {
            Guest g = null;
            try
            {
                var s = c.GetStream();
                var r = new StreamReader(s, new UTF8Encoding(false));
                var w = new StreamWriter(s, new UTF8Encoding(false)) { AutoFlush = true, NewLine = "\n" };
                var hello = r.ReadLine();
                if (hello == null || !hello.StartsWith("HELLO ")) { c.Close(); return; }
                var p = hello.Substring(6).Split('|');
                var build = p.Length > 1 ? p[1] : "?";
                if (Started) { w.WriteLine("NO The match has already started."); c.Close(); return; }
                if (build != Lan.BuildLabel().Replace("|", "/"))
                {
                    w.WriteLine("NO The host plays the " + Lan.BuildLabel() + "; you have the " + build + ". Everyone needs the same.");
                    Say(p[0] + " tried to join with a different game (" + build + ").");
                    c.Close(); return;
                }
                lock (Guests)
                {
                    if (Guests.Count >= 7) { w.WriteLine("NO The match is full."); c.Close(); return; }
                    uint acct = 0;
                    if (p.Length > 3) uint.TryParse(p[3], out acct);
                    g = new Guest { Tcp = c, W = w, Name = Lan.Clean(p[0]), Build = build, Account = acct, Address = ((IPEndPoint)c.Client.RemoteEndPoint).Address.ToString() };
                    Guests.Add(g);
                }
                w.WriteLine("WELCOME " + Lan.MyName + "|" + Lan.BuildLabel());
                Say(g.Name + " (" + g.Address + ") joined the lobby.");
                Fire();
                string line;
                while ((line = r.ReadLine()) != null)
                {
                    if (line == "READY") { g.Ready = true; Say(g.Name + "'s game is ready."); Fire(); }
                }
            }
            catch { }
            if (g != null)
            {
                lock (Guests) Guests.Remove(g);
                if (!closed) { Say(g.Name + " left."); Fire(); }
            }
            try { c.Close(); } catch { }
        }

        public void SendAll(string msg)
        {
            lock (Guests) foreach (var g in Guests) { try { g.W.WriteLine(msg); } catch { } }
        }

        public bool AllReady { get { lock (Guests) return Guests.Count > 0 && Guests.All(g => g.Ready); } }

        public void Dispose()
        {
            closed = true;
            SendAll("BYE");
            try { tcp.Stop(); } catch { }
            try { udp.Close(); } catch { }
            lock (Guests) foreach (var g in Guests) { try { g.Tcp.Close(); } catch { } }
        }
    }

    // ------------------------------------------------------------------ the LAN window
    public class LanWindow : Window
    {
        readonly MainWindow main;
        readonly TextBlock state;
        readonly TextBox log;
        readonly StackPanel hostPanel, joinPanel;
        readonly ListBox hostList;
        readonly TextBox addressBox;
        TextBox nameBox;

        void SaveName()
        {
            var n = Lan.Clean(nameBox.Text);
            if (n.Length == 0) { Settings.Set("LanName", ""); nameBox.Text = Lan.MyName; return; }
            Lan.MyName = n;
            nameBox.Text = n;
        }
        readonly Button hostButton, startButton, findButton, joinButton, leaveButton;
        LanLobby lobby;
        CancellationTokenSource cts;
        VCon vcon;
        bool hosting, joining, patched;

        public LanWindow(MainWindow main)
        {
            this.main = main; Owner = main;
            Title = "LAN Play"; Width = 820; Height = 720; MinWidth = 520; MinHeight = 480;
            Background = Look.Bg; WindowStartupLocation = WindowStartupLocation.CenterOwner;
            var dock = new DockPanel { Margin = new Thickness(22, 18, 22, 18) };
            Content = dock;
            var head = new StackPanel();
            DockPanel.SetDock(head, Dock.Top);
            head.Children.Add(new TextBlock { Text = "LAN PLAY", FontFamily = Look.Headline, FontSize = 36, Foreground = Look.Gold });
            head.Children.Add(new TextBlock
            {
                Text = "Play one match with friends on the same network. One PC hosts; the others join. Empty seats get bots. Final game (era F) only.",
                FontFamily = Look.Body, FontSize = 14, Foreground = Look.Dim, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 2, 0, 12),
            });
            state = new TextBlock { FontFamily = Look.Body, FontSize = 15, Foreground = Look.Text, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 0, 0, 12) };
            head.Children.Add(state);
            var nameRow = new DockPanel { Margin = new Thickness(0, 0, 0, 14) };
            nameRow.Children.Add(new TextBlock { Text = "YOUR NAME IN THE MATCH", FontFamily = Look.Headline, FontSize = 16, Foreground = Look.Gold, VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 12, 0) });
            nameBox = new TextBox
            {
                Text = Lan.MyName, MaxLength = 32, FontFamily = Look.Body, FontSize = 15, Padding = new Thickness(6, 4, 6, 4), MinWidth = 240,
                Background = Look.Card, Foreground = Look.Text, BorderThickness = new Thickness(1), BorderBrush = new SolidColorBrush(Color.FromRgb(0x3A, 0x31, 0x44)),
                HorizontalAlignment = HorizontalAlignment.Left, ToolTip = "Everyone in the match sees this name. It starts as your Steam name.",
            };
            nameBox.LostFocus += (s, e) => SaveName();
            nameRow.Children.Add(nameBox);
            head.Children.Add(nameRow);

            var cols = new Grid();
            cols.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            cols.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(18) });
            cols.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });

            hostPanel = Section("HOST", "Your PC runs the match. Press HOST, wait for your friends to join, then START.");
            var hb = new WrapPanel();
            hostButton = Look.MakeButton("HOST", true); hostButton.Click += (s, e) => HostClicked(); hb.Children.Add(hostButton);
            startButton = Look.MakeButton("START", true); startButton.Click += (s, e) => StartClicked(); startButton.Visibility = Visibility.Collapsed; hb.Children.Add(startButton);
            hostPanel.Children.Add(hb);
            cols.Children.Add(Boxed(hostPanel, 0));

            joinPanel = Section("JOIN", "Find a friend's game on your network (or type the host's address), then JOIN.");
            hostList = new ListBox { Height = 92, Background = Look.Card, Foreground = Look.Text, BorderThickness = new Thickness(0), FontFamily = Look.Body, FontSize = 14, Margin = new Thickness(0, 0, 0, 8) };
            hostList.SelectionChanged += (s, e) => { var h = hostList.SelectedItem as Lan.HostInfo; if (h != null) addressBox.Text = h.Address; };
            joinPanel.Children.Add(hostList);
            addressBox = new TextBox { FontFamily = Look.Body, FontSize = 15, Padding = new Thickness(6, 4, 6, 4), Margin = new Thickness(0, 0, 0, 8), Background = Look.Card, Foreground = Look.Text, BorderThickness = new Thickness(1), BorderBrush = new SolidColorBrush(Color.FromRgb(0x3A, 0x31, 0x44)) };
            joinPanel.Children.Add(addressBox);
            var jb = new WrapPanel();
            findButton = Look.MakeButton("FIND GAMES", false); findButton.Click += (s, e) => FindClicked(); jb.Children.Add(findButton);
            joinButton = Look.MakeButton("JOIN", true); joinButton.Click += (s, e) => JoinClicked(); jb.Children.Add(joinButton);
            joinPanel.Children.Add(jb);
            cols.Children.Add(Boxed(joinPanel, 2));
            head.Children.Add(cols);

            leaveButton = Look.MakeButton("STOP", false);
            leaveButton.Margin = new Thickness(0, 12, 0, 0); leaveButton.HorizontalAlignment = HorizontalAlignment.Left;
            leaveButton.Click += (s, e) => StopClicked();
            leaveButton.Visibility = Visibility.Collapsed;
            head.Children.Add(leaveButton);
            dock.Children.Add(head);

            log = new TextBox
            {
                IsReadOnly = true, FontFamily = new FontFamily("Consolas"), FontSize = 12, Background = Look.Card, Foreground = Look.Text,
                BorderThickness = new Thickness(0), Padding = new Thickness(8), Margin = new Thickness(0, 14, 0, 0),
                VerticalScrollBarVisibility = ScrollBarVisibility.Auto, TextWrapping = TextWrapping.Wrap,
            };
            dock.Children.Add(log);
            Closing += (s, e) =>
            {
                if ((hosting || joining) && GameDialog.Ask(this, "Leave LAN play?", "Closing this window stops LAN play. A game that's running keeps running, but friends can't join any more.", null, "STOP AND CLOSE", "STAY") != "STOP AND CLOSE")
                { e.Cancel = true; return; }
                StopAll(false);
            };
            Refresh();
            var ips = Lan.MyAddresses();
            Log("You: " + Lan.MyName + ".  This PC: " + Environment.MachineName + (ips.Count > 0 ? "  (" + string.Join(", ", ips.ToArray()) + ")" : "") + ".  Game: " + Lan.BuildLabel() + ".");
            FindClicked();
        }

        static Border Boxed(StackPanel p, int column)
        {
            var b = new Border { Child = p, Background = new SolidColorBrush(Color.FromRgb(0x1E, 0x19, 0x25)), CornerRadius = new CornerRadius(6), Padding = new Thickness(16, 12, 16, 14) };
            Grid.SetColumn(b, column);
            return b;
        }

        // dimmed instead of WPF's pale disabled look
        static void Enable(Button b, bool on) { b.IsHitTestVisible = on; b.Focusable = on; b.Opacity = on ? 1 : 0.4; }

        // test: --lan host
        public void HostNow() { HostClicked(); }

        StackPanel Section(string title, string text)
        {
            var p = new StackPanel();
            p.Children.Add(new TextBlock { Text = title, FontFamily = Look.Headline, FontSize = 24, Foreground = Look.Gold });
            p.Children.Add(new TextBlock { Text = text, FontFamily = Look.Body, FontSize = 13, Foreground = Look.Dim, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 2, 0, 10) });
            return p;
        }

        void Log(string line)
        {
            Dispatcher.BeginInvoke(new Action(() => { log.AppendText(DateTime.Now.ToString("HH:mm:ss") + "  " + line + "\r\n"); log.ScrollToEnd(); }));
        }

        void SetState(string text) { Dispatcher.BeginInvoke(new Action(() => state.Text = text)); }

        void Refresh()
        {
            Dispatcher.BeginInvoke(new Action(() =>
            {
                var busy = hosting || joining;
                nameBox.IsReadOnly = busy; nameBox.Opacity = busy ? 0.6 : 1;
                hostButton.Visibility = hosting ? Visibility.Collapsed : Visibility.Visible;
                Enable(hostButton, !busy);
                Enable(joinButton, !busy); Enable(findButton, !busy);
                leaveButton.Visibility = busy ? Visibility.Visible : Visibility.Collapsed;
                var n = lobby == null ? 0 : lobby.Seats;
                startButton.Visibility = hosting && lobby != null && !lobby.Started ? Visibility.Visible : Visibility.Collapsed;
                Enable(startButton, n > 0);
                if (!busy) state.Text = "Not playing. Host a game or join one.";
                else if (hosting && lobby != null && !lobby.Started)
                {
                    var names = new List<string>();
                    lock (lobby.Guests) names = lobby.Guests.Select(g => g.Name).ToList();
                    state.Text = "Hosting. Friends in the lobby: " + n + (n > 0 ? " (" + string.Join(", ", names.ToArray()) + ")" : "") +
                                 ". Press START when everyone has joined (up to 7).";
                }
            }));
        }

        // ---------------------------------------------------------------- host
        bool CommonChecks()
        {
            if (Steam.GameRunning()) { GameDialog.Ask(this, "Close the game", "Dota Underlords is running. Close it first; the launcher starts it for LAN play.", null, "OK"); return false; }
            if (Steam.SteamPath() == null || !Steam.IsRunning()) { GameDialog.Ask(this, "Steam", "Start Steam and sign in first.", null, "OK"); return false; }
            if (Steam.UnderlordsInstall() == null) { GameDialog.Ask(this, "Dota Underlords", "Dota Underlords needs to be installed in Steam (it's free).", null, "OK"); return false; }
            return true;
        }

        void HostClicked()
        {
            SaveName();
            if (!CommonChecks()) return;
            try { lobby = new LanLobby(); }
            catch (Exception ex) { GameDialog.Ask(this, "Can't host", "The lobby couldn't start (port " + Lan.LobbyPort + " is in use?): " + ex.Message, GameDialog.WarningBrush, "OK"); return; }
            lobby.Log += Log;
            lobby.Changed += Refresh;
            hosting = true;
            Log("Hosting. Friends can find this PC with FIND GAMES, or join " + string.Join(" or ", Lan.MyAddresses().ToArray()) + ".");
            Refresh();
        }

        async void StartClicked()
        {
            if (lobby == null || lobby.Seats == 0) return;
            if (Steam.GameRunning()) { GameDialog.Ask(this, "Close the game", "Close Dota Underlords first.", null, "OK"); return; }
            lobby.Started = true;
            var seats = lobby.Seats;
            Refresh();
            SetState("Preparing your game for " + seats + " friend" + (seats == 1 ? "" : "s") + "...");
            var output = new StringBuilder();
            // seat k (1..N) = friend k: their Steam account (the game matches them by it) and name
            var args = new List<string> { "apply", "--seats", seats.ToString(), "--host-name", Lan.MyName };
            lock (lobby.Guests)
                foreach (var g in lobby.Guests)
                    if (g.Account != 0) { args.Add("--name"); args.Add(g.Account + "=" + g.Name); }
            var code = await Task.Run(() => HeroBuilder.RunInTools(Lan.PatchTool, args.ToArray(), l => { lock (output) output.AppendLine(l); Log(l); }));
            if (code != 0)
            {
                GameDialog.Ask(this, "Can't host", "Your game couldn't be prepared for LAN play, so nothing was started:\n\n" + output, GameDialog.WarningBrush, "OK");
                StopAll(true); return;
            }
            patched = true;
            Lan.Patched = true;
            lobby.SendAll("LAUNCH");
            Log("Starting Dota Underlords...");
            SetState("Starting your game. Your friends' games are starting too.");
            cts = new CancellationTokenSource();
            var ct = cts.Token;
            try { Lan.LaunchGame("-insecure -port " + Lan.GamePort + " +map \"<empty>\""); }
            catch (Exception ex) { GameDialog.Ask(this, "Can't start the game", ex.Message, GameDialog.WarningBrush, "OK"); StopAll(true); return; }
            await Task.Run(() => HostRun(ct));
        }

        void HostRun(CancellationToken ct)
        {
            try { HostSteps(ct); }
            catch (OperationCanceledException) { }
            catch (Exception ex) { Log("Error: " + ex.Message); }
        }

        void HostSteps(CancellationToken ct)
        {
            var menuReady = new ManualResetEventSlim();
            var matchUp = new ManualResetEventSlim();
            var servers = 0;
            vcon = Lan.WaitForVCon(180, ct);
            if (vcon == null) { if (!ct.IsCancellationRequested) { Log("The game didn't open its console. Is it running?"); SetState("The game didn't start properly. Press STOP and try again."); } return; }
            vcon.Line += l =>
            {
                if (l.Contains("player server started")) { servers++; if (servers == 1) menuReady.Set(); else matchUp.Set(); }
                if (l.Contains("[DAC Server Networking]") && (l.Contains("Accepting connection") || l.Contains("closed by") || l.Contains("problem detected")))
                    Log(l.Substring(l.IndexOf(']') + 1).Trim());
            };
            Log("Game started. Waiting for the main menu...");
            if (!menuReady.Wait(TimeSpan.FromSeconds(150), ct)) return;
            Thread.Sleep(5000);
            SetState("Your game is ready. Waiting for your friends' games (up to 3 minutes)...");
            var until = DateTime.UtcNow.AddMinutes(3);
            while (!lobby.AllReady && DateTime.UtcNow < until && !ct.IsCancellationRequested) Thread.Sleep(500);
            if (ct.IsCancellationRequested) return;
            if (!lobby.AllReady) Log("Not every friend's game is ready; starting anyway. Late friends can still connect while the match waits.");
            Log("Starting the match.");
            vcon.Send("changelevel <empty> dac_dashboard=0 listenserver=1 tutorial=0");
            if (!matchUp.Wait(TimeSpan.FromSeconds(90), ct)) { Log("The match didn't start."); return; }
            Thread.Sleep(1500);
            lobby.SendAll("GO");
            SetState("Match running. Your friends are connecting. Have fun! Your game files are put back when your game closes.");
            WatchGameExit(ct);
        }

        // ---------------------------------------------------------------- join
        async void FindClicked()
        {
            Enable(findButton, false);
            var found = await Task.Run(() => Lan.Discover(1500));
            hostList.Items.Clear();
            foreach (var h in found) hostList.Items.Add(h);
            if (found.Count == 1) hostList.SelectedIndex = 0;
            Log(found.Count == 0 ? "No hosted games found on this network. If a friend is hosting, type their address." : "Found " + found.Count + " hosted game" + (found.Count == 1 ? "" : "s") + ".");
            Enable(findButton, !(hosting || joining));
        }

        async void JoinClicked()
        {
            SaveName();
            var addr = (addressBox.Text ?? "").Trim();
            IPAddress ip;
            if (!IPAddress.TryParse(addr, out ip)) { GameDialog.Ask(this, "Address", "Pick a game from the list, or type the host's address (like 192.168.1.20).", null, "OK"); return; }
            if (!CommonChecks()) return;
            joining = true; Refresh();
            cts = new CancellationTokenSource();
            var ct = cts.Token;
            await Task.Run(() => JoinRun(addr, ct));
            joining = false; Refresh();
        }

        void JoinRun(string host, CancellationToken ct)
        {
            TcpClient c = null;
            try
            {
                SetState("Contacting " + host + "...");
                c = new TcpClient();
                var ar = c.BeginConnect(host, Lan.LobbyPort, null, null);
                if (!ar.AsyncWaitHandle.WaitOne(4000) || !c.Connected) { Log("No LAN game at " + host + ". Is your friend hosting, and is Underlords Eras allowed through their firewall?"); SetState("Couldn't reach the host."); return; }
                c.EndConnect(ar);
                var s = c.GetStream();
                var r = new StreamReader(s, new UTF8Encoding(false));
                var w = new StreamWriter(s, new UTF8Encoding(false)) { AutoFlush = true, NewLine = "\n" };
                w.WriteLine("HELLO " + Lan.MyName + "|" + Lan.BuildLabel().Replace("|", "/") + "|" + Updater.CurrentVersion + "|" + Steam.ActiveAccount());
                var reply = r.ReadLine();
                if (reply == null || !reply.StartsWith("WELCOME"))
                {
                    var why = reply != null && reply.StartsWith("NO ") ? reply.Substring(3) : "The host didn't answer.";
                    Log("Can't join: " + why); SetState("Can't join: " + why); return;
                }
                var hostName = reply.Substring(8).Split('|')[0];
                Log("In " + hostName + "'s lobby. Waiting for them to press START...");
                SetState("In " + hostName + "'s lobby. Waiting for the host to press START.");
                ct.Register(() => { try { c.Close(); } catch { } });

                string line;
                while ((line = r.ReadLine()) != null && line != "LAUNCH")
                    if (line == "BYE") { Log("The host stopped."); SetState("The host stopped LAN play."); return; }
                if (line == null) { Log("Lost the host's lobby."); SetState("Lost contact with the host."); return; }

                Log("The host pressed START. Starting Dota Underlords...");
                SetState("Starting your game...");
                Dispatcher.Invoke(new Action(() => Lan.LaunchGame("-port 27016")));
                vcon = Lan.WaitForVCon(180, ct);
                if (vcon == null) { Log("The game didn't open its console."); SetState("The game didn't start properly."); return; }
                var menuReady = new ManualResetEventSlim();
                var mapReady = new ManualResetEventSlim();
                vcon.Line += l =>
                {
                    if (l.Contains("player server started")) menuReady.Set();
                    if (l.Contains("Changelevel (<empty>)")) mapReady.Set();
                    if (l.Contains("[DAC Client Networking]") && (l.Contains("Lost connection") || l.Contains("Attempting")))
                        Log(l.Substring(l.IndexOf(']') + 1).Trim());
                };
                if (!menuReady.Wait(TimeSpan.FromSeconds(150), ct)) return;
                Thread.Sleep(6000);   // let Steam's networking finish starting (certificates)
                vcon.Send("changelevel <empty> dac_dashboard=0 no_steam_server=1 remotedac=1");
                if (!mapReady.Wait(TimeSpan.FromSeconds(60), ct)) { Log("The game didn't switch to the match view."); return; }
                Thread.Sleep(6000);
                w.WriteLine("READY");
                Log("Your game is ready. Waiting for the host's match...");
                SetState("Ready. Waiting for the host's match to start...");
                while ((line = r.ReadLine()) != null && line != "GO")
                    if (line == "BYE") { Log("The host stopped."); SetState("The host stopped LAN play."); return; }
                if (line == null) { Log("Lost the host's lobby."); return; }
                Log("Connecting to " + host + "...");
                vcon.Send("dac_connect " + host);
                SetState("Connected to " + hostName + "'s match. Have fun!");
                WatchGameExit(ct);
            }
            catch (Exception ex) { if (!ct.IsCancellationRequested) Log("Error: " + ex.Message); }
            finally { try { if (c != null) c.Close(); } catch { } }
        }

        // ---------------------------------------------------------------- common
        void WatchGameExit(CancellationToken ct)
        {
            Thread.Sleep(10000);
            while (!ct.IsCancellationRequested && Steam.GameRunning()) Thread.Sleep(2000);
            if (ct.IsCancellationRequested) return;
            Log("Dota Underlords closed.");
            Dispatcher.BeginInvoke(new Action(() => StopAll(true)));
        }

        void StopClicked() { StopAll(true); }

        void StopAll(bool keepWindow)
        {
            if (cts != null) { cts.Cancel(); cts = null; }
            if (vcon != null) { vcon.Dispose(); vcon = null; }
            if (lobby != null) { lobby.Dispose(); lobby = null; }
            var wasHosting = hosting;
            hosting = false; joining = false;
            if (wasHosting && patched) RestoreLater(keepWindow);
            if (keepWindow) Refresh();
        }

        // Puts the original server.dll back once the game has closed (it can't be replaced while the game runs).
        void RestoreLater(bool keepWindow)
        {
            patched = false;
            Task.Run(() =>
            {
                while (Steam.GameRunning()) Thread.Sleep(2000);
                var code = Lan.Restore(keepWindow ? (Action<string>)Log : null);
                if (keepWindow) Log(code == 0 ? "Your game files are back to normal." : "Couldn't put the game files back; in Steam use Verify integrity of game files.");
            });
        }
    }
}
