import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
import httpx

CATEGORIES = {
    "Movies": "movie",
    "TV": "tv",
    "Music": "music",
    "Home Videos": "home_video",
}

VIDEO_EXTS = {".mkv", ".mp4", ".m4v", ".avi", ".mov"}
AUDIO_EXTS = {".mp3", ".flac", ".m4a", ".ogg", ".wav"}


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "", name).strip()
    return re.sub(r"\s+", " ", cleaned) or "Untitled"


def probe_streams(file_path: Path) -> dict:
    try:
        res = subprocess.run(
            [
                "ffprobe",
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_streams",
                "-show_format",
                str(file_path),
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode != 0:
            return {}
        data = json.loads(res.stdout)
        streams = data.get("streams", [])
        video = next((s for s in streams if s.get("codec_type") == "video"), None)
        audios = [s for s in streams if s.get("codec_type") == "audio"]
        subs = [s for s in streams if s.get("codec_type") == "subtitle"]
        return {
            "duration_sec": int(float((data.get("format") or {}).get("duration") or 0)),
            "resolution": f"{video.get('width')}x{video.get('height')}" if video else "",
            "video_codec": video.get("codec_name", "") if video else "",
            "audio_tracks": [
                {
                    "codec": a.get("codec_name", ""),
                    "channels": a.get("channels", 0),
                    "lang": (a.get("tags") or {}).get("language", "und"),
                }
                for a in audios
            ],
            "subtitle_tracks": [
                {
                    "codec": s.get("codec_name", ""),
                    "lang": (s.get("tags") or {}).get("language", "und"),
                }
                for s in subs
            ],
        }
    except Exception:
        return {}


def scan_library(media_dir: str) -> list[dict]:
    root = Path(media_dir)
    items: list[dict] = []
    if not root.exists():
        return items

    for folder_name, media_type in CATEGORIES.items():
        cat_dir = root / folder_name
        if not cat_dir.exists():
            continue
        for entry in sorted(cat_dir.iterdir()):
            if not entry.is_dir():
                continue
            files = sorted(p for p in entry.iterdir() if p.is_file())
            media_files = [
                f for f in files if f.suffix.lower() in (VIDEO_EXTS | AUDIO_EXTS)
            ]
            if not media_files:
                continue
            nfo_file = next((f for f in files if f.suffix.lower() == ".nfo"), None)
            poster_file = next(
                (f for f in files if f.name.lower() in {"poster.jpg", "poster.png", "folder.jpg", "cover.jpg"}),
                None,
            )
            total_bytes = sum(f.stat().st_size for f in media_files)
            items.append({
                "id": f"{folder_name}/{entry.name}",
                "category": folder_name,
                "media_type": media_type,
                "folder_name": entry.name,
                "folder_path": str(entry),
                "files": [f.name for f in media_files],
                "size_mb": round(total_bytes / (1024 * 1024), 1),
                "has_nfo": nfo_file is not None,
                "has_poster": poster_file is not None,
            })
    return items


def build_nfo_xml(media_type: str, title: str, year: str = "", overview: str = "", artist: str = "", source: str = "", source_id: str = "") -> str:
    tag = "tvshow" if media_type == "tv" else ("album" if media_type == "music" else "movie")
    root = ET.Element(tag)
    ET.SubElement(root, "title").text = title
    if year:
        ET.SubElement(root, "year").text = str(year)
    if overview:
        ET.SubElement(root, "plot").text = overview
    if artist and media_type == "music":
        ET.SubElement(root, "artist").text = artist
    if source and source_id:
        uid = ET.SubElement(root, "uniqueid", {"type": source, "default": "true"})
        uid.text = str(source_id)
    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="utf-8" standalone="yes"?>\n' + ET.tostring(root, encoding="unicode")


async def apply_metadata(
    media_dir: str,
    item_id: str,
    title: str,
    year: str = "",
    overview: str = "",
    artist: str = "",
    poster_url: str = "",
    source: str = "",
    source_id: str = "",
    rename_folder: bool = True,
) -> dict:
    root = Path(media_dir).resolve()
    target_dir = (root / item_id).resolve()
    if not str(target_dir).startswith(str(root)) or not target_dir.is_dir():
        raise ValueError("Invalid library item path")

    category = item_id.split("/", 1)[0]
    media_type = CATEGORIES.get(category, "movie")

    nfo_name = "tvshow.nfo" if media_type == "tv" else ("album.nfo" if media_type == "music" else "movie.nfo")
    nfo_xml = build_nfo_xml(media_type, title, year, overview, artist, source, source_id)
    (target_dir / nfo_name).write_text(nfo_xml, encoding="utf-8")

    poster_saved = False
    if poster_url:
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
                r = await client.get(poster_url)
                if r.status_code == 200 and r.content:
                    poster_filename = "folder.jpg" if media_type == "music" else "poster.jpg"
                    (target_dir / poster_filename).write_bytes(r.content)
                    poster_saved = True
        except Exception:
            pass

    new_folder_path = target_dir
    if rename_folder:
        clean_title = sanitize_filename(title)
        if media_type == "music" and artist:
            folder_label = sanitize_filename(f"{artist} - {clean_title}" + (f" ({year})" if year else ""))
        else:
            folder_label = sanitize_filename(f"{clean_title} ({year})" if year else clean_title)

        desired_dir = target_dir.parent / folder_label
        if desired_dir != target_dir and not desired_dir.exists():
            video_files = [f for f in target_dir.iterdir() if f.is_file() and f.suffix.lower() in VIDEO_EXTS]
            if media_type in {"movie", "home_video"} and len(video_files) == 1:
                vf = video_files[0]
                vf.rename(target_dir / f"{folder_label}{vf.suffix.lower()}")
            shutil.move(str(target_dir), str(desired_dir))
            new_folder_path = desired_dir

    return {
        "ok": True,
        "new_id": f"{category}/{new_folder_path.name}",
        "folder_path": str(new_folder_path),
        "nfo_written": nfo_name,
        "poster_saved": poster_saved,
    }
