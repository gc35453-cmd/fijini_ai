from pathlib import Path
import sys

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.append(str(BASE_DIR))

from backend.services import recommendation_guardrails_metrics


def test_guardrails_metrics_increment_many_and_snapshot() -> None:
    recommendation_guardrails_metrics.reset()

    recommendation_guardrails_metrics.increment("service_skip_analysis_stale")
    recommendation_guardrails_metrics.increment_many(
        {
            "service_skip_analysis_stale": 2,
            "service_recommendations_emitted": 3,
            "": 99,  # ignored
        }
    )

    snapshot = recommendation_guardrails_metrics.snapshot()
    assert snapshot["service_skip_analysis_stale"] == 3
    assert snapshot["service_recommendations_emitted"] == 3
    assert "router_reject_estricto_hoy_false" in snapshot

    recommendation_guardrails_metrics.reset()

