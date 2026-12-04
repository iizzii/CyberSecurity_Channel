"""Stage 1 acceptance test: validate all channel configs."""

from pathlib import Path

from src.config import load_all_channels


def test_all_three_channel_configs_validate() -> None:
    channels = load_all_channels(Path("config/channels"))
    assert set(channels.keys()) == {"global", "india", "tech"}
    assert channels["global"].language == "en"
    assert channels["india"].language == "hi"
    assert channels["tech"].language == "en"
    assert channels["tech"].category_id == 28
    assert channels["global"].category_id == 25
    assert channels["india"].category_id == 25
