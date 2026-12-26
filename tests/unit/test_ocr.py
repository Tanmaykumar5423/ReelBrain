from __future__ import annotations

from pathlib import Path

from reelbrain.worker.ocr import extract_frame_text


def test_ocr_deduplicates_frames_caps_count_and_filters_confidence(
    tmp_path: Path,
) -> None:
    frames = []
    for index in range(5):
        frame = tmp_path / f"{index}.jpg"
        frame.write_bytes(str(index).encode())
        frames.append(frame)
    seen: list[Path] = []

    class FakeOCR:
        def __call__(self, frame):
            seen.append(Path(frame))
            return [
                [None, "Known overlay", 0.95],
                [None, "discarded", 0.4],
                [None, "Known overlay", 0.9],
            ]

    result = extract_frame_text(
        frames,
        max_frames=3,
        ocr_factory=lambda: FakeOCR(),
        hash_func=lambda path: "same" if path.name == "1.jpg" else path.name,
    )

    assert len(seen) == 3
    assert result == "Known overlay"


def test_ocr_failure_is_non_fatal_and_logs_warning(tmp_path: Path) -> None:
    frame = tmp_path / "frame.jpg"
    frame.write_bytes(b"frame")
    messages: list[str] = []

    def broken_ocr():
        raise RuntimeError("OCR unavailable")

    result = extract_frame_text(
        [frame],
        ocr_factory=broken_ocr,
        hash_func=lambda _: 1,
        logger=messages.append,
    )

    assert result == ""
    assert messages == ["OCR failed: OCR unavailable"]


def test_real_ocr_on_overlay_fixture() -> None:
    fixture_path = (
        Path(__file__).resolve().parents[1] / "fixtures" / "frames" / "overlay.jpg"
    )
    assert fixture_path.exists(), f"Fixture missing: {fixture_path}"

    text = extract_frame_text([fixture_path], max_frames=1, confidence_threshold=0.5)
    assert (
        "binary" in text.lower()
        or "cheat sheet" in text.lower()
        or "dsa" in text.lower()
    )


def test_on_screen_text_only_reel_enrichment() -> None:
    from reelbrain.db.connection import connect
    from reelbrain.db.reels import ReelsRepository
    from reelbrain.worker.pipeline import run_pipeline

    connection = connect(":memory:", load_vector_extension=False)
    reels = ReelsRepository(connection)
    reel_id = reels.insert(
        shortcode="OCR_ONLY",
        url="https://www.instagram.com/reel/OCR_ONLY/",
        caption=None,
    )

    enriched_with: dict = {}

    def fake_enrich(row):
        enriched_with["frame_text"] = row["frame_text"]
        return {
            "title": "DSA Cheat Sheet",
            "summary": "Key binary search and array techniques.",
            "category": "dsa",
            "tags": ["dsa", "binary-search"],
            "key_points": ["Binary search is logarithmic"],
            "action_items": ["Review patterns"],
            "time_sensitive": False,
        }

    cards_sent = []
    result = run_pipeline(
        connection,
        reel_id,
        metadata=lambda _row: {"author": "techlead", "caption": ""},
        media=lambda _row: None,
        transcribe=lambda _row: "",  # No audio / silent
        ocr=lambda _row: "Binary Search Tutorial\nTwo Pointers Technique",
        enrich=fake_enrich,
        card=cards_sent.append,
    )

    assert result.state == "complete"
    assert "Binary Search" in enriched_with.get("frame_text", "")
    updated_row = reels.get_by_id(reel_id)
    assert updated_row["title"] == "DSA Cheat Sheet"
    assert updated_row["category"] == "dsa"
    assert updated_row["processing_state"] == "complete"
    assert len(cards_sent) == 1
