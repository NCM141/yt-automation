"""
footage_fetcher.py
Downloads stock video clips from Pexels/Pixabay, OR generates free AI visuals
using Pollinations.ai (no API key required) and converts them to MP4 via FFmpeg.
"""

import requests
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

import config


# ── Pexels ────────────────────────────────────────────────────────────────────

def _search_pexels(query: str) -> Optional[str]:
    """Return a download URL for the best matching Pexels video clip."""
    key = getattr(config, "PEXELS_API_KEY", "")
    if not key:
        raise ValueError("PEXELS_API_KEY not set in config.py")

    url = "https://api.pexels.com/videos/search"
    params = {
        "query": query,
        "orientation": config.FOOTAGE_ORIENTATION,
        "size": "medium",
        "per_page": 5,
        "page": 1,
    }
    headers = {"Authorization": key}

    resp = requests.get(url, params=params, headers=headers, timeout=15)
    resp.raise_for_status()
    data = resp.json()

    videos = data.get("videos", [])
    if not videos:
        return None

    for video in videos:
        duration = video.get("duration", 0)
        if duration < config.FOOTAGE_MIN_DURATION:
            continue
        files = video.get("video_files", [])
        for quality in ["hd", "sd"]:
            for f in files:
                if f.get("quality") == quality and f.get("link"):
                    return f["link"]

    try:
        return videos[0]["video_files"][0]["link"]
    except (IndexError, KeyError):
        return None


# ── Pixabay ───────────────────────────────────────────────────────────────────

def _search_pixabay(query: str) -> Optional[str]:
    """Return a download URL for the best matching Pixabay video clip."""
    key = getattr(config, "PIXABAY_API_KEY", "")
    if not key:
        raise ValueError("PIXABAY_API_KEY not set in config.py")

    url = "https://pixabay.com/api/videos/"
    params = {
        "key": key,
        "q": query,
        "video_type": "film",
        "orientation": config.FOOTAGE_ORIENTATION,
        "per_page": 5,
        "safesearch": "true",
        "min_duration": config.FOOTAGE_MIN_DURATION,
    }

    resp = requests.get(url, params=params, timeout=15)
    resp.raise_for_status()
    data = resp.json()

    hits = data.get("hits", [])
    if not hits:
        return None

    for hit in hits:
        videos = hit.get("videos", {})
        for size in ["large", "medium", "small", "tiny"]:
            v = videos.get(size, {})
            if v.get("url"):
                return v["url"]

    return None


# ── Pollinations.ai (Free, No API Key) ────────────────────────────────────────

def _fetch_pollinations_clip(query: str, out_path: Path) -> Optional[Path]:
    """Generate a vertical AI image via Pollinations.ai and convert it to an MP4 clip."""
    prompt = urllib.parse.quote(f"{query}, cinematic lighting, high quality, vertical composition")
    # 1080x1920 for vertical Shorts
    img_url = f"https://image.pollinations.ai/prompt/{prompt}?width=1080&height=1920&nologo=true"
    tmp_img = out_path.with_suffix(".jpg")

    print(f"      Generating free AI visual via Pollinations: '{query}'")
    headers = {"User-Agent": "Mozilla/5.0"}
    req = urllib.request.Request(img_url, headers=headers)
    with urllib.request.urlopen(req, timeout=60) as response:
        with open(tmp_img, "wb") as f:
            f.write(response.read())

    # Convert static image into a looping MP4 video clip using FFmpeg
    duration = str(max(getattr(config, "FOOTAGE_MIN_DURATION", 6), 6))
    cmd = [
        "ffmpeg", "-y",
        "-loop", "1",
        "-i", str(tmp_img),
        "-c:v", "libx264",
        "-t", duration,
        "-pix_fmt", "yuv420p",
        "-vf", "scale=1080:1920",
        str(out_path),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    if tmp_img.exists():
        tmp_img.unlink()

    return out_path


# ── Downloader ────────────────────────────────────────────────────────────────

def _download(url: str, out_path: Path) -> Path:
    """Download a video URL to disk with a progress indicator."""
    headers = {"User-Agent": "Mozilla/5.0"}
    req = urllib.request.Request(url, headers=headers)

    with urllib.request.urlopen(req, timeout=60) as response:
        total = int(response.headers.get("Content-Length", 0))
        downloaded = 0
        chunk_size = 1024 * 256

        with open(out_path, "wb") as f:
            while True:
                chunk = response.read(chunk_size)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if total:
                    pct = int(downloaded / total * 100)
                    print(f"\r        Downloading... {pct}%", end="", flush=True)

    print()
    return out_path


# ── Public API ────────────────────────────────────────────────────────────────

def fetch_clip(query: str, out_path: Path) -> Optional[Path]:
    """
    Fetch one stock video clip for the given query.
    Tries FOOTAGE_PREFER, then FOOTAGE_FALLBACK, and finally falls back
    to free Pollinations.ai visuals (no API key required).
    """
    prefer = getattr(config, "FOOTAGE_PREFER", "pexels").lower()
    fallback = getattr(config, "FOOTAGE_FALLBACK", "pixabay").lower()

    sources = {
        "pexels": _search_pexels,
        "pixabay": _search_pixabay,
    }

    for source_name in [prefer, fallback]:
        if source_name not in sources:
            continue
        try:
            print(f"      Searching {source_name}: '{query}'")
            video_url = sources[source_name](query)
            if video_url:
                print("        Found clip. Downloading...")
                return _download(video_url, out_path)
            else:
                print(f"        No results on {source_name}, trying fallback...")
        except Exception as e:
            print(f"        {source_name} error: {e} — trying fallback...")

    # Final free fallback: Pollinations.ai (no API key needed)
    try:
        return _fetch_pollinations_clip(query, out_path)
    except Exception as e:
        print(f"        Pollinations error: {e} — will use static slide.")

    return None


def fetch_all_clips(script: dict, job_dir: Path) -> list[Optional[Path]]:
    """
    Download/generate one clip per script point + intro + outro.
    """
    footage_dir = job_dir / "footage"
    footage_dir.mkdir(exist_ok=True)

    clips = []

    intro_query = script["points"][0]["footage_query"]
    intro_path = footage_dir / "intro.mp4"
    clips.append(fetch_clip(intro_query, intro_path))

    for i, point in enumerate(script["points"]):
        query = point.get("footage_query", point["heading"])
        out_path = footage_dir / f"point_{i+1}.mp4"
        clips.append(fetch_clip(query, out_path))

    outro_path = footage_dir / "outro.mp4"
    clips.append(fetch_clip("cinematic sky timelapse", outro_path))

    return clips
