"""Stream URL resolver using yt-dlp.

yt-dlp is run as an external program: the add-on's own copy of the official
release (kept up to date automatically), a yt-dlp installed on the system, or
the yt_dlp module of a system Python - whichever is newest.
"""

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

ADDON = xbmcaddon.Addon()
PROFILE = xbmcvfs.translatePath(ADDON.getAddonInfo('profile'))
BIN_DIR = os.path.join(PROFILE, 'bin')

# How yt-dlp is run. Detected once, then cached across plugin invocations.
_resolve_method = None   # 'ytdlp_cli' (yt-dlp program) or 'python' (yt_dlp module)
_resolve_path = None     # the yt-dlp binary / zipapp, or the Python executable
_resolve_cmd = None      # argv prefix: [binary], [python, zipapp] or [python]
_cache_seen = None       # mtime of the cache file when the above was loaded

# Cache file to persist detection across Kodi plugin invocations
_CACHE_FILE = os.path.join(PROFILE, 'resolver_cache.json')

# Prefetch cache written by the background service (service.py)
_PREFETCH_FILE = os.path.join(PROFILE, 'prefetch_cache.json')

# YouTube keeps changing what it serves to which client, so only a current
# yt-dlp is reliable. We look for a new release once a day, and right away
# (at most every 10 minutes) when a track fails to resolve.
VERSION_CHECK_INTERVAL = 24 * 3600
FAILURE_CHECK_INTERVAL = 600
STALE_DAYS = 90
RESOLVE_TIMEOUT = 30

YTDLP_RELEASES = 'https://github.com/yt-dlp/yt-dlp/releases'
YTDLP_API_LATEST = 'https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest'
HTTP_HEADERS = {'User-Agent': 'Kodi plugin.audio.ytmusic'}

PIP_UPDATE_HINT = 'pip install -U "yt-dlp[default]"'


def log(msg):
    xbmc.log('[YTMusic] resolver: {}'.format(msg), xbmc.LOGINFO)


def _run(cmd, timeout):
    return subprocess.run(
        cmd, capture_output=True, text=True, timeout=timeout,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )


# ── Settings ──

def _auto_update_enabled():
    return ADDON.getSetting('ytdlp_auto_update') != 'false'


def _custom_path():
    """The user's "Custom Python path" setting, if it points at a file."""
    path = ADDON.getSetting('python_path') or ''
    return path if path and os.path.isfile(path) else ''


def _is_ytdlp_name(path):
    return os.path.basename(path).lower().replace('.exe', '') in ('yt-dlp', 'yt_dlp')


# ── System yt-dlp detection ──

def _find_ytdlp_cli():
    """Find a yt-dlp program installed on the system (not our managed copy).

    Search order:
    1. User-configured custom path (if it points to yt-dlp, not python)
    2. Common install locations per platform
    3. PATH-based lookup
    """
    custom_path = _custom_path()
    if custom_path and _is_ytdlp_name(custom_path):
        if _test_ytdlp_cli(custom_path):
            return custom_path

    candidates = ['yt-dlp']
    if os.name == 'nt':
        candidates.append('yt-dlp.exe')
    else:
        for path in ['/usr/local/bin/yt-dlp', '/usr/bin/yt-dlp']:
            if os.path.isfile(path):
                candidates.insert(0, path)

    for candidate in candidates:
        if _test_ytdlp_cli(candidate):
            return candidate

    return None


