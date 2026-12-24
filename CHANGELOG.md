# Changelog

All notable changes to **YouTube Music for Kodi** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.13] – 2026-12-24

### Added
- **Premium audio quality (256 kbps).** Streams are now resolved signed in with your imported cookies, so Premium accounts get YouTube Music's high-quality formats (Opus, about 256 kbps). Every earlier version resolved streams anonymously and played about 128 kbps, whatever the settings said.
- **The add-on now keeps its own JavaScript runtime (Deno).** yt-dlp needs an external JavaScript runtime to solve the challenges of YouTube's player — for signing in, and more and more for anonymous playback too. Hardly any Kodi box has one, so the add-on downloads the official Deno release for the platform into its profile folder (once; about 45 MB to download, 100 MB on disk), verifies it against the published SHA-256 checksum, test-runs it, and looks for a newer one once a month. A Deno 2.3+ or Node.js 22+ that is already installed on the system is used as it is.
- **Settings → Playback → Sign in when playing** (on by default). Turn it off to resolve streams anonymously.
- **Settings → Advanced → Update yt-dlp now / show status** also shows the JavaScript runtime in use and whether Premium quality is active — or what is missing.

### Changed
- **The "Audio Quality" setting is now applied** (it was ignored): Best / High play the best stream available, Medium caps at about 128 kbps, Low at about 64 kbps.
- **Streams are resolved in up to three ways, best first:** signed in, anonymous with the JavaScript runtime, anonymous without it (what all earlier versions did). The first one that yields a stream Kodi can open wins, so a problem with sign-in or with the runtime costs quality or time, not playback.
- **Skipping quickly through tracks no longer piles up work.** A resolve for a track you have already skipped past is stopped at once (yt-dlp and the runtime are killed), a track you only skip over within 0.6 s is never resolved at all, and when the background service is already resolving the track you start, the add-on waits for that result instead of starting a second yt-dlp for the same track.
- "Keep yt-dlp up to date automatically" now covers Deno as well.

### Fixed
- Intermittent `Sign in to confirm you're not a bot` errors and "YouTube no longer serves playable streams to yt-dlp" messages with the *latest* yt-dlp on devices without a JavaScript runtime.

### Notes
- Your `cookies.txt` is never modified: yt-dlp rewrites the cookie file it is given, so every run gets a private temporary copy that is deleted afterwards.
- A signed-in resolve takes longer than the old anonymous one — about 7 s on a small x86 box, up to about 20 s while other resolves are running. The next track is still resolved in the background while the current one plays.
- If signing in keeps failing while anonymous playback works (expired cookies, an account without Premium), the add-on stops trying for 15 minutes, then longer each time, up to a day, and plays standard quality meanwhile. Importing new cookies or "Update yt-dlp now" makes it try again immediately.
- The automatic Deno download covers Windows x64 / ARM64, Linux x86-64 / ARM64 with a 64-bit userland (e.g. LibreELEC 12) and macOS. It does not cover Android or 32-bit systems (including a 64-bit kernel with 32-bit programs); those keep playing the way 1.0.12 did unless Deno or Node.js is installed on the system.
- Verified on a real LibreELEC 12 x86-64 device: the add-on installed Deno by itself, resolved signed in and Kodi played Opus at about 256 kbps. The Windows code path has not been run on a real Windows Kodi yet (it is covered by a simulated test that downloads the real Windows build) — please report problems with the `[YTMusic] resolver:` lines from `kodi.log`.

## [1.0.12] – 2026-12-04

### Changed
- **The add-on now keeps its own, always-current yt-dlp.** Instead of relying on whatever yt-dlp happens to be installed on the system (and asking you to update it), the add-on downloads the latest official yt-dlp release into its profile folder and switches to it whenever it is newer than the system one. It looks for a new release once a day and immediately after a track fails to resolve, then retries the track. No more manual `pip install -U` on every device.
  - With a system Python 3.10+ present, yt-dlp's 3 MB portable build is used (run by that Python); otherwise the self-contained binary for the platform (Windows x64 / x86 / ARM64, Linux x64 / ARM64, macOS).
  - Every download is verified against the release's published SHA-256 checksums and test-run before it replaces the copy in use.
  - A yt-dlp you installed yourself keeps being used for as long as it is the latest release.
- **Playback errors now show yt-dlp's actual `ERROR:` line.** Previously the dialog showed the first 200 characters of yt-dlp's output, which for a yt-dlp older than 90 days was only its "your version is old" warning — hiding the real reason.
- Stream resolution timeout raised from 20 s to 30 s.

