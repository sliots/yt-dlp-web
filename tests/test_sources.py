from __future__ import annotations

import pytest

from app.sources import canonical_source, safe_folder_name

UC = "UC" + "a" * 22
PL = "PL" + "b" * 32


@pytest.mark.parametrize(
    ("value", "kind", "url"),
    [
        ("@alice", "channel", "https://www.youtube.com/@alice"),
        ("alice", "channel", "https://www.youtube.com/@alice"),
        ("なぃとめあ", "channel", "https://www.youtube.com/@なぃとめあ"),
        ("https://www.youtube.com/@alice/streams", "channel", "https://www.youtube.com/@alice"),
        ("youtube.com/@alice", "channel", "https://www.youtube.com/@alice"),
        (UC, "channel", f"https://www.youtube.com/channel/{UC}"),
        (
            f"https://m.youtube.com/channel/{UC}/videos",
            "channel",
            f"https://www.youtube.com/channel/{UC}",
        ),
        ("https://www.youtube.com/c/Legacy", "channel", "https://www.youtube.com/c/Legacy"),
        (PL, "playlist", f"https://www.youtube.com/playlist?list={PL}"),
        (
            f"https://www.youtube.com/playlist?list={PL}",
            "playlist",
            f"https://www.youtube.com/playlist?list={PL}",
        ),
        (
            f"https://www.youtube.com/watch?v=abc&list={PL}",
            "playlist",
            f"https://www.youtube.com/playlist?list={PL}",
        ),
        (
            f"https://youtu.be/abc?list={PL}",
            "playlist",
            f"https://www.youtube.com/playlist?list={PL}",
        ),
        (
            f"https://music.youtube.com/playlist?list={PL}",
            "playlist",
            f"https://www.youtube.com/playlist?list={PL}",
        ),
    ],
)
def test_canonical_source(value, kind, url):
    source = canonical_source(value)
    assert source.kind == kind
    assert source.url == url


@pytest.mark.parametrize(
    "value",
    [
        "",
        "https://example.com/@alice",
        "https://www.youtube.com/watch?v=abc",
        "https://youtu.be/abc",
        "javascript:alert(1)",
        "bad handle with spaces",
        "https://www.youtube.com/",
    ],
)
def test_rejects_invalid_sources(value):
    with pytest.raises(ValueError):
        canonical_source(value)


def test_uc_id_is_kept():
    assert canonical_source(UC).channel_id == UC


def test_safe_folder_name():
    assert safe_folder_name('a/b:c*"d"') == "a b c d"
    assert safe_folder_name("...") == "download"
