# Underlords Eras

A launcher for **Dota Underlords** that lets you play the game as it was at different points in its history, from the 2019 launch to the final version.

**Download:** get `Underlords-Eras.zip` from the [latest release](https://github.com/D1LLeX/Underlords-Eras/releases/latest), unzip it, and open **Read me first.html**.

| Era | When | Notes |
|---|---|---|
| A, Launch | Jun–Jul 2019 | 60 heroes, the original alliances and items, no Underlords |
| B, Alliance Rework | Aug–Oct 2019 | New alliances, placeable items, no Underlords |
| C, Big Update | Oct–Nov 2019 | 72 heroes, the first Underlords (Anessix, Hobgen) |
| D, Spirit Brothers | Nov 2019–Feb 2020 | 77 heroes, the last 2019 version |
| S1, Season 1 Beta | Dec 2019 | Bonus: Valve's Season 1 test version |
| E, Season 1 | Feb–Aug 2020 | White Spire, City Crawl, all four Underlords |
| F, Final | Aug 2020 on | Your normal Steam game |

## How it works

- **No game files are included.** The launcher downloads each era's original build from Steam, using your own Steam account. Dota Underlords is free on Steam.
- Sign-in uses a QR code that you scan with the Steam mobile app, once. Your password is never typed into the launcher.
- Downloads use [DepotDownloader](https://github.com/SteamRE/DepotDownloader) (GPL-2.0), included unmodified in `tools\`.
- Old eras are started in offline mode and play against bots.
- The launcher updates itself from this repo's releases.

## Requirements

Windows 10 or 11, Steam, Dota Underlords in your Steam library, and the Steam app on your phone for the one-time sign-in.

## Smart App Control

On Windows 11 PCs with **Smart App Control** on, the launcher is blocked, because it isn't code-signed. The old game builds are signed by Valve, so they can still be played without the launcher: Steam's own console downloads them (`download_depot`), and a desktop shortcut starts them offline. **Read me first.html** has the step-by-step commands for every era, and a warning about turning Smart App Control off, which can't be undone without resetting Windows.

## Building

`src\Launcher.cs` is a single-file WPF program for .NET Framework 4.8, compiled with the C# compiler that ships with Windows (`build.ps1`).

Not affiliated with or endorsed by Valve. Dota Underlords is a trademark of Valve Corporation.

## License

MIT, see [LICENSE](LICENSE). Bundled third-party software keeps its own license (DepotDownloader: GPL-2.0; Python: PSF). Not affiliated with Valve; no game files are included.
