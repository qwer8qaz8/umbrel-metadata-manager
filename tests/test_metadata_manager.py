import asyncio
from pathlib import Path
from app.library import apply_metadata, build_nfo_xml, sanitize_filename, scan_library


def test_sanitize_filename():
    assert sanitize_filename('Harry: Potter / Part 1?') == "Harry Potter Part 1"


def test_build_nfo_xml():
    xml = build_nfo_xml("movie", "Test Movie", "2024", "A plot", source="tmdb", source_id="123")
    assert "<title>Test Movie</title>" in xml
    assert "<year>2024</year>" in xml
    assert "<plot>A plot</plot>" in xml
    assert 'type="tmdb"' in xml


def test_scan_and_apply_rename(tmp_path: Path):
    movie_dir = tmp_path / "Movies" / "UNKNOWN_DISC"
    movie_dir.mkdir(parents=True)
    mkv = movie_dir / "UNKNOWN_DISC.mkv"
    mkv.write_bytes(b"fake-mkv")

    found = scan_library(str(tmp_path))
    assert len(found) == 1
    assert found[0]["id"] == "Movies/UNKNOWN_DISC"
    assert found[0]["has_nfo"] is False

    res = asyncio.run(
        apply_metadata(
            media_dir=str(tmp_path),
            item_id="Movies/UNKNOWN_DISC",
            title="Harry Potter",
            year="2001",
            overview="Wizard",
            source="tmdb",
            source_id="671",
            rename_folder=True,
        )
    )
    assert res["ok"] is True
    assert res["new_id"] == "Movies/Harry Potter (2001)"
    renamed_dir = tmp_path / "Movies" / "Harry Potter (2001)"
    assert (renamed_dir / "movie.nfo").exists()
    assert (renamed_dir / "Harry Potter (2001).mkv").exists()
