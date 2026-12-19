"""Unit tests for RECALL memory and agent logic using fake Hindsight/Groq clients."""

from __future__ import annotations

import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import agent
import memory


class FakeHindsight:
    store: list[dict] = []
    fail_retain = False

    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def create_bank(self, bank_id):
        return SimpleNamespace(bank_id=bank_id)

    def retain(self, **kwargs):
        if self.fail_retain:
            class AuthError(Exception):
                status = 401

            raise AuthError("Unauthorized for key test-key")
        FakeHindsight.store.append(kwargs)
        return SimpleNamespace(success=True, items_count=1)

    def recall(self, **kwargs):
        query = (kwargs.get("query") or "").lower()
        results = []
        for index, item in enumerate(FakeHindsight.store, 1):
            text = item["content"]
            if index == 1 or any(
                word in query for word in ("database", "timeout", "connection", "api")
            ):
                results.append(
                    SimpleNamespace(
                        id=f"memory-{index}",
                        text=text,
                        type="experience",
                        context=item.get("context"),
                        metadata=item.get("metadata"),
                        tags=item.get("tags"),
                        scores={"final": 0.9},
                        mentioned_at=None,
                        document_id=None,
                    )
                )
        return SimpleNamespace(results=results)

    def get_version(self):
        return SimpleNamespace(api_version="1.0")

    def list_memories(self, bank_id, limit=1):
        return SimpleNamespace(total=len(FakeHindsight.store))

    def close(self):
        pass


class FakeGroq:
    calls: list[dict] = []
    response_content = ""
    models = [SimpleNamespace(id="test-model")]

    def __init__(self, api_key=None):
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )
        self.models = SimpleNamespace(
            list=lambda: SimpleNamespace(data=FakeGroq.models)
        )

    def _create(self, **kwargs):
        FakeGroq.calls.append(kwargs)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=FakeGroq.response_content)
                )
            ]
        )

    def close(self):
        pass


