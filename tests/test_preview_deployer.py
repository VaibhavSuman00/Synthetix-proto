import unittest
from unittest.mock import patch

from utils.preview_deployer import (
    PreviewDeployer,
    build_preview_service_name,
    infer_preview_routes,
)


class PreviewDeployerTest(unittest.TestCase):
    def test_build_preview_service_name_truncates_to_cloud_run_limit(self):
        name = build_preview_service_name(
            "syn-preview",
            "20260320_124535_b873863c",
            "VeryLongComponentNameThatShouldBeTrimmedToFitCloudRunServiceName",
        )
        self.assertLessEqual(len(name), 63)
        self.assertTrue(name.startswith("syn-preview-"))

    def test_infer_preview_routes_detects_home_and_screen_routes(self):
        implementation = {
            "component_name": "TransactionService",
            "files": [
                {"path": "Pages/Home.cshtml", "code": "<h1>Home</h1>"},
                {"path": "Pages/Frmdeposit/Index.cshtml", "code": "<form></form>"},
                {"path": "Pages/Frmwithdraw/Index.cshtml", "code": "<form></form>"},
                {"path": "Program.cs", "code": "var builder = WebApplication.CreateBuilder(args);"},
            ],
        }
        routes = infer_preview_routes(implementation)
        route_paths = [row["route"] for row in routes]
        self.assertEqual(route_paths, ["/", "/ui/frmdeposit", "/ui/frmwithdraw"])

    def test_deploy_components_collects_urls_and_page_routes(self):
        implementations = [
            {
                "component_name": "TransactionService",
                "language": "C#",
                "files": [
                    {"path": "Pages/Home.cshtml", "code": "<h1>Home</h1>", "lines_of_code": 4},
                    {"path": "Pages/Frmdeposit/Index.cshtml", "code": "<form></form>", "lines_of_code": 12},
                ],
            }
        ]

        with patch("utils.preview_deployer.CloudDeployer.deploy", return_value={"status": "success", "url": "https://preview.example"}):
            result = PreviewDeployer(
                run_id="run-preview",
                output_dir="/tmp/preview-output",
                platform="gcp",
                region="us-central1",
                project_id="arcmason",
                credentials="env:GOOGLE_CLOUD_PROJECT",
                service_prefix="syn-preview",
            ).deploy_components(implementations)

        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["deployed_components"], 1)
        self.assertEqual(result["services"][0]["service_url"], "https://preview.example")
        page_urls = result["services"][0]["page_urls"]
        self.assertEqual(page_urls[0]["url"], "https://preview.example/")
        self.assertEqual(page_urls[1]["url"], "https://preview.example/ui/frmdeposit")
