from __future__ import annotations

import os
import secrets
from collections import ChainMap
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .remote import ProviderError, chat_endpoint, resolve_wire_api


MODEL_KEYS = (
    "LITERARY_AI_DEFAULT_MODEL",
    "LITERARY_AI_PROVIDER", "LITERARY_AI_BASE_URL", "LITERARY_AI_API_KEY", "LITERARY_AI_MODEL",
    "LITERARY_AI_WIRE_API", "LITERARY_AI_REASONING_EFFORT", "LITERARY_AI_RESPONSES_STREAM",
)


def _selected_model(source: Mapping[str, str]) -> Mapping[str, str]:
    """Resolve one explicitly selected profile without borrowing another profile's credentials."""
    profile = source.get("LITERARY_AI_DEFAULT_MODEL", "").strip().lower()
    if not profile:
        return source
    if profile == "heuristic":
        return {"LITERARY_AI_PROVIDER": "heuristic"}
    if profile not in ("deepseek_flash", "deepseek_pro", "gpt"):
        raise ValueError("LITERARY_AI_DEFAULT_MODEL 仅支持 deepseek_flash、deepseek_pro、gpt 或 heuristic。")

    def required(name: str, alias: str = "") -> str:
        value = source.get(name, source.get(alias, "") if alias else "").strip()
        if not value:
            raise ValueError(f"模型配置 {profile} 缺少 {name}。")
        return value

    if profile == "gpt":
        provider = source.get("GPT_PROVIDER") or source.get("GPT_AI_PROVIDER") or "gpt"
        base = required("GPT_BASE_URL")
        key = required("GPT_API_KEY", "GPT_LITERARY_AI_API_KEY")
        model = required("GPT_MODEL", "GPT_AI_MODEL")
    else:
        provider = "deepseek"
        base = required("DEEPSEEK_BASE_URL")
        key = required("DEEPSEEK_API_KEY")
        model = required(profile.upper() + "_MODEL")
        # An official host without a path uses /responses, not the generic /v1 prefix.
        if base.rstrip("/").lower() == "https://api.deepseek.com":
            base = base.rstrip("/") + "/responses"

    return {
        "LITERARY_AI_PROVIDER": provider,
        "LITERARY_AI_BASE_URL": base,
        "LITERARY_AI_API_KEY": key,
        "LITERARY_AI_MODEL": model,
        "LITERARY_AI_WIRE_API": resolve_wire_api(base),
        "LITERARY_AI_RESPONSES_STREAM": "auto" if profile == "gpt" else "true",
    }


def _read_dotenv(path: str | Path) -> dict[str, str]:
    """解析 KEY=VALUE（支持 export、引号和 UTF-8 BOM），不改变进程环境。"""
    env_path = Path(path)
    if not env_path.is_file():
        return {}
    values: dict[str, str] = {}
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values.setdefault(key, value)
    return values


def load_dotenv(path: str | Path) -> dict[str, str]:
    """兼容显式加载 .env 的调用者：只注入缺失的键，不覆盖已有环境变量。"""
    injected: dict[str, str] = {}
    for key, value in _read_dotenv(path).items():
        if key in os.environ:
            continue
        os.environ[key] = value
        injected[key] = value
    return injected


