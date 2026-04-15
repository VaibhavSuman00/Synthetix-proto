import asyncio
import io
import json
import unittest
from unittest.mock import Mock
from zipfile import ZipFile

from agents.architect import ArchitectAgent
from tests.test_architect_handoff import ArchitectHandoffPackageTest, _FakeRequest
from utils.architect_hld_docx import build_architect_hld_diagram_assets, build_architect_hld_docx_bytes
import web.server as server


class ArchitectHldTest(unittest.TestCase):
    def _normalized(self):
        return ArchitectAgent(Mock())._normalize_output({"legacy_system": {}}, ArchitectHandoffPackageTest()._state())

    def test_architect_package_includes_hld_documents_and_hashes(self):
        normalized = self._normalized()
        package = normalized.get("architect_package", {})
        hld_documents = package.get("hld_documents", {})
        self.assertEqual(hld_documents.get("generation_status"), "generated")
        self.assertTrue(package.get("package_meta", {}).get("artifact_hashes"))
        legacy = hld_documents.get("legacy_hld", {})
        target = hld_documents.get("target_hld", {})
        self.assertTrue(str(legacy.get("docx_path", "")).endswith(".docx"))
        self.assertGreaterEqual(int(legacy.get("known_unknown_count", 0) or 0), 2)
        self.assertEqual(int(target.get("delta_map_row_count", 0) or 0), len(package.get("artifacts", {}).get("traceability_matrix", {}).get("mappings", [])))
        self.assertEqual(int(target.get("adr_references", 0) or 0), len(package.get("artifacts", {}).get("architecture_decision_records", [])))
        principle_section = next(section for section in target.get("render_payload", {}).get("sections", []) if section.get("title") == "2. Architectural Principles")
        principle_rows = principle_section.get("tables", [])[0].get("rows", [])
        self.assertEqual(len(principle_rows), len(package.get("artifacts", {}).get("architecture_decision_records", [])))
        legacy_exec = next(section for section in legacy.get("render_payload", {}).get("sections", []) if section.get("title") == "1. Executive Summary")
        legacy_subsection_titles = [row.get("title") for row in legacy_exec.get("subsections", [])]
        self.assertIn("1.1 Legacy Baseline", legacy_subsection_titles)
        self.assertIn("1.2 Purpose of This Baseline", legacy_subsection_titles)
        target_service_arch = next(section for section in target.get("render_payload", {}).get("sections", []) if section.get("title") == "3. Service Architecture")
        target_subsection_titles = [row.get("title") for row in target_service_arch.get("subsections", [])]
        self.assertIn("3.1 Service Decomposition Overview", target_subsection_titles)
        self.assertIn("3.2 Target Architecture Diagram", target_subsection_titles)
        self.assertIn("3.4 Service Descriptions", target_subsection_titles)
        c4_section = next(section for section in target.get("render_payload", {}).get("sections", []) if section.get("title") == "6. C4 Architecture Model")
        c4_titles = [row.get("title") for row in c4_section.get("subsections", [])]
        self.assertIn("6.1 Level 1 - System Context", c4_titles)
        self.assertIn("6.2 Level 2 - Container Diagram", c4_titles)
        self.assertTrue(any(title.startswith("6.3 Level 3 - Component Diagram") for title in c4_titles))
        self.assertTrue(any(section.get("title") == "9A. UI Modernisation" for section in target.get("render_payload", {}).get("sections", [])))
        self.assertTrue(any(section.get("title") == "13. Formal Risk Register" for section in target.get("render_payload", {}).get("sections", [])))

    def test_architect_hld_docx_renderer_emits_valid_docx_package(self):
        normalized = self._normalized()
        payload = normalized.get("architect_package", {}).get("hld_documents", {}).get("legacy_hld", {}).get("render_payload", {})
        docx_bytes = build_architect_hld_docx_bytes(payload)
        self.assertTrue(docx_bytes)
        with ZipFile(io.BytesIO(docx_bytes)) as zf:
            names = set(zf.namelist())
            doc_xml = zf.read("word/document.xml").decode("utf-8", errors="ignore")
        self.assertIn("word/document.xml", names)
        self.assertIn("[Content_Types].xml", names)
        self.assertIn("1.1 Legacy Baseline", doc_xml)
        self.assertIn("3.2 Current System Diagram", doc_xml)

    def test_target_hld_docx_renderer_includes_c4_sections(self):
        normalized = self._normalized()
        payload = normalized.get("architect_package", {}).get("hld_documents", {}).get("target_hld", {}).get("render_payload", {})
        docx_bytes = build_architect_hld_docx_bytes(payload)
        with ZipFile(io.BytesIO(docx_bytes)) as zf:
            doc_xml = zf.read("word/document.xml").decode("utf-8", errors="ignore")
        self.assertIn("6. C4 Architecture Model", doc_xml)
        self.assertIn("6.2 Level 2 - Container Diagram", doc_xml)
        self.assertIn("Context Actors and Systems", doc_xml)

    def test_target_hld_nfr_and_contract_shape_tables_are_populated(self):
        normalized = self._normalized()
        target = normalized.get("architect_package", {}).get("hld_documents", {}).get("target_hld", {}).get("render_payload", {})
        sections = [row for row in target.get("sections", []) if isinstance(row, dict)]
        api_section = next(section for section in sections if section.get("title") == "4. API Topology")
        contract_shape_table = next(table for subsection in api_section.get("subsections", []) for table in subsection.get("tables", []) if table.get("title") == "Contract Shape Summary")
        shape_rows = contract_shape_table.get("rows", [])
        self.assertTrue(shape_rows)
        self.assertTrue(all(int(str(row.get("request_shape", "0"))) > 0 or int(str(row.get("response_shape", "0"))) > 0 for row in shape_rows))
        nfr_section = next(section for section in sections if section.get("title") == "10. Non-Functional Requirements")
        nfr_table = nfr_section.get("subsections", [])[0].get("tables", [])[0]
        nfr_rows = nfr_table.get("rows", [])
        self.assertGreaterEqual(len(nfr_rows), 5)
        self.assertTrue(any(any(ch.isdigit() for ch in str(row.get("target___notes", ""))) for row in nfr_rows))
        security_section = next(section for section in sections if section.get("title") == "7. Security Architecture")
        security_table = security_section.get("subsections", [])[0].get("tables", [])[0]
        self.assertGreaterEqual(len(security_table.get("rows", [])), 7)
        self.assertFalse(any(str(value).startswith("[") for row in security_table.get("rows", []) for value in row.values()))

    def test_target_hld_exposes_mermaid_assets_for_figures(self):
        normalized = self._normalized()
        payload = normalized.get("architect_package", {}).get("hld_documents", {}).get("target_hld", {}).get("render_payload", {})
        assets = build_architect_hld_diagram_assets(payload)
        self.assertGreaterEqual(len(assets), 3)
        self.assertTrue(all(isinstance(item.get("mermaid"), (bytes, bytearray)) for item in assets.values()))
        asset_text = {slug: bytes(item.get("mermaid", b"")).decode("utf-8", errors="ignore") for slug, item in assets.items()}
        container_slug = next(slug for slug in asset_text if "container-diagram" in slug)
        self.assertIn("transactionservice", asset_text[container_slug].lower())
        self.assertNotIn("and-transactionservice", asset_text[container_slug].lower())
        component_slug = next(slug for slug in asset_text if "transactionservice-component-diagram" in slug)
        self.assertIn("depositcontroller", asset_text[component_slug].lower())
        self.assertIn("withdrawcontroller", asset_text[component_slug].lower())
        self.assertIn("calculationservice", asset_text[component_slug].lower())
        self.assertNotIn("depositcontroller --> withdrawcontroller", asset_text[component_slug].lower())


class ArchitectHldApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.original_manager = server.MANAGER

    def tearDown(self) -> None:
        server.MANAGER = self.original_manager

    def test_download_architect_hld_docx_from_persisted_stage_snapshot(self):
        normalized = ArchitectAgent(Mock())._normalize_output({"legacy_system": {}}, ArchitectHandoffPackageTest()._state())
        architect_package = normalized.get("architect_package", {})

        class _FakeStore:
            def load_stage_snapshot(self, run_id, stage):
                if run_id != "run_hld" or stage != 2:
                    return None
                return {"output": {"architect_package": architect_package}}

        class _FakeManager:
            store = _FakeStore()

            def _hydrate_record(self, run_id):
                return {"run_id": run_id, "pipeline_state": {}}

            def get_run(self, run_id):
                return {"run_id": run_id, "pipeline_state": {}}

        server.MANAGER = _FakeManager()
        response = asyncio.run(
            server.api_download_architect_hld_docx(_FakeRequest(path_params={"run_id": "run_hld"}, query_params={"type": "legacy"}))
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment;", response.headers.get("content-disposition", "").lower())


if __name__ == "__main__":
    unittest.main()
