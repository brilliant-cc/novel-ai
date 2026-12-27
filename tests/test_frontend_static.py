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

        referenced = set(re.findall(r'document\.getElementById\("([^"]+)"\)', js))
        self.assertTrue(referenced, "No DOM ids found in app.js")
        # 登录表单由 app.js 动态创建，不在静态 HTML 里。
        dynamically_created = {"login-password", "login-error", "login-submit"}
        missing = sorted(referenced - parser.ids - dynamically_created)
        self.assertEqual(missing, [])

    def test_pending_profile_ui_is_wired(self) -> None:
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        js = (WEB_DIR / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="pending-profiles"', html)
        self.assertIn("/api/profile/pending", js)
        self.assertIn("data-pending-action", js)


if __name__ == "__main__":
    unittest.main()
