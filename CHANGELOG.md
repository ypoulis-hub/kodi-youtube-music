# Changelog

All notable changes to **YouTube Music for Kodi** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
