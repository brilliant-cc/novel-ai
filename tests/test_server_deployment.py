from __future__ import annotations

import json
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

from literary_ai.auth import AuthConfig, AuthManager
from literary_ai.config import AppConfig
from literary_ai.server import run_server


class DeploymentConfigTests(unittest.TestCase):
    def _config(self, **overrides) -> AppConfig:
        root = Path(tempfile.mkdtemp())
        values = {
            "root_dir": root,
            "vault_dir": root / "vault",
            "data_dir": root / "data",
            "logs_dir": root / "data" / "logs",
            "session_file": root / "data" / "sessions.json",
            "prompts_dir": root / "prompts",
            "static_dir": root / "src" / "literary_ai" / "web",
        }
        values.update(overrides)
        return AppConfig(**values)

    def test_server_mode_requires_password_and_stable_secret(self) -> None:
        with self.assertRaises(ValueError):
            self._config(deployment_mode="server").validate_for_startup()
        with self.assertRaises(ValueError):
            self._config(
                deployment_mode="server",
                app_password="password",
                auth_secret="ephemeral",
                auth_secret_ephemeral=True,
            ).validate_for_startup()
        self._config(
            deployment_mode="server",
            app_password="password",
            auth_secret="stable-secret",
        ).validate_for_startup()
        with self.assertRaises(ValueError):
            self._config(
                deployment_mode="server",
                app_password="replace-with-a-strong-password",
                auth_secret="replace-with-a-long-random-string",
            ).validate_for_startup()

    def test_secure_cookie_is_enabled_for_https_configuration(self) -> None:
        manager = AuthManager(AuthConfig(password="password", secret="secret", cookie_secure=True))
        header = manager.issue_cookie_header()
        self.assertIn("Secure", header)
        self.assertIn("HttpOnly", header)
        self.assertTrue(manager.validate_csrf_token(manager.issue_csrf_token()))


class DeploymentHTTPTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        source = Path(__file__).parents[1]
        import shutil

        shutil.copytree(source / "examples" / "demo-vault", self.root / "vault")
        shutil.copytree(source / "prompts", self.root / "prompts")
        shutil.copytree(source / "src", self.root / "src")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = int(sock.getsockname()[1])
        data = self.root / "data"
        self.config = AppConfig(
            root_dir=self.root,
            vault_dir=self.root / "vault",
            data_dir=data,
            logs_dir=data / "logs",
            session_file=data / "sessions.json",
            prompts_dir=self.root / "prompts",
            static_dir=self.root / "src" / "literary_ai" / "web",
            host="127.0.0.1",
            port=self.port,
            provider_name="heuristic",
            app_password="test-password",
            auth_secret="test-secret",
            deployment_mode="server",
            max_body_bytes=128,
        )
        threading.Thread(target=run_server, args=(self.config, "127.0.0.1", self.port), daemon=True).start()
        self.base = f"http://127.0.0.1:{self.port}"
        for _ in range(30):
            try:
                with urllib.request.urlopen(self.base + "/healthz", timeout=1):
                    break
            except OSError:
                time.sleep(0.05)
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
        self.csrf = None

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _request(self, method: str, path: str, payload: dict | None = None, *, csrf: bool = True):
        headers = {"Content-Type": "application/json"}
        if csrf and self.csrf and method in {"POST", "PUT", "DELETE"}:
            headers["X-CSRF-Token"] = self.csrf
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(payload).encode("utf-8") if payload is not None else None,
            headers=headers,
            method=method,
        )
        try:
            with self.opener.open(request, timeout=10) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            try:
                return error.code, json.loads(error.read().decode("utf-8"))
            finally:
                error.close()

    def test_health_ready_and_csrf_protect_server_writes(self) -> None:
        status, health = self._request("GET", "/healthz")
        self.assertEqual(status, 200)
        self.assertEqual(health["status"], "ok")
        status, ready = self._request("GET", "/readyz")
        self.assertEqual(status, 200)
        self.assertEqual(ready["status"], "ready")

        status, login = self._request("POST", "/auth/login", {"password": "test-password"}, csrf=False)
        self.assertEqual(status, 200)
        self.csrf = login["csrf_token"]
        status, rejected = self._request("POST", "/api/projects", {"title": "没有 CSRF"}, csrf=False)
        self.assertEqual(status, 403)
        self.assertEqual(rejected["error"], "csrf_failed")
        status, created = self._request("POST", "/api/projects", {"title": "服务器作品"})
        self.assertEqual(status, 201)
        self.assertEqual(created["title"], "服务器作品")

    def test_payload_limit_is_enforced(self) -> None:
        status, _ = self._request("POST", "/auth/login", {"password": "test-password"}, csrf=False)
        self.assertEqual(status, 200)
        # Auth login returns a token, but this request only verifies the size guard.
        self.csrf = self._request("GET", "/auth/status")[1].get("csrf_token")
        status, payload = self._request("POST", "/api/projects", {"title": "x" * 300})
        self.assertEqual(status, 413)
        self.assertEqual(payload["error"], "payload_too_large")


if __name__ == "__main__":
    unittest.main()
