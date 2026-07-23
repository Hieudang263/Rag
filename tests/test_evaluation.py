"""
Unit test cho RAG Triad Evaluation: parse điểm, evaluate_triad, buffer, chu kỳ chấm.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

from app.services import evaluation_service as ev

# ── parse score ──────────────────────────────────────────────────────────────


def test_parse_score_variants():
    assert ev._parse_score("8") == 0.8
    assert ev._parse_score("Điểm: 7.5") == 0.75
    assert ev._parse_score("10") == 1.0
    assert ev._parse_score("12") == 1.0  # clamp về 10
    assert ev._parse_score("abc") == 0.0
    assert ev._parse_score("") == 0.0


# ── evaluate_triad ───────────────────────────────────────────────────────────


def test_evaluate_triad_calls_three_judges_and_averages():
    with patch.object(ev, "_judge", side_effect=[0.8, 0.6, 1.0]) as mock_judge:
        result = ev.evaluate_triad("q", ["ctx1", "ctx2"], "answer")

    assert mock_judge.call_count == 3
    assert result["context_relevance"] == 0.8
    assert result["groundedness"] == 0.6
    assert result["answer_relevance"] == 1.0
    assert result["overall"] == 0.8  # (0.8+0.6+1.0)/3


def test_judge_parses_ollama_response():
    fake = {"response": "Điểm của tôi là 9"}
    with patch.object(ev.OllamaClient, "call_with_retry", return_value=fake):
        assert ev._judge("prompt") == 0.9


def test_judge_returns_zero_on_error():
    with patch.object(ev.OllamaClient, "call_with_retry", side_effect=RuntimeError):
        assert ev._judge("prompt") == 0.0


# ── buffer ───────────────────────────────────────────────────────────────────


def test_record_interaction_pushes_and_trims():
    fake_client = MagicMock()
    fake_pipe = MagicMock()
    fake_client.pipeline.return_value = fake_pipe
    with patch.object(ev, "_get_redis_client", return_value=fake_client):
        ev.record_interaction("q", ["c1"], "a")

    fake_pipe.lpush.assert_called_once()
    fake_pipe.ltrim.assert_called_once()
    fake_pipe.execute.assert_called_once()


def test_sample_interactions_parses_json():
    fake_client = MagicMock()
    fake_client.lrange.return_value = [
        json.dumps({"question": "q1", "contexts": ["c"], "answer": "a1"}),
        json.dumps({"question": "q2", "contexts": [], "answer": "a2"}),
    ]
    with patch.object(ev, "_get_redis_client", return_value=fake_client):
        out = ev.sample_interactions(2)

    assert [s["question"] for s in out] == ["q1", "q2"]


# ── run_evaluation_cycle ─────────────────────────────────────────────────────


def test_run_cycle_empty_buffer():
    with (
        patch.object(ev, "sample_interactions", return_value=[]),
        patch.object(ev, "store_latest") as mock_store,
    ):
        result = ev.run_evaluation_cycle(sample_size=5)

    assert result["sampled"] == 0
    assert result["overall"] is None
    mock_store.assert_called_once()


def test_run_cycle_averages_scores():
    samples = [
        {"question": "q1", "contexts": ["c"], "answer": "a1"},
        {"question": "q2", "contexts": ["c"], "answer": "a2"},
    ]
    triad_scores = [
        {
            "context_relevance": 0.8,
            "groundedness": 0.6,
            "answer_relevance": 1.0,
            "overall": 0.8,
        },
        {
            "context_relevance": 0.4,
            "groundedness": 0.8,
            "answer_relevance": 0.6,
            "overall": 0.6,
        },
    ]
    with (
        patch.object(ev, "sample_interactions", return_value=samples),
        patch.object(ev, "evaluate_triad", side_effect=triad_scores),
        patch.object(ev, "store_latest") as mock_store,
    ):
        result = ev.run_evaluation_cycle()

    assert result["sampled"] == 2
    assert result["context_relevance"] == 0.6  # (0.8+0.4)/2
    assert result["groundedness"] == 0.7
    assert result["overall"] == 0.7  # (0.8+0.6)/2
    mock_store.assert_called_once()
