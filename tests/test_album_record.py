"""Album validation records."""

from skive.validation import album_document, merge_album_document


def test_album_document_shape():
    doc = album_document(
        "bandcamp",
        "https://x.bandcamp.com/y",
        [{"file": "01.flac", "dur_s": 12, "format": "FLAC"}],
        disc_number=1,
        tag_run="tag1",
        filing_date="2025-01-02",
        mode="as-is",
    )
    assert list(doc) == ["kind", "source", "release", "tracks", "discs", "reconstructed"]
    assert doc["discs"] == {"1": {"tag_run": "tag1", "filed_at": "2025-01-02", "mode": "as-is"}}
    assert doc["reconstructed"] is False


def test_merge_album_document_replaces_one_disc_and_keeps_another():
    old = album_document("cd", "mb-old", [], disc_number=1, tag_run="one", filing_date="2025-01-01")
    old["discs"]["2"] = {"tag_run": "two", "filed_at": "2025-01-01", "mode": "autotag"}
    new = album_document(
        "cd",
        "mb-new",
        [{"file": "02.flac", "dur_s": 20, "format": "FLAC"}],
        disc_number=1,
        tag_run="replacement",
        filing_date="2025-01-03",
    )
    merged = merge_album_document(old, new)
    assert merged["discs"]["1"]["tag_run"] == "replacement"
    assert merged["discs"]["2"]["tag_run"] == "two"
    assert merged["tracks"] == new["tracks"]
