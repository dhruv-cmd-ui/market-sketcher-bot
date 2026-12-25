"""Stock footage for the FII/DII Short's moving background.

Sources, tried in order (first one that yields a clip wins):
  1. assets/stock_footage/  -- clips you downloaded by hand (only when the bot runs on your own
     PC: the folder is gitignored, because stock licences forbid redistributing the files and
     the repo is public). Each clip is reused only after all others.
  2. Pixabay API  -- PIXABAY_API_KEY (free, instant: https://pixabay.com/api/docs/).
  3. Pexels API   -- PEXELS_API_KEY (https://www.pexels.com/api/).
Pixabay's and Pexels' licences allow free commercial use without attribution. Without any
source, or if anything fails, callers fall back to the composition's animated backgrounds --
this must never block a post.
"""
import json
import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

import requests

import config
import history_store

logger = logging.getLogger(__name__)

LOCAL_DIR = config.BASE_DIR / "assets" / "stock_footage"
_USED_KEY = "stock_videos_used"  # ids / file names already used, so a clip never repeats soon
_MAX_BYTES = 60 * 1024 * 1024
_VIDEO_EXT = (".mp4", ".mov", ".webm", ".m4v")


def _duration(path: Path) -> float | None:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        out = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                             capture_output=True, text=True, timeout=30)
        return float(json.loads(out.stdout)["format"]["duration"])
    except Exception:
        return None


def _remember(key: str) -> None:
    used = history_store.get_value(_USED_KEY) or []
    history_store.set_value(_USED_KEY, ([u for u in used if u != key] + [key])[-300:])


def _download(url: str, out: Path) -> None:
    with requests.get(url, stream=True, timeout=90) as dl:
        dl.raise_for_status()
        size = 0
        with open(out, "wb") as fh:
            for chunk in dl.iter_content(1 << 16):
                size += len(chunk)
                if size > _MAX_BYTES:
                    raise RuntimeError("stock clip too large")
                fh.write(chunk)


def _from_local(min_seconds: float) -> str | None:
    if not LOCAL_DIR.is_dir():
        return None
    clips = sorted(p for p in LOCAL_DIR.iterdir() if p.suffix.lower() in _VIDEO_EXT)
    if not clips:
        return None
    used = history_store.get_value(_USED_KEY) or []
    # Least recently used first; never-used clips (not in history) come before all others.
    order = {k: i for i, k in enumerate(used)}
    for clip in sorted(clips, key=lambda p: order.get(f"local:{p.name}", -1)):
        d = _duration(clip)
        if d is not None and d < min_seconds:
            continue
        _remember(f"local:{clip.name}")
        logger.info("Stock background: local clip %s", clip.name)
        return str(clip)
    return None


def _from_pixabay(query: str, min_seconds: float) -> str | None:
    if not config.PIXABAY_API_KEY:
        return None
    used = set(history_store.get_value(_USED_KEY) or [])
    resp = requests.get("https://pixabay.com/api/videos/", timeout=20, params={
        "key": config.PIXABAY_API_KEY, "q": query, "per_page": 50, "safesearch": "true", "video_type": "film"})
    resp.raise_for_status()
    hits = [h for h in resp.json().get("hits", []) if f"pixabay:{h['id']}" not in used
            and (h.get("duration") or 0) >= min_seconds]
    # Portrait clips need no cropping; landscape ones are centre-cropped to 9:16 by the composition.
    hits.sort(key=lambda h: 0 if (h["videos"].get("medium", {}).get("height", 0) > h["videos"].get("medium", {}).get("width", 1)) else 1)
    for h in hits:
        files = [f for f in h["videos"].values() if f.get("url") and min(f.get("width", 0), f.get("height", 0)) >= 720
                 and (f.get("size") or 0) <= _MAX_BYTES]
        if not files:
            continue
        f = min(files, key=lambda f: f["width"] * f["height"])
        out = Path(tempfile.gettempdir()) / f"pixabay_{h['id']}.mp4"
        _download(f["url"], out)
        _remember(f"pixabay:{h['id']}")
        logger.info("Stock background: Pixabay video %s (%s) for %r", h["id"], h.get("pageURL"), query)
        return str(out)
    return None


def _from_pexels(query: str, min_seconds: float) -> str | None:
    if not config.PEXELS_API_KEY:
        return None
    used = set(history_store.get_value(_USED_KEY) or [])
    resp = requests.get("https://api.pexels.com/videos/search", headers={"Authorization": config.PEXELS_API_KEY},
                        timeout=20, params={"query": query, "orientation": "portrait", "per_page": 40})
    resp.raise_for_status()
    for video in resp.json().get("videos", []):
        if f"pexels:{video['id']}" in used or (video.get("duration") or 0) < min_seconds:
            continue
        files = [f for f in video.get("video_files", []) if f.get("file_type") == "video/mp4"
                 and (f.get("height") or 0) > (f.get("width") or 0) and (f.get("width") or 0) >= 720]
        if not files:
            continue
        f = min(files, key=lambda f: f["width"] * f["height"])
        out = Path(tempfile.gettempdir()) / f"pexels_{video['id']}.mp4"
        _download(f["link"], out)
        _remember(f"pexels:{video['id']}")
        logger.info("Stock background: Pexels video %s (%s) for %r", video["id"], video.get("url"), query)
        return str(out)
    return None


def fetch_background(query: str, min_seconds: float) -> str | None:
    """Returns a local video path lasting at least `min_seconds`, or None (use animated bg)."""
    for source in (lambda: _from_local(min_seconds), lambda: _from_pixabay(query, min_seconds),
                   lambda: _from_pexels(query, min_seconds)):
        try:
            path = source()
            if path:
                return path
        except Exception:
            logger.warning("Stock background source failed; trying the next one.", exc_info=True)
    return None
