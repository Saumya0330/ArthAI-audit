"""Single-LLM-file guard (master C8, M3 §9.10).

Nothing under ``app/`` may import a provider SDK, hard-code a model id or call an LLM endpoint,
except ``app/llm/llm_service.py`` (created in M13). Until then this passes trivially.
"""
import re
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1] / "app"
ALLOWED = Path("llm") / "llm_service.py"

FORBIDDEN = [
    (re.compile(r"^\s*import\s+(anthropic|openai)\b", re.M), "imports an LLM SDK"),
    (re.compile(r"^\s*from\s+(anthropic|openai)\b", re.M), "imports an LLM SDK"),
    (re.compile(r"claude-", re.I), "hard-codes a Claude model id"),
    (re.compile(r"gpt-", re.I), "hard-codes a GPT model id"),
    (re.compile(r"api\.(anthropic|openai)\.com", re.I), "calls an LLM endpoint"),
]


def scan(root: Path) -> list[str]:
    violations: list[str] = []
    for path in sorted(root.rglob("*.py")):
        if path.relative_to(root) == ALLOWED:
            continue
        text = path.read_text(encoding="utf-8")
        for pattern, why in FORBIDDEN:
            if pattern.search(text):
                violations.append(f"{path.relative_to(root).as_posix()}: {why}")
    return violations


def test_app_has_no_llm_usage_outside_the_llm_service():
    assert scan(APP_ROOT) == []


def test_the_guard_actually_catches_violations(tmp_path):
    (tmp_path / "llm").mkdir()
    (tmp_path / "llm" / "llm_service.py").write_text("import anthropic\nMODEL = 'claude-opus-5-5'\n")  # the one allowed place
    assert scan(tmp_path) == []

    (tmp_path / "agents.py").write_text("import anthropic\n")
    (tmp_path / "pick.py").write_text("MODEL = 'claude-opus-5-5'\n")
    (tmp_path / "other.py").write_text("from openai import OpenAI\nx = 'gpt-4o'\n")
    (tmp_path / "http.py").write_text("URL = 'https://api.anthropic.com/v1/messages'\n")
    found = scan(tmp_path)
    assert "agents.py: imports an LLM SDK" in found and "pick.py: hard-codes a Claude model id" in found
    assert "other.py: imports an LLM SDK" in found and "other.py: hard-codes a GPT model id" in found
    assert "http.py: calls an LLM endpoint" in found
    # a nested copy of the file name is NOT exempt - only app/llm/llm_service.py is
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "llm_service.py").write_text("import anthropic\n")
    assert "sub/llm_service.py: imports an LLM SDK" in scan(tmp_path)
