from __future__ import annotations

import json
import logging
import mimetypes
import signal
import threading
import time
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

from .auth import CSRF_HEADER
from .config import AppConfig
from .remote import ProviderError
from .storage import WorkspaceError, identifier
from .workflows import LiteraryAIApp


AUTH_WHITELIST_PATHS = {"/auth/login", "/auth/logout", "/auth/status", "/healthz", "/readyz"}
STATIC_LOGIN_ASSETS = {"/", "", "/index.html", "/styles.css", "/app.js", "/favicon.ico"}

LOGIN_RATE_WINDOW_SEC = 60
LOGIN_RATE_MAX_FAIL = 5
MUTATING_METHODS = {"POST", "PUT", "DELETE"}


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
    config.validate_for_startup()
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

        def _require_csrf(self, path: str, method: str) -> bool:
            """Protect cookie-authenticated state changes from cross-site requests."""
            if method not in MUTATING_METHODS or path == "/auth/login":
                return True
            if not (app.auth.is_password_configured() or config.is_server_mode):
                return True
            if app.auth.validate_csrf_token(self.headers.get(CSRF_HEADER)):
                return True
            self._json(HTTPStatus.FORBIDDEN, {"error": "csrf_failed", "message": "请求校验失败，请刷新页面后重试。"})
            return False

        # ---------------- HTTP verbs ----------------

        def _dispatch(self) -> None:
            path = urlparse(self.path).path
            try:
                if not self._require_auth(path):
                    return
                method = self.command
                if not self._require_csrf(path, method):
                    return
                if method == "GET" and path == "/healthz":
                    self._json(HTTPStatus.OK, {"status": "ok"})
                    return
                if method == "GET" and path == "/readyz":
                    ready = config.vault_dir.is_dir() and config.data_dir.is_dir()
                    self._json(HTTPStatus.OK if ready else HTTPStatus.SERVICE_UNAVAILABLE,
                               {"status": "ready" if ready else "not_ready"})
                    return
                data = self._payload() if method in {"POST", "PUT"} else {}
                if not isinstance(data, dict):
                    raise WorkspaceError("invalid_json", "请提交 JSON 对象。")
                if method == "GET" and path == "/auth/status":
                    authenticated = self._is_authed()
                    response = {"authenticated": authenticated,
                                "password_configured": app.auth.is_password_configured(),
                                "mode": "single_user_server" if config.is_server_mode else "single_user_local"}
                    if authenticated or not app.auth.is_password_configured():
                        response["csrf_token"] = app.auth.issue_csrf_token()
                    self._json(HTTPStatus.OK, response)
                elif method == "POST" and path == "/auth/login":
                    self._handle_login(data)
                elif method == "POST" and path == "/auth/logout":
                    self._handle_logout()
                elif path.startswith("/api/"):
                    parts = [identifier(unquote(p)) for p in path.strip("/").split("/")[1:]]
                    status, payload = self._api(method, parts, data)
                    self._json(status, payload)
                elif method == "GET":
                    self._serve_static(path)
                else:
                    self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            except WorkspaceError as exc:
                self._json(HTTPStatus(exc.status), {"error": exc.code, "message": str(exc)})
            except (KeyError, FileNotFoundError):
                self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            except FileExistsError:
                self._json(HTTPStatus.CONFLICT, {"error": "already_exists", "message": "文件已存在，未覆盖原稿。"})
            except (ValueError, TypeError, AttributeError):
                self._json(HTTPStatus.BAD_REQUEST, {"error": "invalid_input", "message": "请检查输入内容、编号和数据格式。"})
            except ProviderError as exc:
                logging.getLogger(__name__).warning("Model request failed: %s status=%s", exc.code, exc.upstream_status)
                # Upstream 401/403 must not invalidate the user's workspace login.
                self._json(HTTPStatus.BAD_GATEWAY, {"error": exc.code, "message": str(exc)})
            except Exception:
                traceback.print_exc()
                self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "internal_error"})

        do_GET = do_POST = do_PUT = do_DELETE = _dispatch

        def _api(self, method: str, parts: list[str], data: dict) -> tuple[HTTPStatus, dict]:
            ok, created = HTTPStatus.OK, HTTPStatus.CREATED
            memory, workspace = app.memory, app.workspace
            match method, parts:
                case "POST", ["model", "test"]:
                    return ok, workspace.test_model()
                case "GET", ["workspace", pid]:
                    return ok, workspace.overview(pid)
                case "GET", ["projects"]:
                    return ok, {"projects": [p.to_dict() for p in memory.list_projects()]}
                case "POST", ["projects"]:
                    return created, workspace.project(data)
                case "GET", ["projects", pid]:
                    return ok, memory.load_project_context(pid).to_dict()
                case "PUT", ["projects", pid]:
                    return ok, workspace.project(data, pid)
                case "GET", ["projects", pid, "plans"]:
                    return ok, app.planning.listing(pid)
                case "POST", ["projects", pid, "plans"]:
                    return created, app.planning.save(pid, data)
                case "PUT", ["projects", pid, "plans", key]:
                    return ok, app.planning.save(pid, data, key)
                case "DELETE", ["projects", pid, "plans", key]:
                    return ok, app.planning.delete(pid, key)
                case "POST", ["projects", pid, "migration", "preview" | "apply" as action]:
                    return ok, app.planning.migrate(pid, apply=action == "apply", preview_id=data.get("preview_id"))
                case "POST", ["projects", pid, "generation", "scene" | "task"]:
                    return created, app.candidates.generate(pid, data)
                case "GET" | "PUT", ["candidates", key]:
                    return ok, app.candidates.handle(key, "get" if method == "GET" else "edit", data)
                case "POST", ["candidates", key, "apply" | "reject" as action]:
                    return ok, app.candidates.handle(key, action, data)
                case "GET", ["projects", pid, "drafts"]:
                    return ok, {"chapters": [d.to_dict() for d in memory.list_draft_chapters(pid)]}
                case "GET", ["projects", pid, "drafts", num]:
                    return ok, memory.draft_snapshot(pid, int(num))
                case "POST", ["projects", pid, "drafts"]:
                    return created, workspace.draft(pid, "create", data)
                case "POST", ["projects", pid, "drafts", "import"]:
                    return created, workspace.draft(pid, "import", data)
                case "PUT" | "DELETE", ["projects", pid, "drafts", num]:
                    return ok, workspace.draft(pid, method.lower(), data, int(num))
                case "GET", ["projects", pid, "objects", kind]:
                    return ok, {"objects": [n.to_dict() for n in memory.list_object_notes(pid, kind)]}
                case "GET", ["projects", pid, "objects", kind, key]:
                    return ok, memory.get_object_note(pid, kind, key).to_dict()
                case "POST", ["projects", pid, "objects"]:
                    return created, workspace.create_object(pid, data)
                case "GET", ["profile", "current"]:
                    return ok, memory.load_profile_bundle()
                case "GET", ["profile", "reviews"]:
                    return ok, {"reviews": [r.to_dict() for r in memory.load_memory_reviews()]}
                case "POST", ["profile", "reviews", key]:
                    return ok, memory.review_memory_record(key, data.get("action", ""), data.get("revised_note", "")).to_dict()
                case "GET", ["profile", "pending"]:
                    return ok, {"pending": memory.list_pending_profiles()}
                case "POST", ["profile", "pending", name, "accept" | "reject" as action]:
                    handler = memory.accept_pending_profile if action == "accept" else memory.reject_pending_profile
                    handler(name)
                    return ok, {"ok": True}
                case "GET", ["vault", "files"]:
                    return ok, {"files": memory.scan_vault_markdown_files()}
                case "POST", ["vault", "read"]:
                    return ok, workspace.read_file(data.get("path", ""))
                case "GET", ["sessions", key]:
                    return ok, app.sessions.get_session(key).to_dict()
                case "POST", ["chat", "message"]:
                    return ok, workspace.chat(data)
                case "POST", ["chat", "session", key, "close"]:
                    return ok, workspace.close(key)
                case "POST", ["vault", "sync-preview"]:
                    return ok, app.sessions.sync_preview(data.get("session_id", ""))
                case "POST", ["analysis", "rewrite"]:
                    return ok, workspace.tool("rewrite", data)
                case "POST", ["tools", "pacing" | "foreshadowing" as tool]:
                    return ok, workspace.tool(tool, data)
                case _:
                    return HTTPStatus.NOT_FOUND, {"error": "not_found"}

        # ---------------- auth handlers ----------------

        def _handle_login(self, payload: dict) -> None:
            if not app.auth.is_password_configured():
                self._json(
                    HTTPStatus.OK,
                    {"ok": True, "authenticated": True, "password_configured": False,
                     "mode": "single_user_server" if config.is_server_mode else "single_user_local",
                     "csrf_token": app.auth.issue_csrf_token()},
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
                {"ok": True, "authenticated": True, "password_configured": True,
                 "mode": "single_user_server" if config.is_server_mode else "single_user_local",
                 "csrf_token": app.auth.issue_csrf_token()},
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

        def log_message(self, format: str, *args) -> None:  # noqa: A003
            return

        def _serve_static(self, path: str) -> None:
            relative = "index.html" if path in ("/", "") else path.lstrip("/")
            file_path = (config.static_dir / relative).resolve()
            if not file_path.is_relative_to(config.static_dir.resolve()) or not file_path.is_file():
                self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
                return
            content_type, _ = mimetypes.guess_type(file_path.name)
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type or "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(file_path.read_bytes())

        def _payload(self) -> dict:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError as exc:
                raise WorkspaceError("invalid_content_length", "请求体长度无效。") from exc
            if length > config.max_body_bytes:
                raise WorkspaceError("payload_too_large", "请求内容过大，请拆分后重试。", status=413)
            if length <= 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8")
            return json.loads(raw) if raw else {}

        def _json(self, status: HTTPStatus, payload: dict, extra_headers: list[tuple[str, str]] | None = None) -> None:
            if status >= 400:
                messages = {"invalid_password": "口令错误，请重试。", "unauthorized": "请先登录。",
                            "too_many_attempts": "尝试次数过多，请一分钟后再试。", "not_found": "未找到请求的作品或记录。",
                            "csrf_failed": "请求校验失败，请刷新页面后重试。", "payload_too_large": "请求内容过大，请拆分后重试。"}
                payload.setdefault("message", messages.get(payload.get("error"), "处理失败，请检查服务日志。"))
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if extra_headers:
                for key, value in extra_headers:
                    self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer((host, port), Handler)
    # Let ThreadingMixIn wait for in-flight requests during server_close().
    # This matters for Docker SIGTERM: a long model request must finish before
    # the process writes its final session snapshot and exits.
    server.daemon_threads = False
    server.block_on_close = True
    previous_handlers: dict[int, object] = {}

    def _shutdown(signum, _frame) -> None:
        print(f"[literary-ai] received signal {signum}; shutting down gracefully")
        threading.Thread(target=server.shutdown, name="literary-ai-shutdown", daemon=True).start()

    can_install_signals = threading.current_thread() is threading.main_thread()
    if can_install_signals:
        for signum in (signal.SIGTERM, getattr(signal, "SIGINT", signal.SIGTERM)):
            previous_handlers[signum] = signal.getsignal(signum)
            signal.signal(signum, _shutdown)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.sessions.save()
        server.server_close()
        if can_install_signals:
            for signum, handler in previous_handlers.items():
                signal.signal(signum, handler)


def _print_startup_summary(config: AppConfig, host: str, port: int, app: LiteraryAIApp) -> None:
    print(f"Literary Reader AI running at http://{host}:{port}")
    print(f"Vault directory: {config.vault_dir}")
    print(f"Data directory: {config.data_dir}")
    print(f"Session file: {config.session_file}")
    print(f"{app.provider_runtime.startup_message} | model_source={config.model_source}")
    print(f"Mode: single-user {'server' if config.is_server_mode else 'local'} workspace")
    if app.auth.is_password_configured():
        print("Auth: password-protected (LITERARY_AI_APP_PASSWORD configured)")
    else:
        print("Auth: open (no LITERARY_AI_APP_PASSWORD set; do not expose beyond localhost)")
    if config.public_base_url:
        print(f"Public base URL: {config.public_base_url}")
