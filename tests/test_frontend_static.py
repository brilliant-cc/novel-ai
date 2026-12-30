from __future__ import annotations

import re
import unittest
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = ROOT / "src" / "literary_ai" / "web"


class IdCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for key, value in attrs:
            if key == "id" and value:
                self.ids.add(value)


class WorkspaceTabCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tabs: list[dict[str, str]] = []
        self.panels: dict[str, dict[str, str]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key: value or "" for key, value in attrs}
        if values.get("role") == "tab":
            self.tabs.append(values)
        elif values.get("role") == "tabpanel" and values.get("id"):
            self.panels[values["id"]] = values


class FrontendStaticTests(unittest.TestCase):
    def test_app_js_has_no_syntax_error(self) -> None:
        import subprocess

        result = subprocess.run(
            ["node", "--check", str(WEB_DIR / "app.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)

    def test_js_referenced_ids_exist_in_html(self) -> None:
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        js = (WEB_DIR / "app.js").read_text(encoding="utf-8")
        parser = IdCollector()
        parser.feed(html)
        self.assertIn('id="app-panel"', html)
        for identifier in ("project", "heading", "settings-form", "plan-tree", "draft-editor", "ai-form", "rail", "modal"):
            self.assertIn(identifier, parser.ids)
        self.assertIn("getElementById", js)

    def test_model_label_omits_connection_details(self) -> None:
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        js = (WEB_DIR / "app.js").read_text(encoding="utf-8")
        self.assertNotIn('id="provider"', html)
        self.assertIn('id="active-model"', html)
        self.assertIn('id="test-model"', html)
        self.assertIn('text("active-model", data.model', js)
        for field in ("provider", "model_source", "wire_api", "responses_stream"):
            self.assertNotIn(f"data.{field}", js)

    def test_workspaces_are_accessible_and_tabs_connected(self) -> None:
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        parser = WorkspaceTabCollector()
        parser.feed(html)
        self.assertEqual([tab["id"] for tab in parser.tabs], [
            "tab-ai", "tab-write", "tab-settings"
        ])
        self.assertEqual(len(parser.panels), 6)
        self.assertIn('data-view="plan"', html)
        self.assertIn('data-view="archive"', html)
        self.assertIn("简单三步", html)
        self.assertEqual(sum(t.get("aria-selected") == "true" for t in parser.tabs), 1)
        for tab in parser.tabs:
            self.assertEqual(parser.panels[tab["aria-controls"]].get("aria-labelledby"), tab["id"])

    def test_security_auth_and_core_controls_remain_in_markup(self) -> None:
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        css = (WEB_DIR / "styles.css").read_text(encoding="utf-8")
        self.assertIn('id="login-gate" class="hidden"', html)
        self.assertIn("#login-gate.hidden{display:none}", css)
        for identifier in ("project", "draft-editor", "plan-tree", "review-body", "source-objects"):
            self.assertIn(f'id="{identifier}"', html)

    def test_new_workspace_api_contract_is_referenced(self) -> None:
        js = (WEB_DIR / "app.js").read_text(encoding="utf-8")
        for endpoint in ("/api/projects", "/api/workspace/", "/api/projects/", "/api/candidates/", "/api/profile/pending"):
            self.assertIn(endpoint, js)

    def test_pending_profile_ui_is_wired(self) -> None:
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        js = (WEB_DIR / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="pending-profiles"', html)
        self.assertIn("/api/profile/pending", js)
        self.assertIn("pending-profiles", html)


if __name__ == "__main__":
    unittest.main()
