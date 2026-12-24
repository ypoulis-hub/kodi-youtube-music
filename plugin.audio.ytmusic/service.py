"""YTMusic background service - pre-resolves upcoming tracks for gapless playback."""

import json
import os
import time
import urllib.parse
import xbmc
import xbmcaddon
import xbmcvfs


ADDON = xbmcaddon.Addon()
PROFILE = xbmcvfs.translatePath(ADDON.getAddonInfo('profile'))
PREFETCH_FILE = os.path.join(PROFILE, 'prefetch_cache.json')

# Pre-resolve when this many seconds remain in the current track
PREFETCH_THRESHOLD = 45


def log(msg):
    xbmc.log('[YTMusic] service: {}'.format(msg), xbmc.LOGINFO)


def _get_next_video_id():
    """Get the video_id of the next track in the music playlist via JSON-RPC."""
    playlist = xbmc.PlayList(xbmc.PLAYLIST_MUSIC)
    pos = playlist.getposition()
    if pos < 0 or pos + 1 >= playlist.size():
        return None

    request = json.dumps({
        'jsonrpc': '2.0',
        'method': 'Playlist.GetItems',
        'params': {
            'playlistid': 0,
            'properties': ['file'],
            'limits': {'start': pos + 1, 'end': pos + 2}
        },
        'id': 1
    })
    response = json.loads(xbmc.executeJSONRPC(request))
    items = response.get('result', {}).get('items', [])
    if not items:
        return None

    file_url = items[0].get('file', '')
    if 'plugin.audio.ytmusic' not in file_url:
        return None

    params = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(file_url).query))
    return params.get('video_id') or None


def _save_prefetch(video_id, stream_url, info):
    """Save pre-resolved stream URL to cache file."""
    try:
        os.makedirs(os.path.dirname(PREFETCH_FILE), exist_ok=True)
        with open(PREFETCH_FILE, 'w') as f:
            json.dump({
                'video_id': video_id,
                'stream_url': stream_url,
                'info': info,
                'timestamp': time.time(),
            }, f)
    except IOError:
        pass


class YTMusicService(xbmc.Monitor):
    def __init__(self):
        super().__init__()
        self.player = xbmc.Player()
        self._last_prefetched = None
        self._last_track_start_check = 0

    def run(self):
        log('Service started')
        # yt-dlp update check shortly after startup (so a new add-on version
        # fetches the latest yt-dlp right away), then daily - the function
        # itself is a no-op within 24h of the last successful check. The same
        # visit fetches the JavaScript runtime (Deno) that yt-dlp needs.
        next_version_check = time.time() + 30
        while not self.abortRequested():
            if self.player.isPlayingAudio():
                self._check_prefetch()
            elif time.time() >= next_version_check:
                # Hourly poke; retry in 5 minutes while the release lookup
                # has not gone through (network not up yet after boot).
                next_version_check = time.time() + (300 if self._check_ytdlp() else 3600)
            if self.waitForAbort(2):
                break
        log('Service stopped')

    def _check_ytdlp(self):
        """Run the yt-dlp / JavaScript runtime update checks. Returns True if
        they should be retried soon."""
        try:
            from lib import resolver
            resolver.check_ytdlp_freshness()
            resolver.ensure_js_runtime()
            return resolver.release_check_due() or resolver.js_runtime_due()
        except Exception as e:
            log('yt-dlp version check failed: {}'.format(e))
            return False

    def _check_prefetch(self):
        """Pre-resolve the next playlist track.

        Triggers in two situations to make rapid-skip work:
          - End of current track (within PREFETCH_THRESHOLD seconds) — original behaviour.
          - Start of current track (within first 8 seconds) — new behaviour, so a Next
            press shortly after a new song starts hits a cached URL instead of waiting
            3-4s for yt-dlp. This is what protects against the user mashing Next.
        """
        try:
            total = self.player.getTotalTime()
            elapsed = self.player.getTime()
            remaining = total - elapsed

            near_end = total > 30 and 0 < remaining <= PREFETCH_THRESHOLD
            near_start = elapsed < 8
            if not (near_end or near_start):
                return

            next_vid = _get_next_video_id()
            if next_vid and next_vid != self._last_prefetched:
                self._prefetch(next_vid)
        except RuntimeError:
            pass  # Player stopped between checks

    def _prefetch(self, video_id):
        log('Pre-resolving next track: {}'.format(video_id))
        self._last_prefetched = video_id
        marker = PREFETCH_FILE + '.resolving'
        try:
            with open(marker, 'w') as f:
                f.write(video_id)
        except IOError:
            pass
        try:
            from lib.resolver import get_stream_url
            stream_url, info = get_stream_url(video_id, _skip_prefetch=True)
            _save_prefetch(video_id, stream_url, info)
            log('Pre-resolved OK: {}'.format(video_id))
        except Exception as e:
            log('Pre-resolve failed: {}'.format(e))
        finally:
            try:
                os.remove(marker)
            except OSError:
                pass


if __name__ == '__main__':
    YTMusicService().run()