@dataclass(frozen=True)
class AppConfig:
    root_dir: Path
    vault_dir: Path
    data_dir: Path
    logs_dir: Path
    session_file: Path
    prompts_dir: Path
    static_dir: Path
    provider_name: str = "openai_compatible"
    language: str = "zh-CN"
    host: str = "127.0.0.1"
    port: int = 8765
    app_password: str | None = None
    auth_secret: str = ""
    public_base_url: str | None = None
    trust_proxy: bool = False
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    max_ctx: int = 120000
    ctx_reserve: int = 8000
    deployment_mode: str = "local"
    auth_secret_ephemeral: bool = False
    cookie_secure: bool = False
    max_body_bytes: int = 2 * 1024 * 1024
    model_source: str = "explicit"
    llm_wire_api: str = ""
    llm_reasoning_effort: str = ""
    llm_responses_stream: bool | None = None

    def __post_init__(self) -> None:
        # Direct construction (tests/embedding) and .env loading must agree.
        protocol = resolve_wire_api(self.llm_base_url or "", self.llm_wire_api, self.provider_name)
        object.__setattr__(self, "llm_wire_api", protocol)

    @property
    def is_server_mode(self) -> bool:
        return self.deployment_mode == "server"

    @classmethod
    def from_root(cls, root: str | Path | None = None) -> "AppConfig":
        root_dir = Path(root or Path.cwd()).resolve()
        project = _read_dotenv(root_dir / ".env")
        settings = ChainMap(os.environ, project)
        deployment_mode = settings.get("LITERARY_AI_DEPLOYMENT_MODE", "local").strip().lower() or "local"

        # 地址和密钥必须来自同一套配置，不能用旧的用户变量补齐项目缺失的字段。
        use_project_model = any(key in project for key in MODEL_KEYS) and (
            deployment_mode == "local" or not any(key in os.environ for key in MODEL_KEYS)
        )
        model = _selected_model(project if use_project_model else os.environ)

        vault_dir = _resolve_config_path(settings.get("LITERARY_AI_VAULT_DIR", "vault"), root_dir)
        data_dir = _resolve_config_path(settings.get("LITERARY_AI_DATA_DIR", "data"), root_dir)
        logs_dir = data_dir / "logs"
        session_file = _resolve_config_path(
            settings.get("LITERARY_AI_SESSION_FILE", str(data_dir / "sessions.json")),
            root_dir,
        )
        public_base_url = settings.get("LITERARY_AI_PUBLIC_BASE_URL")
        configured_secret = settings.get("LITERARY_AI_AUTH_SECRET", "").strip()
        auth_secret = configured_secret or _generate_ephemeral_auth_secret()
        cookie_secure = _as_bool(settings.get("LITERARY_AI_COOKIE_SECURE"))
        if public_base_url and public_base_url.lower().startswith("https://"):
            cookie_secure = True
        return cls(
            root_dir=root_dir,
            vault_dir=vault_dir,
            data_dir=data_dir,
            logs_dir=logs_dir,
            session_file=session_file,
            prompts_dir=root_dir / "prompts",
            static_dir=root_dir / "src" / "literary_ai" / "web",
            provider_name=model.get("LITERARY_AI_PROVIDER", "").strip() or "openai_compatible",
            host=settings.get("LITERARY_AI_HOST", "127.0.0.1"),
            port=int(settings.get("LITERARY_AI_PORT", "8765")),
            app_password=settings.get("LITERARY_AI_APP_PASSWORD"),
            auth_secret=auth_secret,
            auth_secret_ephemeral=not bool(configured_secret),
            public_base_url=public_base_url,
            trust_proxy=_as_bool(settings.get("LITERARY_AI_TRUST_PROXY")),
            llm_base_url=model.get("LITERARY_AI_BASE_URL"),
            llm_api_key=model.get("LITERARY_AI_API_KEY"),
            llm_model=model.get("LITERARY_AI_MODEL"),
            llm_wire_api=model.get("LITERARY_AI_WIRE_API", ""),
            llm_reasoning_effort=model.get("LITERARY_AI_REASONING_EFFORT", "").strip().lower(),
            llm_responses_stream=_responses_stream_setting(model.get("LITERARY_AI_RESPONSES_STREAM", "")),
            max_ctx=int(settings.get("LITERARY_AI_MAX_CTX", "120000")),
            ctx_reserve=int(settings.get("LITERARY_AI_CTX_RESERVE", "8000")),
            deployment_mode=deployment_mode,
            model_source=".env" if use_project_model else "environment",
            cookie_secure=cookie_secure,
            max_body_bytes=max(1024, int(settings.get("LITERARY_AI_MAX_BODY_BYTES", str(2 * 1024 * 1024)))),
        )

    def validate_for_startup(self) -> None:
        if self.llm_wire_api not in {"chat", "responses"}:
            raise ValueError("LITERARY_AI_WIRE_API 只能是 chat 或 responses。")
        if self.llm_base_url and self.provider_name.lower() != "heuristic":
            try:
                chat_endpoint(self.llm_base_url, self.llm_wire_api)
            except ProviderError as exc:
                raise ValueError(str(exc)) from None
        if self.deployment_mode not in {"local", "server"}:
            raise ValueError("LITERARY_AI_DEPLOYMENT_MODE 只能是 local 或 server。")
        if self.is_server_mode:
            if _is_placeholder_secret(self.app_password):
                raise ValueError("服务器模式必须设置真实的 LITERARY_AI_APP_PASSWORD，不能使用模板占位符。")
            if self.auth_secret_ephemeral or _is_placeholder_secret(self.auth_secret):
                raise ValueError("服务器模式必须设置稳定的 LITERARY_AI_AUTH_SECRET，不能使用模板占位符。")
            if self.host in {"127.0.0.1", "localhost", "::1"}:
                print("[literary-ai] warning: server mode is bound to localhost; use 0.0.0.0 inside a container or server.")


def _resolve_config_path(value: str | Path, root_dir: Path) -> Path:
    """Resolve relative storage paths from the configured application root."""
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = root_dir / path
    return path.resolve()


def _responses_stream_setting(raw: str) -> bool | None:
    value = raw.strip().lower()
    if value in ("", "auto"):
        return None
    if value not in ("true", "false"):
        raise ValueError("LITERARY_AI_RESPONSES_STREAM 只能是 auto、true 或 false。")
    return value == "true"


def _as_bool(raw: str | None) -> bool:
    return (raw or "").strip().lower() in {"1", "true", "yes", "on"}


def _generate_ephemeral_auth_secret() -> str:
    generated = secrets.token_hex(32)
    print(
        "[literary-ai] LITERARY_AI_AUTH_SECRET not set; generated an ephemeral secret. "
        "Existing login cookies will be invalidated on every restart. "
        "Set LITERARY_AI_AUTH_SECRET to a stable value to keep sessions persistent."
    )
    return generated


def _resolve_auth_secret() -> str:
    """Backward-compatible helper kept for callers that used the old private helper."""
    configured = os.getenv("LITERARY_AI_AUTH_SECRET", "").strip()
    return configured or _generate_ephemeral_auth_secret()


def _is_placeholder_secret(value: str | None) -> bool:
    if not value or not value.strip():
        return True
    normalized = value.strip().lower()
    markers = (
        "change-me",
        "replace-with",
        "your-",
        "请设置",
        "请替换",
    )
    return any(marker in normalized for marker in markers)
