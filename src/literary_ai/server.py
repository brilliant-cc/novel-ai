from __future__ import annotations

import json
import mimetypes
import threading
import time
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from .config import AppConfig
from .workflows import LiteraryAIApp


AUTH_WHITELIST_PATHS = {"/auth/login", "/auth/logout", "/auth/status"}
STATIC_LOGIN_ASSETS = {"/", "", "/index.html", "/styles.css", "/app.js", "/favicon.ico"}

LOGIN_RATE_WINDOW_SEC = 60
LOGIN_RATE_MAX_FAIL = 5


class LoginRateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._fails: dict[str, list[float]] = {}

    def is_blocked(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - LOGIN_RATE_WINDOW_SEC
        with self._lock:
            history = [t for t in self._fails.get(key, []) if t > cutoff]
            self._fails[key] = history
            return len(history) >= LOGIN_RATE_MAX_FAIL

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        cutoff = now - LOGIN_RATE_WINDOW_SEC
        with self._lock:
            history = [t for t in self._fails.get(key, []) if t > cutoff]
            history.append(now)
            self._fails[key] = history

    def reset(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)


def run_server(config: AppConfig, host: str, port: int) -> None:
    config.data_dir.mkdir(parents=True, exist_ok=True)
    config.logs_dir.mkdir(parents=True, exist_ok=True)
    config.vault_dir.mkdir(parents=True, exist_ok=True)
    app = LiteraryAIApp(config)
    rate_limiter = LoginRateLimiter()
    _print_startup_summary(config=config, host=host, port=port, app=app)

    class Handler(BaseHTTPRequestHandler):
        # ---------------- auth helpers ----------------

        def _is_authed(self) -> bool:
            if not app.auth.is_password_configured():
                return True
            return app.auth.is_authenticated(self.headers.get("Cookie"))

        def _client_key(self) -> str:
            return (self.client_address[0] if self.client_address else "unknown")

        def _require_auth(self, path: str) -> bool:
            """Return True if request is allowed to proceed."""
            if path in AUTH_WHITELIST_PATHS:
                return True
            if not app.auth.is_password_configured():
                return True
            if path in STATIC_LOGIN_ASSETS:
                return True
            if self._is_authed():
                return True
            self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
            return False

        # ---------------- HTTP verbs ----------------

        def do_GET(self) -> None:  # noqa: N802
            try:
                parsed = urlparse(self.path)
                if not self._require_auth(parsed.path):
                    return
                if parsed.path == "/auth/status":
                    self._json(
                        HTTPStatus.OK,
                        {
                            "authenticated": self._is_authed(),
                            "password_configured": app.auth.is_password_configured(),
                            "mode": "single_user_local",
                        },
                    )
                    return
                if parsed.path == "/api/profile/current":
                    self._json(HTTPStatus.OK, app.memory.load_profile_bundle())
                    return
                if parsed.path == "/api/profile/reviews":
                    self._json(HTTPStatus.OK, {"reviews": [item.to_dict() for item in app.memory.load_memory_reviews()]})
                    return
                if parsed.path == "/api/profile/pending":
                    self._json(HTTPStatus.OK, {"pending": app.memory.list_pending_profiles()})
                    return
                if parsed.path == "/api/projects":
                    self._json(HTTPStatus.OK, {"projects": [item.to_dict() for item in app.memory.list_projects()]})
                    return
                if parsed.path.startswith("/api/projects/") and "/drafts" in parsed.path:
                    parts = [item for item in parsed.path.split("/") if item]
                    if len(parts) < 4 or parts[3] != "drafts":
                        self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                        return
                    project_id = parts[2]
                    if len(parts) == 4:
                        self._json(HTTPStatus.OK, {"chapters": [ch.to_dict() for ch in app.memory.list_draft_chapters(project_id)]})
                        return
                    chapter_number = self._parse_int(parts[4], "chapter_number")
                    if chapter_number is None:
                        return
                    try:
                        chapter = app.memory.get_draft_chapter(project_id, chapter_number)
                    except KeyError:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "chapter_not_found"})
                        return
                    self._json(HTTPStatus.OK, chapter.to_dict())
                    return
                if parsed.path.startswith("/api/projects/") and "/objects/" in parsed.path:
                    parts = [item for item in parsed.path.split("/") if item]
                    if len(parts) < 5:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                        return
                    project_id = parts[2]
                    object_type = parts[4]
                    if len(parts) == 5:
                        self._json(HTTPStatus.OK, {"objects": [item.to_dict() for item in app.memory.list_object_notes(project_id, object_type)]})
                        return
                    object_id = parts[5]
                    try:
                        note = app.memory.get_object_note(project_id, object_type, object_id)
                    except KeyError:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "object_not_found"})
                        return
                    self._json(HTTPStatus.OK, note.to_dict())
                    return
                if parsed.path.startswith("/api/projects/"):
                    project_id = parsed.path.split("/")[-1]
                    try:
                        context = app.memory.load_project_context(project_id)
                    except KeyError:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "project_not_found"})
                        return
                    self._json(HTTPStatus.OK, context.to_dict())
                    return
                if parsed.path == "/api/vault/files":
                    self._json(HTTPStatus.OK, {"files": app.memory.scan_vault_markdown_files()})
                    return
                if parsed.path.startswith("/api/sessions/"):
                    session_id = parsed.path.split("/")[-1]
                    try:
                        session = app.sessions.get_session(session_id)
                    except KeyError:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "session_not_found"})
                        return
                    self._json(HTTPStatus.OK, session.to_dict())
                    return
                self._serve_static(parsed.path)
            except Exception as exc:  # noqa: BLE001
                self._handle_unexpected(exc)

        def do_POST(self) -> None:  # noqa: N802
            try:
                parsed = urlparse(self.path)
                if not self._require_auth(parsed.path):
                    return
                payload = self._payload()
                if parsed.path == "/auth/login":
                    self._handle_login(payload)
                    return
                if parsed.path == "/auth/logout":
                    self._handle_logout()
                    return
                if parsed.path == "/api/projects":
                    project = app.memory.create_project(
                        title=str(payload.get("title", "")),
                        concept=str(payload.get("concept", "")),
                        style_goal=str(payload.get("style_goal", "")),
                        world_summary=str(payload.get("world_summary", "")),
                        character_summary=str(payload.get("character_summary", "")),
                        outline_summary=str(payload.get("outline_summary", "")),
                        current_stage=str(payload.get("current_stage", "")),
                    )
                    self._json(HTTPStatus.CREATED, project.to_dict())
                    return
                if parsed.path.startswith("/api/projects/") and parsed.path.endswith("/objects"):
                    parts = [item for item in parsed.path.split("/") if item]
                    if len(parts) < 4:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                        return
                    project_id = parts[2]
                    note = app.memory.create_object_note(
                        project_id=project_id,
                        object_type=str(payload.get("object_type", "note")),
                        title=str(payload.get("title", "")),
                        summary=str(payload.get("summary", "")),
                        linked_object_ids=[str(item) for item in payload.get("linked_object_ids", [])],
                        tags=[str(item) for item in payload.get("tags", [])],
                        template_inputs={
                            str(key): [str(item) for item in value]
                            for key, value in payload.get("template_inputs", {}).items()
                            if isinstance(value, list)
                        },
                    )
                    self._json(HTTPStatus.CREATED, note.to_dict())
                    return
                if parsed.path.startswith("/api/projects/") and "/drafts/import" in parsed.path:
                    parts = [item for item in parsed.path.split("/") if item]
                    if len(parts) < 4:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                        return
                    project_id = parts[2]
                    source_path = str(payload.get("source_path", ""))
                    try:
                        chapter = app.memory.import_draft_from_file(project_id, source_path)
                    except KeyError as exc:
                        self._json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
                        return
                    self._json(HTTPStatus.CREATED, chapter.to_dict())
                    return
                if parsed.path.startswith("/api/projects/") and parsed.path.endswith("/drafts"):
                    parts = [item for item in parsed.path.split("/") if item]
                    if len(parts) < 4:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                        return
                    project_id = parts[2]
                    chapter = app.memory.create_draft_chapter(
                        project_id=project_id,
                        title=str(payload.get("title", "")),
                    )
                    self._json(HTTPStatus.CREATED, chapter.to_dict())
                    return
                if parsed.path.startswith("/api/profile/pending/"):
                    parts = [item for item in parsed.path.split("/") if item]
                    if len(parts) < 5:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                        return
                    filename = parts[3]
                    action = parts[4]
                    try:
                        if action == "accept":
                            app.memory.accept_pending_profile(filename)
                            self._json(HTTPStatus.OK, {"ok": True})
                            return
                        if action == "reject":
                            app.memory.reject_pending_profile(filename)
                            self._json(HTTPStatus.OK, {"ok": True})
                            return
                    except KeyError:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "pending_profile_not_found"})
                        return
                    self._json(HTTPStatus.BAD_REQUEST, {"error": "invalid_action"})
                    return
                if parsed.path.startswith("/api/profile/reviews/"):
                    review_id = parsed.path.split("/")[-1]
                    try:
                        record = app.memory.review_memory_record(
                            review_id=review_id,
                            action=str(payload.get("action", "")),
                            revised_note=str(payload.get("revised_note", "")),
                        )
                    except KeyError:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "review_not_found"})
                        return
                    self._json(HTTPStatus.OK, record.to_dict())
                    return
                if parsed.path == "/api/chat/message":
                    if payload.get("mode") == "agent":
                        result = app.sessions.send_message_agent(
                            content=str(payload.get("content", "")),
                            session_id=payload.get("session_id"),
                            project_id=payload.get("project_id"),
                            goal=str(payload.get("goal", "")),
                        )
                        self._json(HTTPStatus.OK, result)
                        return
                    response = app.sessions.send_message(
                        content=str(payload.get("content", "")),
                        input_type=str(payload.get("input_type", "literature_chat")),
                        mode=str(payload.get("mode", "reader")),
                        task_type=str(payload.get("task_type", "discuss")),
                        session_id=payload.get("session_id"),
                        allow_rewrite=bool(payload.get("allow_rewrite", False)),
                        project_id=payload.get("project_id"),
                        goal=str(payload.get("goal", "")),
                        constraints=[str(item) for item in payload.get("constraints", [])],
                        target_object_type=payload.get("target_object_type"),
                        target_object_id=payload.get("target_object_id"),
                        linked_object_ids=[str(item) for item in payload.get("linked_object_ids", [])],
                        context_sources=[str(item) for item in payload.get("context_sources", [])],
                        context_object_ids=[str(item) for item in payload.get("context_object_ids", [])],
                        draft_context=payload.get("draft_context"),
                    )
                    self._json(HTTPStatus.OK, response.to_dict())
                    return
                if parsed.path.startswith("/api/chat/session/") and parsed.path.endswith("/close"):
                    session_id = parsed.path.split("/")[-2]
                    try:
                        session = app.sessions.close_session(session_id)
                    except KeyError:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "session_not_found"})
                        return
                    status = HTTPStatus.OK if session.latest_vault_write and session.latest_vault_write.success else HTTPStatus.INTERNAL_SERVER_ERROR
                    if session.latest_vault_write and not session.latest_vault_write.success:
                        body = session.to_dict()
                        body["error"] = "vault_write_failed"
                        self._json(status, body)
                        return
                    self._json(status, session.to_dict())
                    return
                if parsed.path == "/api/analysis/rewrite":
                    rewrite = app.sessions.rewrite(
                        content=str(payload.get("content", "")),
                        style_targets=payload.get("styles"),
                        project_id=payload.get("project_id"),
                    )
                    self._json(HTTPStatus.OK, rewrite.to_dict())
                    return
                if parsed.path == "/api/vault/sync-preview":
                    session_id = str(payload.get("session_id", ""))
                    try:
                        preview = app.sessions.sync_preview(session_id)
                    except KeyError:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "session_not_found"})
                        return
                    self._json(HTTPStatus.OK, preview)
                    return
                if parsed.path == "/api/tools/foreshadowing":
                    project_id = payload.get("project_id")
                    chapter_numbers = [int(n) for n in payload.get("chapter_numbers", [])]
                    project_ctx = None
                    chapters: list[dict] = []
                    if project_id:
                        try:
                            project_ctx = app.memory.load_project_context(project_id)
                        except KeyError:
                            pass
                    for num in chapter_numbers:
                        try:
                            ch = app.memory.get_draft_chapter(project_id or "", num)
                            chapters.append({"chapter_number": num, "content": ch.content})
                        except KeyError:
                            pass
                    result = app.provider_runtime.provider.check_foreshadowing(project_ctx, chapters)
                    self._json(HTTPStatus.OK, result)
                    return
                if parsed.path == "/api/tools/pacing":
                    project_id = payload.get("project_id")
                    chapter_number = payload.get("chapter_number")
                    chapter_text = str(payload.get("chapter_text", ""))
                    project_ctx = None
                    if project_id:
                        try:
                            project_ctx = app.memory.load_project_context(project_id)
                        except KeyError:
                            pass
                    if not chapter_text and project_id and chapter_number:
                        try:
                            ch = app.memory.get_draft_chapter(project_id, int(chapter_number))
                            chapter_text = ch.content
                        except (KeyError, ValueError):
                            pass
                    result = app.provider_runtime.provider.analyze_pacing(chapter_text, chapter_number, project_ctx)
                    self._json(HTTPStatus.OK, result)
                    return
                self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            except Exception as exc:  # noqa: BLE001
                self._handle_unexpected(exc)

        def do_PUT(self) -> None:  # noqa: N802
            try:
                parsed = urlparse(self.path)
                if not self._require_auth(parsed.path):
                    return
                payload = self._payload()
                if parsed.path.startswith("/api/projects/") and "/drafts/" in parsed.path:
                    parts = [item for item in parsed.path.split("/") if item]
                    if len(parts) < 5:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                        return
                    project_id = parts[2]
                    chapter_number = self._parse_int(parts[4], "chapter_number")
                    if chapter_number is None:
                        return
                    title = str(payload.get("title", ""))
                    content = str(payload.get("content", ""))
                    try:
                        chapter = app.memory.save_draft_chapter(project_id, chapter_number, title, content)
                    except KeyError:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "chapter_not_found"})
                        return
                    self._json(HTTPStatus.OK, {"ok": True, "word_count": chapter.word_count, "updated_at": chapter.updated_at})
                    return
                self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            except Exception as exc:  # noqa: BLE001
                self._handle_unexpected(exc)

        def do_DELETE(self) -> None:  # noqa: N802
            try:
                parsed = urlparse(self.path)
                if not self._require_auth(parsed.path):
                    return
                if parsed.path.startswith("/api/projects/") and "/drafts/" in parsed.path:
                    parts = [item for item in parsed.path.split("/") if item]
                    if len(parts) < 5:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                        return
                    project_id = parts[2]
                    chapter_number = self._parse_int(parts[4], "chapter_number")
                    if chapter_number is None:
                        return
                    try:
                        app.memory.delete_draft_chapter(project_id, chapter_number)
                    except KeyError:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "chapter_not_found"})
                        return
                    self._json(HTTPStatus.OK, {"ok": True})
                    return
                self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            except Exception as exc:  # noqa: BLE001
                self._handle_unexpected(exc)

        # ---------------- auth handlers ----------------

        def _handle_login(self, payload: dict) -> None:
            if not app.auth.is_password_configured():
                self._json(
                    HTTPStatus.OK,
                    {"ok": True, "authenticated": True, "password_configured": False, "mode": "single_user_local"},
                )
                return
            client_key = self._client_key()
            if rate_limiter.is_blocked(client_key):
                self._json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "too_many_attempts"})
                return
            candidate = str(payload.get("password", ""))
            if not app.auth.verify_password(candidate):
                rate_limiter.record_failure(client_key)
                self._json(HTTPStatus.UNAUTHORIZED, {"error": "invalid_password"})
                return
            rate_limiter.reset(client_key)
            self._json(
                HTTPStatus.OK,
                {"ok": True, "authenticated": True, "password_configured": True, "mode": "single_user_local"},
                extra_headers=[("Set-Cookie", app.auth.issue_cookie_header())],
            )

        def _handle_logout(self) -> None:
            extra_headers = (
                [("Set-Cookie", app.auth.clear_cookie_header())] if app.auth.is_password_configured() else None
            )
            self._json(
                HTTPStatus.OK,
                {"ok": True, "authenticated": False, "password_configured": app.auth.is_password_configured()},
                extra_headers=extra_headers,
            )

        # ---------------- helpers ----------------

        def _parse_int(self, raw: str, field: str) -> int | None:
            try:
                return int(raw)
            except (TypeError, ValueError):
                self._json(HTTPStatus.BAD_REQUEST, {"error": f"invalid_{field}", "value": raw})
                return None

        def _handle_unexpected(self, exc: Exception) -> None:
            traceback.print_exc()
            try:
                self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "internal_error", "detail": str(exc)})
            except Exception:  # noqa: BLE001
                pass

        def log_message(self, format: str, *args) -> None:  # noqa: A003
            return

        def _serve_static(self, path: str) -> None:
            relative = "index.html" if path in ("/", "") else path.lstrip("/")
            file_path = (config.static_dir / relative).resolve()
            if not str(file_path).startswith(str(config.static_dir.resolve())) or not file_path.exists():
                self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                return
            content_type, _ = mimetypes.guess_type(file_path.name)
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type or "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(file_path.read_bytes())

        def _payload(self) -> dict:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8")
            return json.loads(raw) if raw else {}

        def _json(self, status: HTTPStatus, payload: dict, extra_headers: list[tuple[str, str]] | None = None) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            if extra_headers:
                for key, value in extra_headers:
                    self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer((host, port), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.sessions.save()
        server.server_close()


def _print_startup_summary(config: AppConfig, host: str, port: int, app: LiteraryAIApp) -> None:
    print(f"Literary Reader AI running at http://{host}:{port}")
    print(f"Vault directory: {config.vault_dir}")
    print(f"Data directory: {config.data_dir}")
    print(f"Session file: {config.session_file}")
    print(app.provider_runtime.startup_message)
    print("Mode: single-user local workspace")
    if app.auth.is_password_configured():
        print("Auth: password-protected (LITERARY_AI_APP_PASSWORD configured)")
    else:
        print("Auth: open (no LITERARY_AI_APP_PASSWORD set; do not expose beyond localhost)")
    if config.public_base_url:
        print(f"Public base URL: {config.public_base_url}")
