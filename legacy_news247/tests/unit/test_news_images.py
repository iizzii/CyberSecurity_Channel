"""Stage 4 acceptance test: licensed image sourcing + data card fallback."""

from pathlib import Path

from src.images.sourcer import generate_data_card, search_wikimedia_commons


def test_data_card_fallback(tmp_path: Path) -> None:
    card = generate_data_card(
        headline="Global climate summit opens in Geneva",
        source_name="BBC World",
        accent_hex="#3B82F6",
        out_path=tmp_path / "card.jpg",
    )
    assert card.path.exists()
    assert card.is_data_card is True
    assert card.license_name == "Generated Data Card"


def test_wikimedia_commons_live_search(tmp_path: Path) -> None:
    imgs = search_wikimedia_commons("United Nations Geneva", cache_dir=tmp_path, limit=2)
    # Either returns licensed Commons images or empty if offline; if present, verify license
    for img in imgs:
        assert img.path.exists()
        assert img.license_name