def _test_ytdlp_cli(candidate):
    """Test if a yt-dlp binary is functional."""
    try:
        result = subprocess.run(
            [candidate, '--version'],
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        if result.returncode == 0 and result.stdout.strip():
            log('Found yt-dlp CLI: {} (v{})'.format(candidate, result.stdout.strip()))
            return True
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        pass
    return False


def _python_candidates():
    """System Python executables worth trying (never Kodi's embedded one).

    Order: user-configured custom path, platform-specific install locations,
    then generic PATH names (python3, python, py).
    """
    candidates = ['python3', 'python']

    if os.name == 'nt':
        candidates.append('py')
        local_appdata = os.environ.get('LOCALAPPDATA', '')
        try:
            if local_appdata:
                python_base = os.path.join(local_appdata, 'Programs', 'Python')
                if os.path.isdir(python_base):
                    for sub in os.listdir(python_base):
                        exe = os.path.join(python_base, sub, 'python.exe')
                        if os.path.isfile(exe):
                            candidates.insert(0, exe)
                # Also check pythoncore (Windows Store / winget)
                for entry in os.listdir(local_appdata):
                    if entry.lower().startswith('python'):
                        sub = os.path.join(local_appdata, entry)
                        if os.path.isdir(sub):
                            for item in os.listdir(sub):
                                exe = os.path.join(sub, item, 'python.exe')
                                if os.path.isfile(exe):
                                    candidates.insert(0, exe)
        except OSError:
            pass
    else:
        for path in ['/usr/bin/python3', '/usr/local/bin/python3']:
            if os.path.isfile(path):
                candidates.insert(0, path)

    custom_path = _custom_path()
    if custom_path and not _is_ytdlp_name(custom_path):
        candidates.insert(0, custom_path)
    return candidates


def _find_system_python():
    """Find a system Python 3 that has the yt_dlp module installed."""
    for candidate in _python_candidates():
        if _test_python(candidate):
            return candidate
    return None


def _test_python(candidate):
    """Test if a Python executable has yt-dlp available."""
    try:
        result = subprocess.run(
            [candidate, '-c', 'import yt_dlp; print("ok")'],
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        if result.returncode == 0 and 'ok' in result.stdout:
            log('Found system Python with yt-dlp: {}'.format(candidate))
            return True
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        pass
    return False


def _find_runner_python():
    """A system Python new enough to run the yt-dlp zipapp, or None."""
    probe = 'import sys; print(sys.executable if sys.version_info >= (3, 10) else "")'
    for candidate in _python_candidates():
        try:
            result = _run([candidate, '-c', probe], timeout=10)
        except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
            continue
        lines = result.stdout.strip().splitlines() if result.returncode == 0 else []
        exe = lines[-1].strip() if lines else ''
        if exe and os.path.isfile(exe):
            return exe
    return None


# ── Resolver cache ──

def _read_cache():
    try:
        with open(_CACHE_FILE, 'r') as f:
            return json.load(f)
    except (IOError, ValueError):
        return {}


def _write_cache(cache):
    try:
        os.makedirs(os.path.dirname(_CACHE_FILE), exist_ok=True)
        with open(_CACHE_FILE, 'w') as f:
            json.dump(cache, f)
    except IOError:
        pass


def _cache_mtime():
    try:
        return os.path.getmtime(_CACHE_FILE)
    except OSError:
        return None


def _abs(path):
    """Absolute path of a program given by name, for reliable cache lookups."""
    if os.path.isabs(path):
        return path
    return shutil.which(path) or path


def _load_cache():
    """Load the resolver chosen by a previous invocation (or by the service)."""
    cache = _read_cache()
    method = cache.get('method')
    path = cache.get('path')
    cmd = cache.get('cmd') or ([path] if path else None)
    if (method in ('ytdlp_cli', 'python') and path and os.path.isfile(path)
            and isinstance(cmd, list) and cmd and os.path.isfile(cmd[0])):
        return method, path, cmd
    return None, None, None


def _use(method, path, cmd, version=None):
    """Make this yt-dlp the active one - here and, via the cache, everywhere."""
    global _resolve_method, _resolve_path, _resolve_cmd, _cache_seen
    cmd = list(cmd)
    _resolve_method, _resolve_path, _resolve_cmd = method, path, cmd
    cache = _read_cache()
    if cache.get('path') != path or cache.get('cmd') != cmd:
        # Different yt-dlp -> forget what we knew about its version
        cache.pop('version', None)
        cache.pop('version_checked', None)
    cache.update({'method': method, 'path': path, 'cmd': cmd})
    if version:
        cache.update({'version': version, 'version_checked': time.time()})
    _write_cache(cache)
    _cache_seen = _cache_mtime()


# ── yt-dlp versions ──

def _version_of(method, cmd):
    """Version string ('2026.11.23') of the yt-dlp run by cmd, or None."""
    if not cmd:
        return None
    if method == 'ytdlp_cli':
        full = list(cmd) + ['--version']
    else:
        full = list(cmd) + ['-c', 'import yt_dlp; print(yt_dlp.version.__version__)']
    try:
        # Generous timeout: the first run of a freshly downloaded binary is
        # slow (self-extraction, antivirus scan).
        result = _run(full, timeout=60)
        lines = result.stdout.strip().splitlines()
        version = lines[-1].strip() if lines else ''
        return version if result.returncode == 0 and _version_key(version) else None
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None


def _version_key(version):
    """Comparable form of a yt-dlp version: '2026.08.19' -> (2026, 8, 19)."""
    if not re.match(r'\d{4}\.\d{1,2}\.\d{1,2}(\.\d+)*$', version or ''):
        return None
    return tuple(int(part) for part in version.split('.'))


def _version_age_days(version):
    """yt-dlp versions are dates (YYYY.MM.DD[.n]); return their age in days."""
    m = re.match(r'(\d{4})\.(\d{2})\.(\d{2})', version or '')
    if not m:
        return None
    try:
        released = time.mktime((int(m.group(1)), int(m.group(2)), int(m.group(3)),
                                0, 0, 0, 0, 0, -1))
    except (ValueError, OverflowError):
        return None
    return int((time.time() - released) // 86400)


# ── Managed yt-dlp (our own copy of the official release) ──
#
# The official release ships a 3 MB "zipapp" (asset `yt-dlp`) that any
# Python >= 3.10 can run, and self-contained binaries per platform. We prefer
# the zipapp when a system Python exists (starts faster, works on every CPU)
# and fall back to the native binary otherwise. Every download is verified
# against the release's SHA-256 list and test-run before it replaces anything.

def _managed_paths():
    """Where a managed copy may live, preferred first."""
    if os.name == 'nt':
        return [os.path.join(BIN_DIR, 'yt-dlp.pyz'), os.path.join(BIN_DIR, 'yt-dlp.exe')]
    return [os.path.join(BIN_DIR, 'yt-dlp')]


def _is_zipapp(path):
    try:
        with open(path, 'rb') as f:
            return f.read(2) == b'#!'
    except OSError:
        return False


def _managed_cmd(path):
    """argv prefix that runs the managed copy at path, or None if nothing can."""
    if not _is_zipapp(path):
        return [path]
    python = _find_runner_python()
    if python:
        return [python, path]
    # No suitable Python found: on POSIX the shebang may still work.
    return None if os.name == 'nt' else [path]


def _find_managed():
    """Our own yt-dlp, if installed and working: (path, cmd, version)."""
    for path in _managed_paths():
        if not os.path.isfile(path):
            continue
        cmd = _managed_cmd(path)
        version = _version_of('ytdlp_cli', cmd)
        if version:
            return path, cmd, version
    return None


def _asset_candidates():
    """Official release assets that can run on this system, best first."""
    machine = platform.machine().lower()
    if os.name == 'nt':
        names = ['yt-dlp'] if _find_runner_python() else []
        if machine in ('arm64', 'aarch64'):
            return names + ['yt-dlp_arm64.exe', 'yt-dlp_x86.exe']
        if machine in ('amd64', 'x86_64'):
            return names + ['yt-dlp.exe', 'yt-dlp_x86.exe']
        return names + ['yt-dlp_x86.exe']
    if xbmc.getCondVisibility('System.Platform.Android'):
        return []  # Android does not let apps run downloaded programs
    names = ['yt-dlp'] if _find_runner_python() else []
    if sys.platform == 'darwin':
        names.append('yt-dlp_macos')
    elif machine in ('x86_64', 'amd64'):
        names += ['yt-dlp_linux', 'yt-dlp_musllinux']
    elif machine in ('aarch64', 'arm64'):
        names += ['yt-dlp_linux_aarch64', 'yt-dlp_musllinux_aarch64']
    return names


def _fetch(url, dest=None, timeout=30):
    """GET url. Returns the body - or, with dest, saves it there and returns
    the SHA-256 of what was written. Uses urllib, then requests as a fallback
    (some Kodi builds have no CA bundle for urllib)."""
    def via_urllib():
        req = urllib.request.Request(url, headers=HTTP_HEADERS)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    return
                yield chunk

    def via_requests():
        import requests
        with requests.get(url, headers=HTTP_HEADERS, timeout=timeout, stream=True) as resp:
            resp.raise_for_status()
            for chunk in resp.iter_content(65536):
                if chunk:
                    yield chunk

    error = None
    for source in (via_urllib, via_requests):
        try:
            if dest is None:
                return b''.join(source())
            digest = hashlib.sha256()
            with open(dest, 'wb') as f:
                for chunk in source():
                    f.write(chunk)
                    digest.update(chunk)
            return digest.hexdigest()
        except urllib.error.HTTPError:
            raise  # the server answered; another client will not change that
        except (OSError, ValueError, ImportError) as e:
            error = e
            log('{} failed for {}: {}'.format(source.__name__, url, e))
    raise OSError('download failed: {}'.format(error))


def _latest_release():
    """Tag of the newest stable yt-dlp release ('2026.11.23'), None if offline."""
    try:
        # /releases/latest redirects to /releases/tag/<tag> - no API quota used
        req = urllib.request.Request(YTDLP_RELEASES + '/latest', headers=HTTP_HEADERS)
        with urllib.request.urlopen(req, timeout=15) as resp:
            match = re.search(r'/releases/tag/([^/?#]+)', resp.geturl())
        if match and _version_key(match.group(1)):
            return match.group(1)
    except (OSError, ValueError) as e:
        log('latest-release lookup failed: {}'.format(e))
    try:
        data = json.loads(_fetch(YTDLP_API_LATEST, timeout=15).decode('utf-8'))
        tag = data.get('tag_name', '') if isinstance(data, dict) else ''
        if _version_key(tag):
            return tag
    except (OSError, ValueError) as e:
        log('latest-release API lookup failed: {}'.format(e))
    return None


def _replace(src, dst):
    """os.replace, patient with a destination that is running right now (Windows)."""
    for attempt in range(5):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(1)


def _install_asset(base, asset, expected):
    """Download one release asset, verify it, test-run it, put it in place.

    Returns (path, cmd, version) or None.
    """
    if not expected:
        log('no checksum published for {} - skipped'.format(asset))
        return None
    if os.name == 'nt':
        target = os.path.join(BIN_DIR, 'yt-dlp.pyz' if asset == 'yt-dlp' else 'yt-dlp.exe')
    else:
        target = os.path.join(BIN_DIR, 'yt-dlp')
    name, ext = os.path.splitext(os.path.basename(target))
    # Kodi runs the service and every plugin call inside one process, so the
    # pid alone would not keep two simultaneous downloads apart.
    staged = os.path.join(BIN_DIR, '{}-new-{}-{}{}'.format(
        name, os.getpid(), threading.get_ident(), ext))
    try:
        digest = _fetch(base + asset, dest=staged, timeout=60)
        if digest != expected:
            log('checksum mismatch for {} - discarded'.format(asset))
            return None
        if os.name != 'nt':
            os.chmod(staged, 0o755)
        cmd = _managed_cmd(staged)
        version = _version_of('ytdlp_cli', cmd)
        if not version:
            log('{} does not run on this system'.format(asset))
            return None
        _replace(staged, target)
        return target, cmd[:-1] + [target], version
    except (OSError, ValueError) as e:
        log('installing {} failed: {}'.format(asset, e))
        return None
    finally:
        try:
            os.remove(staged)
        except OSError:
            pass


def _install_managed(tag):
    """Install official release `tag` into the add-on profile and switch to it.

    Returns the installed version, or None if nothing could be installed.
    """
    assets = _asset_candidates()
    if not assets:
        log('no official yt-dlp build can run on this platform')
        return None
    base = '{}/download/{}/'.format(YTDLP_RELEASES, tag)
    try:
        sums = {}
        for line in _fetch(base + 'SHA2-256SUMS').decode('utf-8', 'replace').splitlines():
            parts = line.split()
            if len(parts) == 2:
                sums[parts[1].lstrip('*')] = parts[0].lower()
    except (OSError, ValueError) as e:
        log('cannot fetch checksums for yt-dlp {}: {}'.format(tag, e))
        return None

    progress = xbmcgui.DialogProgressBG()
    progress.create('YTMusic', 'Downloading yt-dlp {}...'.format(tag))
    try:
        os.makedirs(BIN_DIR, exist_ok=True)
        for asset in assets:
            installed = _install_asset(base, asset, sums.get(asset))
            if installed:
                path, cmd, version = installed
                _use('ytdlp_cli', path, cmd, version)
                log('Now using managed yt-dlp {} ({}): {}'.format(version, asset, ' '.join(cmd)))
                return version
    except OSError as e:
        log('yt-dlp install error: {}'.format(e))
    finally:
        progress.close()
    return None


# ── Resolver init ──

def _init_resolver():
    """Pick the yt-dlp to use: the cached choice, else the newest one found."""
    global _resolve_method, _resolve_path, _resolve_cmd

    # Fast path: reuse the choice of a previous plugin invocation / the service
    method, path, cmd = _load_cache()
    if method:
        _resolve_method, _resolve_path, _resolve_cmd = method, path, cmd
        return
    _resolve_method = _resolve_path = _resolve_cmd = None

    # A yt-dlp installed on the system: program first (no Python needed)
    found = None
    ytdlp = _find_ytdlp_cli()
    if ytdlp:
        found = ('ytdlp_cli', _abs(ytdlp), [_abs(ytdlp)])
    else:
        python = _find_system_python()
        if python:
            found = ('python', _abs(python), [_abs(python)])

    # Our own copy wins whenever it is newer than the system one
    managed = _find_managed()
    if managed and found:
        system_key = _version_key(_version_of(found[0], found[2])) or ()
        if _version_key(managed[2]) > system_key:
            found = None
    if found:
        log('Using system yt-dlp ({}): {}'.format(found[0], found[1]))
        _use(*found)
        return
    if managed:
        log('Using managed yt-dlp {}: {}'.format(managed[2], managed[0]))
        _use('ytdlp_cli', managed[0], managed[1], managed[2])
        return

    log('No yt-dlp found on this system')
    if _auto_update_enabled() or (_is_plugin_call() and _confirm_install()):
        latest = _latest_release()
        if latest and _install_managed(latest):
            return
    log('No yt-dlp resolution method available')


def _is_plugin_call():
    """True for a plugin:// invocation (user action), False in the service."""
    return bool(sys.argv) and str(sys.argv[0]).startswith('plugin://')


def _confirm_install():
    return xbmcgui.Dialog().yesno(
        'YTMusic - yt-dlp not found',
        'yt-dlp is required to play music but was not found on this system.\n\n'
        'Would you like to download and install it automatically?',
    )


def _get_resolver():
    """Return (method, path) for stream resolution."""
    global _resolve_method, _resolve_path, _resolve_cmd, _cache_seen
    if _resolve_method is None:
        _init_resolver()
        _cache_seen = _cache_mtime()
    elif _cache_mtime() != _cache_seen:
        # The background service lives for hours: follow along when a plugin
        # call has switched to another yt-dlp in the meantime.
        method, path, cmd = _load_cache()
        if method:
            _resolve_method, _resolve_path, _resolve_cmd = method, path, cmd
        _cache_seen = _cache_mtime()
    return _resolve_method, _resolve_path


# ── Keeping yt-dlp current ──
#
# YouTube regularly changes which player clients get usable stream URLs, and
# an old yt-dlp ends up handing out URLs that Kodi cannot play (HTTP 403 on
# open-ended Range requests) or none at all. PAPlayer then fails to create a
# decoder and on Windows Kodi exits with the "two concurrent busydialogs"
# logic error. So: always run the newest release, and never hand Kodi a URL
# we haven't verified it can open.

def ensure_latest_ytdlp(after_failure=False, force=False):
    """Switch to the newest official yt-dlp release if ours is older.

    Looks once a day; after a failed resolve at most every 10 minutes; always
    with force. Returns True when the yt-dlp in use has changed.
    """
    if not force and (not _auto_update_enabled() or _custom_path()):
        return False
    now = time.time()
    cache = _read_cache()
    if not force:
        if after_failure:
            if 0 <= now - cache.get('latest_attempt', 0) < FAILURE_CHECK_INTERVAL:
                return False
        elif 0 <= now - cache.get('latest_checked', 0) < VERSION_CHECK_INTERVAL:
            return False

    latest = _latest_release()
    cache = _read_cache()
    cache['latest_attempt'] = now
    if latest:
        cache.update({'latest_checked': now, 'latest': latest})
    _write_cache(cache)
    if not latest:
        return False

    method, _path = _get_resolver()
    current = _version_of(method, _resolve_cmd) if method else None
    current_key = _version_key(current)
    if current_key and current_key >= _version_key(latest):
        log('yt-dlp {} is current (latest release: {})'.format(current, latest))
        return False

    log('yt-dlp in use: {}, latest release: {} - installing it'.format(current, latest))
    new = _install_managed(latest)
    if not new:
        log('could not install yt-dlp {}; staying on {}'.format(latest, current))
        return False
    xbmcgui.Dialog().notification('YTMusic', 'Now using yt-dlp {}'.format(new),
                                  xbmcgui.NOTIFICATION_INFO, 5000)
    return True


def release_check_due():
    """True while today's look for a new yt-dlp release has not succeeded yet
    (e.g. the network was not up at boot) - the service then retries soon."""
    if not _auto_update_enabled() or _custom_path():
        return False
    return not 0 <= time.time() - _read_cache().get('latest_checked', 0) < VERSION_CHECK_INTERVAL


def update_hint():
    """Human-readable instruction for getting a current yt-dlp."""
    if _custom_path():
        return ('update the yt-dlp at your custom path, or clear '
                '"Custom Python path" in the add-on settings')
    if not _auto_update_enabled():
        return ('turn on "Keep yt-dlp up to date automatically" in the add-on '
                'settings (Advanced), or run  ' + PIP_UPDATE_HINT)
    return ('the add-on updates yt-dlp by itself - check the internet connection, '
            'or use "Update yt-dlp now" in the add-on settings (Advanced)')


def check_ytdlp_freshness(force=False):
    """Daily check, called by the background service: get the newest yt-dlp,
    and warn if we are stuck on a stale one. Returns the version in use."""
    ensure_latest_ytdlp(force=force)
    method, _path = _get_resolver()
    if not method:
        return None
    cache = _read_cache()
    if not force and 0 <= time.time() - cache.get('version_checked', 0) < VERSION_CHECK_INTERVAL:
        return cache.get('version')

    version = _version_of(method, _resolve_cmd)
    cache = _read_cache()
    cache.update({'version': version, 'version_checked': time.time()})
    _write_cache(cache)
    age = _version_age_days(version)
    log('yt-dlp version {} ({} days old)'.format(version, age))
    if age is not None and age > STALE_DAYS:
        xbmcgui.Dialog().notification(
            'YTMusic', 'yt-dlp {} is {} days old - update it'.format(version, age),
            xbmcgui.NOTIFICATION_WARNING, 8000)
    return version


def update_now():
    """Settings action: force a check/update and describe the result."""
    changed = ensure_latest_ytdlp(force=True)
    method, path = _get_resolver()
    if not method:
        return 'yt-dlp is not installed and could not be downloaded.\nCheck the internet connection.'
    version = _version_of(method, _resolve_cmd) or 'unknown'
    latest = _read_cache().get('latest') or 'unknown (offline?)'
    return '{}yt-dlp {} in use\nLatest release: {}\n{}'.format(
        'Updated. ' if changed else '', version, latest, ' '.join(_resolve_cmd or [path]))


def _probe_stream(url):
    """Check that Kodi will be able to open url. Returns 'ok', 'stale' or 'blocked'.

    Kodi's curl opens files with an open-ended "Range: bytes=0-". If that is
    refused (403) but a small bounded range works, the URL comes from a
    player client YouTube now restricts — i.e. yt-dlp is too old. Network
    hiccups during the probe are not held against the URL.
    """
    def fetch(rng):
        req = urllib.request.Request(url, headers={'Range': rng})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status

    try:
        fetch('bytes=0-')
        return 'ok'
    except urllib.error.HTTPError as e:
        if e.code != 403:
            log('probe: HTTP {} on open-ended range'.format(e.code))
            return 'blocked'
    except (urllib.error.URLError, OSError) as e:
        log('probe skipped: {}'.format(e))
        return 'ok'

    try:
        fetch('bytes=0-1023')
        log('probe: open-ended range refused but bounded range works -> stale yt-dlp')
        return 'stale'
    except urllib.error.HTTPError as e:
        log('probe: HTTP {} on bounded range too'.format(e.code))
        return 'blocked'
    except (urllib.error.URLError, OSError) as e:
        log('probe skipped: {}'.format(e))
        return 'ok'


# ── Stream resolution ──

def _check_prefetch_file(video_id):
    """Read the prefetch cache file if it matches the requested video_id."""
    try:
        with open(_PREFETCH_FILE, 'r') as f:
            cache = json.load(f)
        if cache.get('video_id') == video_id:
            age = time.time() - cache.get('timestamp', 0)
            if age < 300:  # Valid for 5 minutes
                log('Using pre-resolved stream for {}'.format(video_id))
                try:
                    os.remove(_PREFETCH_FILE)
                except OSError:
                    pass
                return cache['stream_url'], cache['info']
            else:
                log('Prefetch cache expired for {}'.format(video_id))
    except (IOError, ValueError, KeyError):
        pass
    return None


def _load_prefetch(video_id):
    """Check prefetch cache; if the service is still resolving, wait briefly.

    The wait is intentionally short and abort-interruptible so a user pressing
    Next again doesn't get stuck behind a blocking sleep inside Kodi's player
    thread. If the service hasn't finished in ~3s, we bail out and let the
    caller resolve directly — the service's result is simply discarded.
    """
    result = _check_prefetch_file(video_id)
    if result:
        return result

    # Check if the background service is currently resolving this video_id
    marker = _PREFETCH_FILE + '.resolving'
    try:
        with open(marker, 'r') as f:
            resolving_vid = f.read().strip()
    except IOError:
        return None

    if resolving_vid != video_id:
        return None

    log('Service is pre-resolving {} — waiting briefly...'.format(video_id))
    monitor = xbmc.Monitor()
    for _ in range(3):  # Wait up to ~3 seconds, abort-interruptible
        if monitor.waitForAbort(1):
            return None
        result = _check_prefetch_file(video_id)
        if result:
            return result
        if not os.path.isfile(marker):
            # Service finished but no cache — resolution must have failed
            break

    log('Prefetch wait timed out for {} — resolving directly'.format(video_id))
    return None


def get_stream_url(video_id, _skip_prefetch=False):
    """Resolve a stream URL using the best available method."""
    # Check if the background service already resolved this track
    if not _skip_prefetch:
        prefetch = _load_prefetch(video_id)
        if prefetch:
            return prefetch

    method, _path = _get_resolver()
    if not method:
        raise RuntimeError(
            'yt-dlp is needed to play music, but it was not found and could '
            'not be downloaded.\n'
            'Check the internet connection, or install it yourself:\n'
            '  ' + PIP_UPDATE_HINT + '\n'
            'A custom path can be set in the add-on settings (Advanced).'
        )

    url = 'https://music.youtube.com/watch?v={}'.format(video_id)
    log('Resolving stream for video_id={} (method={})'.format(video_id, method))

    try:
        return _resolve_checked(url)
    except RuntimeError as e:
        # Most failures mean YouTube changed something and yt-dlp has a fix
        # out: fetch the newest release now and try once more.
        log('Resolve failed: {}'.format(str(e).replace('\n', ' ')))
        if not ensure_latest_ytdlp(after_failure=True):
            raise
    log('Retrying video_id={} with the updated yt-dlp'.format(video_id))
    return _resolve_checked(url)


def _resolve_checked(url):
    """Resolve url and make sure Kodi will be able to open the result."""
    method, _path = _get_resolver()
    stream_url, info = _resolve(method, _resolve_cmd, url)
    status = _probe_stream(stream_url)
    if status == 'stale':
        raise RuntimeError(
            'YouTube no longer serves playable streams to yt-dlp {}.\n'
            'To fix: {}'.format(_version_of(method, _resolve_cmd) or 'unknown', update_hint()))
    if status == 'blocked':
        raise RuntimeError(
            'YouTube refused the stream URL (HTTP 403).\n'
            'A newer yt-dlp usually fixes this: {}'.format(update_hint()))
    return stream_url, info


def _resolve(method, cmd, url):
    if method == 'ytdlp_cli':
        return _resolve_via_cli(cmd, url)
    return _resolve_via_python(cmd, url)


def _error_summary(stderr):
    """The part of yt-dlp's stderr that says what went wrong - not the
    warnings printed before it (e.g. "your yt-dlp is older than 90 days")."""
    lines = [line.strip() for line in (stderr or '').splitlines() if line.strip()]
    for line in lines:
        pos = line.find('ERROR:')
        if pos != -1:
            return line[pos:][:300]
    return (lines[-1] if lines else 'no error output')[:300]


def _resolve_via_cli(cmd, url):
    """Resolve stream by running the yt-dlp program."""
    try:
        result = _run(list(cmd) + ['-f', 'bestaudio', '-j', '--no-playlist', url],
                      timeout=RESOLVE_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise RuntimeError('Stream resolution timed out.')
    except OSError as e:
        raise RuntimeError('Cannot run yt-dlp: {}'.format(e))

    if result.returncode != 0:
        log('yt-dlp CLI error: {}'.format(result.stderr[-600:]))
        raise RuntimeError('yt-dlp failed: {}'.format(_error_summary(result.stderr)))

    try:
        data = json.loads(result.stdout.strip())
    except (json.JSONDecodeError, ValueError):
        log('Bad yt-dlp output: {}'.format(result.stdout[:200]))
        raise RuntimeError('yt-dlp returned invalid output.')

    stream_url = data.get('url', '')
    if not stream_url:
        raise RuntimeError('No stream URL returned by yt-dlp.')

    info = {
        'url': stream_url,
        'title': data.get('title', ''),
        'artist': data.get('artist', data.get('uploader', '')),
        'duration': data.get('duration', 0),
        'bitrate': data.get('abr', 0),
    }

    log('Resolved: {} ({} bps)'.format(stream_url[:80], info.get('bitrate', '?')))
    return stream_url, info


def _resolve_via_python(cmd, url):
    """Resolve stream by calling yt-dlp as a Python module."""
    script = (
        'import yt_dlp, json, sys; '
        'ydl_opts = {"format": "bestaudio", "quiet": True, "no_warnings": True, "noplaylist": True}; '
        'ydl = yt_dlp.YoutubeDL(ydl_opts); '
        'info = ydl.extract_info(sys.argv[1], download=False); '
        'print(json.dumps({"url": info.get("url",""), "title": info.get("title",""), '
        '"artist": info.get("artist", info.get("uploader","")), '
        '"duration": info.get("duration",0), '
        '"bitrate": info.get("abr",0)}))'
    )

    try:
        result = _run(list(cmd) + ['-c', script, url], timeout=RESOLVE_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise RuntimeError('Stream resolution timed out.')
    except OSError as e:
        raise RuntimeError('Cannot run Python: {}'.format(e))

    if result.returncode != 0:
        log('yt-dlp error: {}'.format(result.stderr[-600:]))
        raise RuntimeError('yt-dlp failed: {}'.format(_error_summary(result.stderr)))

    try:
        info = json.loads(result.stdout.strip())
    except (json.JSONDecodeError, ValueError):
        log('Bad yt-dlp output: {}'.format(result.stdout[:200]))
        raise RuntimeError('yt-dlp returned invalid output.')

    stream_url = info.get('url', '')
    if not stream_url:
        raise RuntimeError('No stream URL returned by yt-dlp.')

    log('Resolved: {} ({} bps)'.format(stream_url[:80], info.get('bitrate', '?')))
    return stream_url, info
