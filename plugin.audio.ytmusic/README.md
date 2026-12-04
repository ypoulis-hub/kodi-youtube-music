# YTMusic - Kodi Add-on

YouTube Music player for Kodi. Requires a **YouTube Music Premium** account.

## Features

- Browse: Playlists, Liked Songs, Albums, Artists, Library, History
- Search: Songs, Albums, Artists, Playlists
- Play: High-quality audio streaming via yt-dlp
- Radio: "Play Radio" context menu queues similar tracks
- Home: Personalized recommendations

## Prerequisites

1. **Kodi 19 (Matrix)** or newer (Python 3 required)
2. **yt-dlp** - nothing to install: the add-on downloads the latest official
   yt-dlp release into its profile folder and keeps it up to date by itself.
   A system Python 3.10+ is used to run it when available (faster start);
   otherwise the self-contained yt-dlp binary is used.
3. **YouTube Music Premium** account

## Installation

1. Copy the `plugin.audio.ytmusic` folder to your Kodi addons directory:
   - **Windows**: `%APPDATA%\Kodi\addons\`
   - **Linux**: `~/.kodi/addons/`
   - **macOS**: `~/Library/Application Support/Kodi/addons/`

2. Restart Kodi, go to **Add-ons > My add-ons > Music add-ons > YTMusic**

3. On first launch, select **Set Up Authentication** and follow the OAuth flow,
   or use the manual CLI method:
   ```
   ytmusicapi oauth --file "<kodi-profile>/addon_data/plugin.audio.ytmusic/oauth.json"
   ```

## Settings

- **Auth Method**: OAuth (recommended) or Browser Headers
- **Audio Quality**: Best / High (256k) / Medium (128k) / Low (64k)
- **Prefer audio-only**: Skip video streams, save bandwidth
- **yt-dlp path**: Custom path if yt-dlp isn't on PATH

## Troubleshooting

- **"ytmusicapi not installed"**: Run `pip install ytmusicapi` in the Python
  environment Kodi uses.
- **Playback fails / "yt-dlp failed"**: open the add-on settings, **Advanced >
  Update yt-dlp now**. The dialog shows the yt-dlp version in use and the
  latest release. The error line in the dialog (and `[YTMusic] resolver:` in
  `kodi.log`) is yt-dlp's own message.
- **Auth errors**: Delete `oauth.json` from the add-on profile and re-authenticate.
- **No audio**: Check that your Premium subscription is active.
