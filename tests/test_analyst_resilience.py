import os
import time
import unittest
from unittest.mock import patch

from agents.analyst import AnalystAgent
from config import LLMProvider, PipelineConfig
from utils.llm import LLMResponse


class _SequencedLLM:
    def __init__(self, outcomes):
        self.config = PipelineConfig(provider=LLMProvider.OPENAI, openai_model="gpt-5")
        self._outcomes = list(outcomes)
        self.calls = []

    def with_timeout(self, timeout):
        parent = self

        class _TimeoutClient:
            def invoke(self, system_prompt, user_message, model_override=""):
                parent.calls.append(
                    {
                        "timeout": timeout,
                        "model_override": model_override,
                        "prompt_chars": len(str(user_message or "")),
                    }
                )
                outcome = parent._outcomes.pop(0)
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome

        return _TimeoutClient()


class _SlowLLM:
    def __init__(self):
        self.config = PipelineConfig(provider=LLMProvider.OPENAI, openai_model="gpt-5")
        self.calls = []

    def with_timeout(self, timeout):
        parent = self

        class _TimeoutClient:
            def invoke(self, system_prompt, user_message, model_override=""):
                parent.calls.append({"timeout": timeout, "model_override": model_override})
                time.sleep(0.15)
                return LLMResponse(
                    content='{"analysis_walkthrough":{},"project_name":"late","executive_summary":"late","functional_requirements":[],"non_functional_requirements":[],"legacy_functional_contract":[],"legacy_code_inventory":{},"assumptions":[],"risks":[],"open_questions":[]}',
                    model="gpt-5",
                    provider="openai",
                    input_tokens=1,
                    output_tokens=1,
                    latency_ms=0,
                )

        return _TimeoutClient()
class AnalystResilienceTest(unittest.TestCase):
    def _minimal_state(self):
        return {
            "business_objectives": "Modernize the brownfield application while preserving login behavior.",
            "use_case": "code_modernization",
            "modernization_language": "C#",
            "legacy_code": "",
        }

    def _parsed_payload(self):
        return {
            "analysis_walkthrough": {},
            "project_name": "Auth modernization",
            "executive_summary": "summary",
            "functional_requirements": [],
            "non_functional_requirements": [],
            "legacy_functional_contract": [],
            "legacy_code_inventory": {},
            "assumptions": [],
            "risks": [],
            "open_questions": [],
        }

    def test_run_uses_fallback_model_when_primary_fails(self):
        llm = _SequencedLLM(
            [
                TimeoutError("primary timed out"),
                LLMResponse(
                    content='{"analysis_walkthrough":{},"project_name":"Auth modernization","executive_summary":"summary","functional_requirements":[],"non_functional_requirements":[],"legacy_functional_contract":[],"legacy_code_inventory":{},"assumptions":[],"risks":[],"open_questions":[]}',
                    model="gpt-4o",
                    provider="openai",
                    input_tokens=100,
                    output_tokens=200,
                    latency_ms=0,
                ),
            ]
        )
        agent = AnalystAgent(llm)
        deterministic = {
            "domain_pack_ref": {},
            "capability_mapping": {"primary_capabilities": []},
            "regulatory_constraints": [],
            "open_questions": [],
            "normalized_requirement": {"raw_requirement": "Modernize auth"},
        }
        with patch.dict(
            os.environ,
            {
                "ANALYST_OPENAI_FALLBACK_MODEL": "gpt-4o",
                "ANALYST_LLM_TIMEOUT_SEC": "90",
                "ANALYST_LLM_FALLBACK_TIMEOUT_SEC": "45",
            },
            clear=False,
        ), patch.object(agent, "_build_deterministic_context", return_value=deterministic), patch.object(
            agent, "_build_user_message_with_context", return_value="msg"
        ), patch.object(agent, "_finalize_output", return_value=self._parsed_payload()), patch.object(
            agent, "_build_summary", return_value="ok"
        ):
            result = agent.run(self._minimal_state())

        self.assertEqual(result.status, "success")
        self.assertEqual(len(llm.calls), 2)
        self.assertEqual(llm.calls[0]["timeout"], 90.0)
        self.assertEqual(llm.calls[0]["model_override"], "")
        self.assertEqual(llm.calls[1]["timeout"], 45.0)
        self.assertEqual(llm.calls[1]["model_override"], "gpt-4o")
        self.assertTrue(any("Retrying analyst request with fallback model gpt-4o" in line for line in result.logs))

    def test_run_compiles_deterministic_output_when_all_llm_attempts_fail(self):
        llm = _SequencedLLM(
            [
                TimeoutError("primary timed out"),
                RuntimeError("fallback failed"),
            ]
        )
        agent = AnalystAgent(llm)
        deterministic = {
            "domain_pack_ref": {},
            "capability_mapping": {"primary_capabilities": []},
            "regulatory_constraints": [],
            "open_questions": [],
            "normalized_requirement": {"raw_requirement": "Modernize auth"},
        }
        with patch.dict(
            os.environ,
            {
                "ANALYST_OPENAI_FALLBACK_MODEL": "gpt-4o",
                "ANALYST_LLM_TIMEOUT_SEC": "90",
                "ANALYST_LLM_FALLBACK_TIMEOUT_SEC": "45",
            },
            clear=False,
        ), patch.object(agent, "_build_deterministic_context", return_value=deterministic), patch.object(
            agent, "_build_user_message_with_context", return_value="msg"
        ), patch.object(agent, "_deterministic_parsed_fallback", return_value=self._parsed_payload()), patch.object(
            agent, "_finalize_output", return_value=self._parsed_payload()
        ), patch.object(agent, "_build_summary", return_value="deterministic ok"):
            result = agent.run(self._minimal_state())

        self.assertEqual(result.status, "success")
        self.assertEqual(result.summary, "deterministic ok")
        self.assertTrue(any("Deterministic fallback output compiled after LLM failure" in line for line in result.logs))

    def test_wall_clock_timeout_forces_fallback(self):
        llm = _SlowLLM()
        agent = AnalystAgent(llm)
        deterministic = {
            "domain_pack_ref": {},
            "capability_mapping": {"primary_capabilities": []},
            "regulatory_constraints": [],
            "open_questions": [],
            "normalized_requirement": {"raw_requirement": "Modernize auth"},
        }
        with patch.dict(
            os.environ,
            {
                "ANALYST_OPENAI_FALLBACK_MODEL": "gpt-4o",
            },
            clear=False,
        ), patch.object(agent, "_analyst_primary_timeout_sec", return_value=0.05), patch.object(
            agent, "_analyst_fallback_timeout_sec", return_value=0.05
        ), patch.object(agent, "_build_deterministic_context", return_value=deterministic), patch.object(
            agent, "_build_user_message_with_context", return_value="msg"
        ), patch.object(agent, "_deterministic_parsed_fallback", return_value=self._parsed_payload()), patch.object(
            agent, "_finalize_output", return_value=self._parsed_payload()
        ), patch.object(agent, "_build_summary", return_value="timeout fallback"):
            result = agent.run(self._minimal_state())

        self.assertEqual(result.status, "success")
        self.assertEqual(result.summary, "timeout fallback")
        self.assertTrue(any("wall-clock timeout" in line for line in result.logs))

if __name__ == "__main__":
    unittest.main()
