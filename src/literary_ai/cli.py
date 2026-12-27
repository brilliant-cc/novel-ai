from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from .config import AppConfig
from .formatter import to_json
from .server import run_server
from .workflows import LiteraryAIApp


def _build_app(root: str | None) -> LiteraryAIApp:
    return LiteraryAIApp(AppConfig.from_root(root))


def _resolve_text(text: str | None, file_path: str | None) -> str:
    if text:
        return text
    if file_path:
        return Path(file_path).read_text(encoding="utf-8")
    raise SystemExit("必须提供 --text 或 --file。")


def _emit(result) -> None:
    print(result.summary)
    print(to_json(result.to_dict()))


def analyze_text_main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="analyze-text")
    parser.add_argument("--root", default=".")
    parser.add_argument("--text")
    parser.add_argument("--file")
    parser.add_argument("--input-type", default="text_fragment")
    parser.add_argument("--intent-hint")
    args = parser.parse_args(argv)
    app = _build_app(args.root)
    result = app.analyze_text(content=_resolve_text(args.text, args.file), input_type=args.input_type, intent_hint=args.intent_hint)
    _emit(result)


def rewrite_text_main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="rewrite-text")
    parser.add_argument("--root", default=".")
    parser.add_argument("--text")
    parser.add_argument("--file")
    parser.add_argument("--style", action="append")
    args = parser.parse_args(argv)
    app = _build_app(args.root)
    result = app.rewrite_text(content=_resolve_text(args.text, args.file), style_targets=args.style)
    _emit(result)


def reflect_chat_main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="reflect-chat")
    parser.add_argument("--root", default=".")
    parser.add_argument("--text")
    parser.add_argument("--file")
    args = parser.parse_args(argv)
    app = _build_app(args.root)
    result = app.reflect_chat(content=_resolve_text(args.text, args.file))
    _emit(result)


def refresh_profile_main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="refresh-profile")
    parser.add_argument("--root", default=".")
    args = parser.parse_args(argv)
    app = _build_app(args.root)
    result = app.refresh_profile()
    _emit(result)


def create_project_main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="create-project")
    parser.add_argument("--root", default=".")
    parser.add_argument("--title", required=True)
    parser.add_argument("--concept", default="")
    parser.add_argument("--style-goal", default="")
    parser.add_argument("--world-summary", default="")
    parser.add_argument("--character-summary", default="")
    parser.add_argument("--outline-summary", default="")
    parser.add_argument("--current-stage", default="")
    args = parser.parse_args(argv)
    app = _build_app(args.root)
    result = app.create_project(
        title=args.title,
        concept=args.concept,
        style_goal=args.style_goal,
        world_summary=args.world_summary,
        character_summary=args.character_summary,
        outline_summary=args.outline_summary,
        current_stage=args.current_stage,
    )
    _emit(result)


def list_projects_main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="list-projects")
    parser.add_argument("--root", default=".")
    args = parser.parse_args(argv)
    app = _build_app(args.root)
    _emit(app.list_projects())


def generate_scene_main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="generate-scene")
    parser.add_argument("--root", default=".")
    parser.add_argument("--project-id")
    parser.add_argument("--text")
    parser.add_argument("--file")
    parser.add_argument("--goal", default="")
    parser.add_argument("--constraint", action="append")
    args = parser.parse_args(argv)
    app = _build_app(args.root)
    response = app.sessions.send_message(
        content=_resolve_text(args.text, args.file),
        input_type="writing_block",
        mode="editor",
        task_type="generate_scene",
        project_id=args.project_id,
        goal=args.goal,
        constraints=args.constraint or [],
    )
    print(response.summary)
    print(to_json(response.to_dict()))


def serve_web_main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="serve-literary-ai")
    parser.add_argument("--root", default=".")
    parser.add_argument("--host")
    parser.add_argument("--port", type=int)
    args = parser.parse_args(argv)
    config = AppConfig.from_root(args.root)
    run_server(config=config, host=args.host or config.host, port=args.port or config.port)


def main(argv: Sequence[str] | None = None) -> None:
    # 直接以模块方式运行时必须读 sys.argv，否则 --root/--port 会被静默忽略。
    argv = list(sys.argv[1:] if argv is None else argv)
    command_map = {
        "analyze-text": analyze_text_main,
        "rewrite-text": rewrite_text_main,
        "reflect-chat": reflect_chat_main,
        "refresh-profile": refresh_profile_main,
        "create-project": create_project_main,
        "list-projects": list_projects_main,
        "generate-scene": generate_scene_main,
        "serve": serve_web_main,
    }
    if argv and argv[0] in command_map:
        command = argv.pop(0)
        command_map[command](argv)
        return
    serve_web_main(argv)


if __name__ == "__main__":
    main()
