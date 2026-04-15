import unittest

import jsonschema

from utils.render_profiles import (
    build_ui_render_agent_prompt,
    load_default_render_profile,
    render_profile_css_asset,
    summarize_render_profile,
    validate_render_profile_json,
)


class RenderProfilesTest(unittest.TestCase):
    def test_default_render_profile_loads_and_validates(self):
        profile = load_default_render_profile()

        self.assertEqual(profile.get("profile_id"), "enterprise-neutral")
        self.assertEqual(profile.get("profile_version"), "1.0.0")
        validate_render_profile_json(profile)

    def test_invalid_render_profile_fails_with_actionable_path(self):
        bad = dict(load_default_render_profile())
        bad.pop("render_stack", None)

        with self.assertRaises(jsonschema.ValidationError) as ctx:
            validate_render_profile_json(bad)

        self.assertIn("<root>", str(ctx.exception))
        self.assertIn("'render_stack' is a required property", str(ctx.exception))

    def test_render_profile_prompt_and_assets_are_available(self):
        profile = load_default_render_profile()
        asset = render_profile_css_asset(profile)
        prompt = build_ui_render_agent_prompt(profile)
        summary = summarize_render_profile(profile)

        self.assertIsNotNone(asset)
        asset_name, asset_code = asset or ("", "")
        self.assertEqual(asset_name, "render-profile.enterprise-neutral.preload.css")
        self.assertIn("--rp-bg", asset_code)
        self.assertIn(".ui-page-header", asset_code)
        self.assertIn("You are the UI Render Agent.", prompt)
        self.assertIn("@celsior/ui", prompt)
        self.assertIn("enterprise-neutral", prompt)
        self.assertIn("component_library=@celsior/ui", summary)


if __name__ == "__main__":
    unittest.main()
