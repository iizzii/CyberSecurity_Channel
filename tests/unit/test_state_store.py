"""Test ChannelState dedupe and 3-failure circuit breaker."""

from pathlib import Path

from src.state.store import ChannelState


def test_state_dedupe_and_circuit_breaker(tmp_path: Path) -> None:
    st = ChannelState("global", state_dir=tmp_path)
    assert not st.data["paused"]
    st.record_success("story1", "yt_123", "Headline 1")
    assert "story1" in st.seen_ids
    assert st.record_failure() is False
    assert st.record_failure() is False
    assert st.record_failure() is True
    assert st.data["paused"] is True
