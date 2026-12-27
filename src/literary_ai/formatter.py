from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from typing import Any


def to_json(data: Any) -> str:
    if is_dataclass(data):
        payload = asdict(data)
    else:
        payload = data
    return json.dumps(payload, ensure_ascii=False, indent=2)
