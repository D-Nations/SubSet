from pathlib import Path

from src.media_identity import parse_media_context


def test_parse_media_context_prefers_sonarr_directory_id_for_show() -> None:
    context = parse_media_context(
        Path(
            r"C:\Media\TV\The Pitt {tvdb-421094}\Season 01"
            r"\The.Pitt.S01E03.9-00.A.M.1080p.WEB-DL.mkv"
        )
    )

    assert context.title == "The Pitt"
    assert context.content_type == "show"
    assert context.episode == "S01E03"
    assert "TVDB 421094" in context.notes


def test_parse_media_context_prefers_radarr_directory_id_for_movie() -> None:
    context = parse_media_context(
        Path(
            r"C:\Media\Movies\Some Movie (2024) {imdb-tt1234567}"
            r"\Some.Movie.2024.2160p.WEB-DL.mkv"
        )
    )

    assert context.title == "Some Movie"
    assert context.content_type == "movie"
    assert context.episode == "2024"
    assert "tt1234567" in context.notes


def test_parse_media_context_falls_back_to_episode_filename_title() -> None:
    context = parse_media_context(Path(r"C:\Downloads\Example.Show.S02E05.1080p.WEB-DL.mkv"))

    assert context.title == "Example Show"
    assert context.content_type == "show"
    assert context.episode == "S02E05"
    assert not context.notes


def test_parse_media_context_falls_back_to_movie_year() -> None:
    context = parse_media_context(Path(r"C:\Downloads\Another.Movie.2023.1080p.BluRay.mkv"))

    assert context.title == "Another Movie"
    assert context.content_type == "movie"
    assert context.episode == "2023"
