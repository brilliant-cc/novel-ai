from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path


def load_dotenv(path: str | Path) -> dict[str, str]:
    """用标准库解析简单的 KEY=VALUE 形式的 .env 文件。

    只支持空行、# 注释、可选的 ``export `` 前缀，以及单/双引号包裹的值；
    不做变量展开。已存在的环境变量不会被覆盖，返回实际注入的键值。
    文件不存在时静默返回空 dict。
    """
    env_path = Path(path)
    if not env_path.is_file():
        return {}
    injected: dict[str, str] = {}
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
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
    provider_name: str = "mimo"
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

    @classmethod
    def from_root(cls, root: str | Path | None = None) -> "AppConfig":
        root_dir = Path(root or Path.cwd()).resolve()
        load_dotenv(root_dir / ".env")
        vault_dir = Path(os.getenv("LITERARY_AI_VAULT_DIR", root_dir / "vault")).resolve()
        data_dir = Path(os.getenv("LITERARY_AI_DATA_DIR", root_dir / "data")).resolve()
        logs_dir = data_dir / "logs"
        session_file = Path(os.getenv("LITERARY_AI_SESSION_FILE", data_dir / "sessions.json")).resolve()
        return cls(
            root_dir=root_dir,
            vault_dir=vault_dir,
            data_dir=data_dir,
            logs_dir=logs_dir,
            session_file=session_file,
            prompts_dir=root_dir / "prompts",
            static_dir=root_dir / "src" / "literary_ai" / "web",
            provider_name=os.getenv("LITERARY_AI_PROVIDER", "mimo"),
            host=os.getenv("LITERARY_AI_HOST", "127.0.0.1"),
            port=int(os.getenv("LITERARY_AI_PORT", "8765")),
            app_password=os.getenv("LITERARY_AI_APP_PASSWORD"),
            auth_secret=_resolve_auth_secret(),
            public_base_url=os.getenv("LITERARY_AI_PUBLIC_BASE_URL"),
            trust_proxy=os.getenv("LITERARY_AI_TRUST_PROXY", "").strip().lower() in {"1", "true", "yes", "on"},
            llm_base_url=os.getenv("LITERARY_AI_BASE_URL", "https://token-plan-cn.xiaomimimo.com/v1"),
            llm_api_key=os.getenv("LITERARY_AI_API_KEY"),
            llm_model=os.getenv("LITERARY_AI_MODEL"),
            max_ctx=int(os.getenv("LITERARY_AI_MAX_CTX", "120000")),
            ctx_reserve=int(os.getenv("LITERARY_AI_CTX_RESERVE", "8000")),
        )


def _resolve_auth_secret() -> str:
    secret = os.getenv("LITERARY_AI_AUTH_SECRET", "").strip()
    if secret:
        return secret
    generated = secrets.token_hex(32)
    print(
        "[literary-ai] LITERARY_AI_AUTH_SECRET not set; generated an ephemeral secret. "
        "Existing login cookies will be invalidated on every restart. "
        "Set LITERARY_AI_AUTH_SECRET to a stable value to keep sessions persistent."
    )
    return generated