class RecallTestCase(unittest.TestCase):
    def setUp(self):
        FakeHindsight.store = []
        FakeHindsight.fail_retain = False
        FakeGroq.calls = []
        self.env = patch.dict(
            os.environ,
            {
                "HINDSIGHT_API_KEY": "test-key",
                "HINDSIGHT_BASE_URL": "https://hindsight.invalid",
                "HINDSIGHT_BANK_ID": "test-bank",
                "GROQ_API_KEY": "test-groq-key",
                "GROQ_MODEL": "test-model",
            },
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.hindsight_patch = patch.object(memory, "Hindsight", FakeHindsight)
        self.groq_patch = patch.object(agent, "Groq", FakeGroq)
        self.hindsight_patch.start()
        self.groq_patch.start()
        self.addCleanup(self.hindsight_patch.stop)
        self.addCleanup(self.groq_patch.stop)

    def test_retain_recall_verify_and_status(self):
        retained = memory.remember_resolution(
            description="API fails with database connection timeouts",
            root_cause="Connection pool exhaustion",
            resolution="Corrected connection pool configuration",
            incident_id="INC-101",
        )
        self.assertTrue(retained["ok"])
        self.assertEqual(retained["items_count"], 1)
        self.assertIn("Confirmed root cause: Connection pool exhaustion", retained["content"])

        recalled = memory.recall_incidents("Our API is timing out on database connections")
        self.assertTrue(recalled["ok"])
        self.assertEqual(recalled["count"], 1)
        self.assertIn("Connection pool exhaustion", recalled["results"][0]["text"])

        verified = memory.verify_recalled(
            "API timeout",
            expected_text="Connection pool exhaustion",
            max_attempts=1,
            delay_seconds=0,
        )
        self.assertTrue(verified["ok"])
        self.assertTrue(verified["searchable"])
        self.assertEqual(verified["status"], "Searchable")

        status = memory.get_memory_status()
        self.assertTrue(status["connected"])
        self.assertEqual(status["memory_count"], 1)

    def test_verify_reports_still_processing(self):
        memory.remember_resolution("API timeout", "Pool exhaustion", "Fixed config")
        verified = memory.verify_recalled(
            "API timeout",
            expected_text="unrelated xyzzy phrase",
            max_attempts=1,
            delay_seconds=0,
        )
        self.assertTrue(verified["ok"])
        self.assertFalse(verified["searchable"])
        self.assertEqual(verified["status"], "Saved, still being processed")

    def test_missing_config_and_validation_errors_are_readable(self):
        with patch.dict(
            os.environ,
            {"HINDSIGHT_API_KEY": "", "HINDSIGHT_BASE_URL": ""},
            clear=False,
        ):
            result = memory.remember_resolution("desc", "cause", "fix")
            self.assertFalse(result["ok"])
            self.assertIn("HINDSIGHT_API_KEY", result["error"])
            status = memory.get_memory_status()
            self.assertFalse(status["connected"])
            self.assertEqual(status["status"], "Not configured")

        missing = memory.remember_resolution("", "cause", "")
        self.assertFalse(missing["ok"])
        self.assertIn("incident description", missing["error"])

    def test_auth_failure_is_wrapped_and_key_redacted(self):
        FakeHindsight.fail_retain = True
        result = memory.remember_resolution("desc", "cause", "fix")
        self.assertFalse(result["ok"])
        self.assertIn("401", result["error"])
        self.assertNotIn("test-key", result["error"])

    def _fake_report(self, evidence_type: str = "historical_evidence") -> str:
        return json.dumps(
            {
                "summary": "Database connection timeouts are causing API failures.",
                "possible_causes": [
                    {
                        "cause": "Connection pool exhaustion",
                        "evidence_type": evidence_type,
                        "reasoning": "Matches recalled memory M1",
                        "memory_id": "M1",
                    },
                    {
                        "cause": "Slow queries",
                        "evidence_type": "hypothesis",
                        "reasoning": "Could be query latency",
                    },
                ],
                "historical_evidence": [
                    {"memory_id": "M1", "fact": "Prior incident had pool exhaustion."}
                ],
                "hypotheses": ["A recent deployment changed pool settings."],
                "similar_incidents": [
                    {
                        "memory_id": "M1",
                        "title": "Database Connection Exhaustion",
                        "why_relevant": "Same timeout symptoms.",
                    }
                ],
                "recommended_steps": ["Check pool utilization", "Review pool config"],
                "confidence": {"level": "medium", "reason": "Matches one prior incident."},
            }
        )

    def test_investigate_with_memory_normalizes_report(self):
        memory.remember_resolution(
            "Database connection pool exhaustion caused timeouts",
            "Connection pool exhaustion",
            "Corrected connection pool configuration",
        )
        FakeGroq.response_content = self._fake_report()
        result = agent.investigate_incident(
            "Our API is failing because database connections are timing out.",
            use_memory=True,
        )
        self.assertTrue(result["ok"])
        self.assertTrue(result["memory_used"])
        report = result["report"]
        self.assertEqual(report["possible_causes"][0]["evidence_type"], "historical_evidence")
        self.assertEqual(report["possible_causes"][1]["evidence_type"], "hypothesis")
        self.assertEqual(len(report["historical_evidence"]), 1)
        self.assertEqual(len(report["similar_incidents"]), 1)
        self.assertEqual(report["confidence"]["level"], "medium")
        self.assertIn("RETRIEVED PAST EXPERIENCE FROM HINDSIGHT", FakeGroq.calls[0]["messages"][1]["content"])

    def test_no_memory_skips_recall_and_blocks_invented_history(self):
        memory.remember_resolution("Old memory", "Old cause", "Old fix")
        FakeGroq.response_content = self._fake_report("historical_evidence")
        result = agent.investigate_incident("Some stack trace", use_memory=False)
        self.assertTrue(result["ok"])
        self.assertFalse(result["memory_used"])
        self.assertEqual(result["memories"], [])
        report = result["report"]
        self.assertEqual(report["historical_evidence"], [])
        self.assertEqual(report["similar_incidents"], [])
        self.assertTrue(
            all(
                cause["evidence_type"] == "hypothesis"
                for cause in report["possible_causes"]
            )
        )
        prompt = FakeGroq.calls[0]["messages"][1]["content"]
        self.assertIn("No-memory baseline mode", prompt)

    def test_invalid_model_json_returns_readable_error(self):
        FakeGroq.response_content = "not json at all"
        result = agent.investigate_incident("API timeout", use_memory=False)
        self.assertFalse(result["ok"])
        self.assertIn("Could not read the investigation report", result["error"])

    def test_truncate_log_keeps_head_and_tail(self):
        raw = "H" * 600 + "M" * 500 + "T" * 600
        truncated = agent.truncate_log(raw, max_chars=500)
        self.assertEqual(len(truncated), 500)
        self.assertTrue(truncated.startswith("H"))
        self.assertTrue(truncated.endswith("T"))
        self.assertIn("truncated", truncated)

    def test_groq_connection_checks_configured_model(self):
        ok, message = agent.check_groq_connection()
        self.assertTrue(ok)
        self.assertIn("test-model", message)
        FakeGroq.models = [SimpleNamespace(id="other-model")]
        ok, message = agent.check_groq_connection()
        self.assertFalse(ok)
        self.assertIn("test-model", message)


if __name__ == "__main__":
    unittest.main()
