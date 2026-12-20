import httpx

USER_AGENT = "UmbrelMetadataManager/1.0 (https://github.com/qwer8qaz8/umbrel-metadata-manager)"


async def search_tmdb(query: str, media_type: str = "movie", api_key: str = "") -> list[dict]:
    if not api_key:
        return []
    endpoint = "tv" if media_type == "tv" else "movie"
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(
            f"https://api.themoviedb.org/3/search/{endpoint}",
            params={"api_key": api_key, "query": query},
        )
        if r.status_code != 200:
            return []
        results = []
        for item in r.json().get("results", [])[:10]:
            title = item.get("title") or item.get("name") or ""
            date = item.get("release_date") or item.get("first_air_date") or ""
            year = date[:4] if len(date) >= 4 else ""
            poster = f"https://image.tmdb.org/t/p/w500{item['poster_path']}" if item.get("poster_path") else ""
            results.append({
                "source": "tmdb",
                "id": str(item.get("id", "")),
                "title": title,
                "year": year,
                "overview": item.get("overview", ""),
                "poster_url": poster,
                "media_type": "tv" if endpoint == "tv" else "movie",
            })
        return results


async def search_tvmaze(query: str) -> list[dict]:
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get("https://api.tvmaze.com/search/shows", params={"q": query})
        if r.status_code != 200:
            return []
        results = []
        for row in r.json()[:10]:
            show = row.get("show") or {}
            premiered = show.get("premiered") or ""
            year = premiered[:4] if len(premiered) >= 4 else ""
            img = (show.get("image") or {}).get("medium") or (show.get("image") or {}).get("original") or ""
            summary = (show.get("summary") or "").replace("<p>", "").replace("</p>", "").replace("<b>", "").replace("</b>", "")
            results.append({
                "source": "tvmaze",
                "id": str(show.get("id", "")),
                "title": show.get("name", ""),
                "year": year,
                "overview": summary,
                "poster_url": img,
                "media_type": "tv",
            })
        return results


async def search_itunes(query: str, media_type: str = "movie") -> list[dict]:
    entity = "album" if media_type == "music" else ("tvSeason" if media_type == "tv" else "movie")
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(
            "https://itunes.apple.com/search",
            params={"term": query, "entity": entity, "limit": 10},
        )
        if r.status_code != 200:
            return []
        results = []
        for item in r.json().get("results", []):
            title = item.get("collectionName") or item.get("trackName") or ""
            artist = item.get("artistName", "")
            date = item.get("releaseDate") or ""
            year = date[:4] if len(date) >= 4 else ""
            art = (item.get("artworkUrl100") or "").replace("100x100bb", "600x600bb")
            results.append({
                "source": "itunes",
                "id": str(item.get("collectionId") or item.get("trackId") or ""),
                "title": title,
                "artist": artist,
                "year": year,
                "overview": item.get("longDescription") or item.get("shortDescription") or item.get("primaryGenreName") or "",
                "poster_url": art,
                "media_type": media_type,
            })
        return results


async def search_musicbrainz(query: str) -> list[dict]:
    async with httpx.AsyncClient(timeout=10, headers={"User-Agent": USER_AGENT}) as client:
        r = await client.get(
            "https://musicbrainz.org/ws/2/release/",
            params={"query": query, "fmt": "json", "limit": 8},
        )
        if r.status_code != 200:
            return []
        results = []
        for rel in r.json().get("releases", []):
            mbid = rel.get("id", "")
            title = rel.get("title", "")
            credits = rel.get("artist-credit") or []
            artist = "".join(c.get("name", "") + c.get("joinphrase", "") for c in credits).strip()
            date = rel.get("date") or ""
            year = date[:4] if len(date) >= 4 else ""
            cover = f"https://coverartarchive.org/release/{mbid}/front-500" if mbid else ""
            results.append({
                "source": "musicbrainz",
                "id": mbid,
                "title": title,
                "artist": artist,
                "year": year,
                "overview": f"{artist} ({year})" if artist else year,
                "poster_url": cover,
                "media_type": "music",
            })
        return results


async def search_all(query: str, media_type: str = "movie", tmdb_api_key: str = "") -> list[dict]:
    if not query.strip():
        return []
    results: list[dict] = []
    if media_type == "music":
        results.extend(await search_musicbrainz(query))
        results.extend(await search_itunes(query, "music"))
    elif media_type == "tv":
        if tmdb_api_key:
            results.extend(await search_tmdb(query, "tv", tmdb_api_key))
        results.extend(await search_tvmaze(query))
        results.extend(await search_itunes(query, "tv"))
    else:
        if tmdb_api_key:
            results.extend(await search_tmdb(query, "movie", tmdb_api_key))
        results.extend(await search_itunes(query, "movie"))
    return results
