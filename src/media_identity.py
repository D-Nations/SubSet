import re
from pathlib import Path

from src.models import TranslationContext

_EPISODE_RE = re.compile(
    r"(?P<title>.*?)"
    r"(?:^|[.\s_\-\[]+)"
    r"(?P<episode>"
    r"[Ss](?P<s1>\d+)[Ee](?P<e1>\d+)"
    r"|(?P<s2>\d+)[xX](?P<e2>\d+)"
    r")",
    re.IGNORECASE,
)
_SEASON_EPISODE_ONLY_RE = re.compile(r"^(?:Season\s*)?(?P<season>\d{1,2})[\\/](?P<episode>\d{1,2})$")
_MOVIE_YEAR_RE = re.compile(r"(?P<title>.+?)[.\s_]+\((?P<year>\d{4})\)", re.IGNORECASE)
_YEAR_RE = re.compile(r"(?:^|[.\s_\-\[(])(?P<year>19\d{2}|20\d{2})(?:$|[.\s_\-\])])")
_IMDB_RE = re.compile(r"\btt\d{7,10}\b", re.IGNORECASE)
_TVDB_RE = re.compile(r"\b(?:tvdb(?:id)?|thetvdb)[-_\s:]*(?P<id>\d+)\b", re.IGNORECASE)
_TMDB_RE = re.compile(r"\b(?:tmdb(?:id)?|themoviedb)[-_\s:]*(?P<id>\d+)\b", re.IGNORECASE)
_BRACKET_RE = re.compile(r"[\[{(][^\]})]*[\]})]")
_QUALITY_TAG_RE = re.compile(
    r"\b(?:"
    r"2160p|1080p|720p|480p|4k|uhd|hdr|hdr10|dv|dolby|web[-_. ]?dl|webrip|bluray|bdrip|hdtv|"
    r"x264|x265|h\.?264|h\.?265|hevc|av1|aac|ac3|eac3|dts|truehd|atmos|proper|repack|extended|"
    r"remux|multi|internal"
    r")\b",
    re.IGNORECASE,
)


def _external_ids(text: str) -> list[str]:
    ids: list[str] = []
    ids.extend(match.group(0).lower() for match in _IMDB_RE.finditer(text))
    ids.extend(f"TVDB {match.group('id')}" for match in _TVDB_RE.finditer(text))
    ids.extend(f"TMDB {match.group('id')}" for match in _TMDB_RE.finditer(text))
    return ids


def _strip_external_ids(text: str) -> str:
    text = _IMDB_RE.sub(" ", text)
    text = _TVDB_RE.sub(" ", text)
    return _TMDB_RE.sub(" ", text)


def _clean_title(text: str) -> str:
    text = _strip_external_ids(text)
    text = _BRACKET_RE.sub(" ", text)
    text = _QUALITY_TAG_RE.sub(" ", text)
    text = re.sub(r"[._]+", " ", text)
    text = re.sub(r"\s+-\s+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip(" -")


def _title_from_id_directory(path: Path) -> tuple[str, list[str], Path | None]:
    for part_path in [path.parent, *path.parents]:
        ids = _external_ids(part_path.name)
        if ids:
            return _clean_title(part_path.name), ids, part_path
    return "", [], None


def _episode_from_path(path: Path) -> tuple[int | None, int | None, str]:
    for value in (path.stem, *[p.name for p in path.parents]):
        match = _EPISODE_RE.search(value)
        if match:
            season = int(match.group("s1") or match.group("s2"))
            episode = int(match.group("e1") or match.group("e2"))
            return season, episode, f"S{season:02d}E{episode:02d}"

    parent_parts = [p.name for p in path.parents]
    for season_part, episode_part in zip(parent_parts, parent_parts[1:]):
        match = _SEASON_EPISODE_ONLY_RE.match(f"{season_part}/{episode_part}")
        if match:
            season = int(match.group("season"))
            episode = int(match.group("episode"))
            return season, episode, f"S{season:02d}E{episode:02d}"

    return None, None, ""


def _movie_title_from_path(path: Path) -> tuple[str, str]:
    for value in (path.parent.name, path.stem):
        match = _MOVIE_YEAR_RE.search(value)
        if match:
            return _clean_title(match.group("title")), match.group("year")
        match = _YEAR_RE.search(value)
        if match:
            return _clean_title(value[: match.start("year")]), match.group("year")
    return "", ""


def _fallback_show_title(path: Path) -> str:
    match = _EPISODE_RE.search(path.stem)
    if match and match.group("title").strip(" ._-"):
        return _clean_title(match.group("title"))

    for parent in path.parents:
        name = parent.name
        if re.fullmatch(r"Season\s+\d+|S\d+", name, re.IGNORECASE):
            continue
        cleaned = _clean_title(name)
        if cleaned:
            return cleaned
    return _clean_title(path.stem)


def parse_media_context(path: Path) -> TranslationContext:
    id_title, external_ids, _id_dir = _title_from_id_directory(path)
    season, episode_num, episode = _episode_from_path(path)
    notes = f"External IDs: {'; '.join(external_ids)}" if external_ids else ""

    if season is not None and episode_num is not None:
        title = id_title or _fallback_show_title(path)
        return TranslationContext(title=title, content_type="show", episode=episode, notes=notes)

    movie_title, year = _movie_title_from_path(path)
    if id_title or movie_title:
        title = id_title or movie_title
        episode_text = year if year else ""
        return TranslationContext(title=title, content_type="movie", episode=episode_text, notes=notes)

    return TranslationContext(title=_clean_title(path.stem), notes=notes)
