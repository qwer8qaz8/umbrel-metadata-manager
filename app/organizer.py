"""Drop-folder auto-organizer for Metadata Manager."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from app.library import sanitize_filename

VIDEO_EXTS = {".mkv", ".mp4", ".m4v", ".avi", ".mov"}
AUDIO_EXTS = {".flac", ".mp3", ".m4a", ".wav"}
SIDECAR_EXTS = {".srt", ".ass", ".vtt", ".sub", ".idx", ".nfo", ".jpg", ".jpeg", ".png"}
IGNORE_EXTS = {".part", ".tmp", ".crdownload", ".!ut"}


def parse_media_name(name: str) -> dict:
    """Infer category (Movies/TV) and clean title/year/season from a file or folder name."""
    stem = Path(name).stem if Path(name).suffix.lower() in (VIDEO_EXTS | AUDIO_EXTS) else name
    tv_match = re.search(r"(?i)(?:^|[\s._-])S(\d{1,2})E\d{1,2}", stem)
    if tv_match:
        season = int(tv_match.group(1))
        raw_title = stem[: tv_match.start()]
        title = sanitize_filename(re.sub(r"[._]+", " ", raw_title).strip(" -_")) or "Unknown Show"
        return {"category": "TV", "title": title, "season": season, "folder_name": title}

    season_match = re.search(r"(?i)\bSeason\s*(\d{1,2})\b", stem)
    if season_match:
        season = int(season_match.group(1))
        raw_title = stem[: season_match.start()]
        title = sanitize_filename(re.sub(r"[._]+", " ", raw_title).strip(" -_")) or "Unknown Show"
        return {"category": "TV", "title": title, "season": season, "folder_name": title}

    year_match = re.search(r"[\(\[\s._-](\d{4})[\)\]\s._-]?$", stem)
    year = ""
    raw_title = stem
    if year_match and 1900 <= int(year_match.group(1)) <= 2099:
        year = year_match.group(1)
        raw_title = stem[: year_match.start()]
    title = sanitize_filename(re.sub(r"[._]+", " ", raw_title).strip(" -_")) or "Unknown Movie"
    folder_name = f"{title} ({year})" if year else title
    return {"category": "Movies", "title": title, "year": year, "folder_name": folder_name}


def scan_drop_folder(drop_dir: str) -> list[dict]:
    """List top-level pending items in the drop folder."""
    root = Path(drop_dir)
    if not root.exists():
        return []
    pending = []
    for entry in sorted(root.iterdir()):
        if entry.name.startswith(".") or entry.suffix.lower() in IGNORE_EXTS:
            continue
        pending.append({
            "name": entry.name,
            "is_dir": entry.is_dir(),
        })
    return pending


def _unique_dest(dest: Path) -> Path:
    if not dest.exists():
        return dest
    stem, suffix = dest.stem, dest.suffix
    idx = 2
    while True:
        candidate = dest.with_name(f"{stem} ({idx}){suffix}")
        if not candidate.exists():
            return candidate
        idx += 1


def _move_folder_contents(src_dir: Path, target_dir: Path) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    for item in list(src_dir.iterdir()):
        if item.name.startswith(".") or item.suffix.lower() in IGNORE_EXTS:
            continue
        dest = _unique_dest(target_dir / item.name)
        shutil.move(str(item), str(dest))
    try:
        if not any(src_dir.iterdir()):
            src_dir.rmdir()
    except OSError:
        pass


def _organize_dir(src_dir: Path, media_root: Path, moves: list[dict]) -> None:
    children = [c for c in sorted(src_dir.iterdir()) if not c.name.startswith(".") and c.suffix.lower() not in IGNORE_EXTS]
    if not children:
        return

    direct_videos = [c for c in children if c.is_file() and c.suffix.lower() in VIDEO_EXTS]
    direct_audio = [c for c in children if c.is_file() and c.suffix.lower() in AUDIO_EXTS]
    subdirs = [c for c in children if c.is_dir()]

    # If user dropped a wrapper/temp folder containing movie/show subfolders, unwrap them
    if not direct_videos and not direct_audio and subdirs:
        for sub in subdirs:
            _organize_dir(sub, media_root, moves)
        try:
            if not any(src_dir.iterdir()):
                src_dir.rmdir()
        except OSError:
            pass
        return

    if direct_videos:
        parsed = parse_media_name(src_dir.name)
        if parsed["category"] == "TV":
            target_dir = media_root / "TV" / parsed["title"] / f"Season {parsed['season']:02d}"
        else:
            target_dir = media_root / "Movies" / parsed["folder_name"]
        _move_folder_contents(src_dir, target_dir)
        moves.append({"source": src_dir.name, "destination": str(target_dir.relative_to(media_root)), "category": parsed["category"]})
        return

    if direct_audio:
        target_dir = media_root / "Music" / sanitize_filename(src_dir.name)
        _move_folder_contents(src_dir, target_dir)
        moves.append({"source": src_dir.name, "destination": str(target_dir.relative_to(media_root)), "category": "Music"})


def organize_drop_folder(drop_dir: str, media_dir: str) -> list[dict]:
    """Move and organize media files/folders from drop_dir into media_dir."""
    drop_root = Path(drop_dir)
    media_root = Path(media_dir)
    if not drop_root.exists():
        return []
    media_root.mkdir(parents=True, exist_ok=True)
    moves: list[dict] = []

    for entry in sorted(drop_root.iterdir()):
        if entry.name.startswith(".") or entry.suffix.lower() in IGNORE_EXTS:
            continue
        if entry.is_dir():
            _organize_dir(entry, media_root, moves)
        elif entry.is_file() and entry.suffix.lower() in VIDEO_EXTS:
            parsed = parse_media_name(entry.name)
            if parsed["category"] == "TV":
                target_dir = media_root / "TV" / parsed["title"] / f"Season {parsed['season']:02d}"
            else:
                target_dir = media_root / "Movies" / parsed["folder_name"]
            target_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(entry), str(_unique_dest(target_dir / entry.name)))
            # Move matching sidecar files (e.g. .srt, .nfo)
            for side in list(drop_root.glob(f"{entry.stem}.*")):
                if side.is_file() and side.suffix.lower() in SIDECAR_EXTS:
                    shutil.move(str(side), str(_unique_dest(target_dir / side.name)))
            moves.append({"source": entry.name, "destination": str(target_dir.relative_to(media_root)), "category": parsed["category"]})
        elif entry.is_file() and entry.suffix.lower() in AUDIO_EXTS:
            target_dir = media_root / "Music" / "Unsorted"
            target_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(entry), str(_unique_dest(target_dir / entry.name)))
            moves.append({"source": entry.name, "destination": str(target_dir.relative_to(media_root)), "category": "Music"})

    return moves
