"""A save refused by validation must not count as a reviewed page."""
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.tool_context import ToolContext                     # noqa: E402
from paperskill import review                                   # noqa: E402
from paperskill.config import Config                            # noqa: E402
from paperskill.tools import mark_reviewed                      # noqa: E402

NOTES = "Confirmed the reading order and the title heading on this page."


def run_review(tmp_path, monkeypatch, second_pass):
    """Drive review_page with a scripted agent. The page's heading lacks '#', so saving is refused."""
    path = tmp_path / "page-0001.json"
    path.write_text(json.dumps({"page": 1, "mode": "native", "reviewed": False, "review_notes": "", "items": [
        {"id": "a", "kind": "heading", "markdown": "Title", "bbox": [0, 0, 9, 9]}]}))
    preview = tmp_path / "p.jpg"
    preview.write_bytes(b"x")
    prompts, replies = [], []

    async def finish(ctx):
        args = json.dumps({"review_notes": NOTES})
        tc = ToolContext(context=ctx, tool_name="mark_reviewed", tool_call_id="1", tool_arguments=args)
        replies.append(await mark_reviewed.on_invoke_tool(tc, args))

    async def fake_run(agent, input, context, max_turns):
        prompts.append(input[0]["content"][0]["text"])
        if len(prompts) == 2:
            second_pass(context.editor)
        await finish(context)
        return SimpleNamespace(final_output="done")

    monkeypatch.setattr(review.Runner, "run", fake_run)
    monkeypatch.setattr(review, "encode_image", lambda p: {})
    b = SimpleNamespace(page_path=lambda *a: path, preview_path=lambda *a: preview, source_pdf=lambda *a: None)
    ledger = SimpleNamespace(record_run_result=lambda **k: None)
    rec = asyncio.run(review.review_page(b, Config(), ledger, None, "s", 1))
    return rec, json.loads(path.read_text()), prompts, replies


def test_refused_save_gets_the_finishing_pass_with_the_reason(tmp_path, monkeypatch):
    rec, disk, prompts, replies = run_review(tmp_path, monkeypatch, lambda e: e.set_markdown("a", "## Title"))
    assert "refusing to save" in replies[0]
    assert len(prompts) == 2 and "block saving" in prompts[1] and "no leading '#'" in prompts[1]
    assert rec["status"] == "reviewed" and disk["reviewed"] is True
    assert rec["ops"].count("mark_reviewed") == 1


def test_page_that_stays_blocked_is_not_reported_reviewed(tmp_path, monkeypatch):
    rec, disk, _, _ = run_review(tmp_path, monkeypatch, lambda e: None)
    assert rec["status"] == "incomplete" and not disk["reviewed"]
    assert any("no leading '#'" in p for p in rec["blocked"])