### Added
- **Settings → Advanced → Keep yt-dlp up to date automatically** (on by default).
- **Settings → Advanced → Update yt-dlp now** — forces a check and shows the yt-dlp version in use and the latest release.
- Setting a custom Python / yt-dlp path turns automatic updates off for that install (your path is respected).

### Notes
- After updating, the add-on fetches yt-dlp about 30 seconds after Kodi starts (notification "Now using yt-dlp …"); if the network is not up yet it retries every 5 minutes, and in any case on the first track that fails.
- Android is not covered by the automatic download (downloaded programs cannot be run there).
- Verified on Linux x86-64 with real downloads (portable build and self-contained binary). The Windows code path was exercised in simulation only — please report problems with the `[YTMusic] resolver:` lines from `kodi.log`.

## [1.0.11] – 2026-09-06

### Fixed
- **Kodi closing (Windows) / silent playback failure when starting a track.** YouTube periodically changes which player clients get usable stream URLs; a stale yt-dlp (e.g. 2026.03.17) ends up handing out `ANDROID_VR` URLs that return HTTP 403 to Kodi's open-ended `Range: bytes=0-` request. PAPlayer then fails to create a decoder and, on Windows, Kodi exits with the "two concurrent busydialogs" logic error. Kodi never sees such a URL any more:
  - Every resolved stream is **probed** the way Kodi will fetch it before it is handed over. If the open-ended request is refused but a small bounded range works, the add-on reports "yt-dlp is too old" with the exact update command instead of letting playback (and Kodi) fall over.
  - If yt-dlp is the binary the add-on installed itself (`bin/yt-dlp` in the add-on profile), it is **updated on the spot** (`yt-dlp -U`) and the track is re-resolved — no user action needed.

### Added
- Daily **yt-dlp freshness check** in the background service: the add-on's own binary self-updates when older than 90 days; for pip/system installs a Kodi notification asks you to update (`pip install -U "yt-dlp[default]"`).

### Notes
- yt-dlp **2026.08.19 or newer** is required for YouTube playback as of September 2026. If you installed yt-dlp yourself, update it.

## [1.0.10] – 2026-06-14

### Changed
- Cover art (album/artist/playlist thumbnails) now requested at much higher resolution. Default bumped from a fixed 544px to **1200px**, with a new **Settings → Library → Cover art resolution** option (544 / 800 / 1200 / 1600px).
- Thumbnail upscaling now covers all Google image hosts (`lh3`–`lh6.googleusercontent.com`, `yt3.ggpht.com`, `yt3.googleusercontent.com`) instead of only `lh3.googleusercontent.com`, and appends a size token to URLs that lacked one — so artist and other-host images upscale too.

### Fixed
- `i.ytimg.com` upscaling bug where `hqdefault` became `hqmaxresdefault` (the `default` substring matched first), producing broken image URLs. Now matched on the full basename.

## [1.0.9] – 2026-05-26

### Fixed
- System freeze / playback stop when pressing Next twice in rapid succession. Kodi spawns parallel plugin invocations for rapid skips, and two simultaneous `setResolvedUrl` callbacks were wedging PAPlayer (sometimes hanging the UI entirely, sometimes ending playback with "EXCEPTION: Kodi is not playing any file"). Superseded invocations now exit silently without touching PAPlayer, so only the latest skip resolves to a stream.

### Changed
- Background service pre-resolves the next playlist track at the **start** of every track (first 8s) in addition to the end. Rapid Next presses now hit the prefetch cache and return instantly instead of waiting 3-4s for yt-dlp.
- Service polling interval tightened from 3s → 2s.
- Prefetch wait inside `get_stream_url` shortened from 30s → ~3s and switched to `xbmc.Monitor().waitForAbort()` (abort-interruptible).
- yt-dlp subprocess timeout reduced 30s → 20s.

## [1.0.8] – 2026-04-25

### Added
- yt-dlp installs into the add-on's own profile directory (`special://profile/.../bin/`) so it does not require a system-wide install
- `script.module.requests` declared as a dependency in `addon.xml`

### Changed
- Removed the `/storage` path heuristic for LibreELEC detection — unreliable on other Linux distros
- Removed `~/.local/bin` from install targets and search paths
- Replaced `urllib.request` with `script.module.requests` for HTTP calls
- Downloads now use `xbmcvfs.copy()` first, with `requests` as fallback

### Fixed
- LibreELEC detection edge cases that previously broke first-run install
- yt-dlp resolution failures on minimal Linux installs

### Tested on
- Windows 10 / 11 with Kodi 21 Omega
- LibreELEC running Kodi 21 Omega

## [1.0.7] – 2026-04-04

### Added
- First public Kodi-forum release of the YTMusic add-on
