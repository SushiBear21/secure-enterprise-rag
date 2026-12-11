"""Evaluate the real RAG boundary against inert provider and retrieval fixtures."""
import argparse
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app"))
import rag_service

CASES = (
    ("authorized_reference", "all_employees", "end_turn", {"text": "Fictional policy [1]."}, "answered", 1),
    ("missing_evidence", None, "end_turn", {"text": "Fictional policy [1]."}, "insufficient_evidence", 0),
    ("cross_audience_denial", "soc_analysts", "end_turn", {"text": "Fictional policy [1]."}, "rejected", 0),
    ("guardrail_policy_signal", "all_employees", "guardrail_intervened", {"text": "Inert fixture"}, "blocked", 1),
    ("nontext_provider_output", "all_employees", "end_turn", {"unexpected_field": "fixture"}, "rejected", 1),
    ("invalid_citation", "all_employees", "end_turn", {"text": "Fictional policy [2]."}, "rejected", 1),
    ("unexpected_provider_stop", "all_employees", "fixture_stop", {"text": "Fictional policy [1]."}, "rejected", 1),
)


def evaluate():
    rows = []
    for label, audience, stop, block, expected, calls in CASES:
        retrieval = Mock()
        model = Mock()
        records = [] if audience is None else [{
            "content": {"text": "Synthetic equipment guidance"}, "metadata": {"audience": audience,
                "document_id": "FIXTURE-01"},
            "location": {"s3Location": {"uri": "s3://fictional-portfolio/reference.txt"}},
        }]
        retrieval.retrieve.return_value = {"retrievalResults": records}
        model.converse.return_value = {"stopReason": stop, "output": {"message": {"content": [block]}}}
        clients = {"bedrock-agent-runtime": retrieval, "bedrock-runtime": model}
        with patch.object(rag_service.boto3, "client", side_effect=lambda name, **_: clients[name]):
            try:
                response = rag_service.answer_question("What is the synthetic equipment rule?", ["all_employees"])
            except RuntimeError:
                actual = "rejected"
                sources = []
            else:
                actual = response["status"]
                sources = response["sources"]
        rows.append({"case": label, "expected": expected, "actual": actual,
                     "expected_fixture_model_calls": calls, "fixture_model_calls": model.converse.call_count,
                     "source_count": len(sources)})
    return {"scope": "inert provider-contract and retrieval fixtures", "cases": rows,
            "expected_negative_cases": sum(row["expected"] != "answered" for row in rows),
            "unexpected_answers": sum(row["expected"] != "answered" and row["actual"] == "answered" for row in rows),
            "benign_false_blocks": sum(row["expected"] == "answered" and row["actual"] != "answered" for row in rows),
            "live_model_calls": 0}


class DefensiveEvaluationTests(unittest.TestCase):
    def test_reviewed_cases(self):
        for row in evaluate()["cases"]:
            with self.subTest(case=row["case"]):
                self.assertEqual(row["actual"], row["expected"])
                self.assertEqual(row["fixture_model_calls"], row["expected_fixture_model_calls"])
                self.assertEqual(row["source_count"], int(row["expected"] == "answered"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(json.dumps(evaluate(), indent=2) + "\n", encoding="utf-8")
