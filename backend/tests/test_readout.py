"""The readout explains the decision; it never changes it. The Claude path is tested with the real SDK
against a fake HTTP transport, so no API key or network is needed."""

import json

import httpx2 as httpx

from app.analysis import ExperimentConfig, analyse
from app.readout import ReadoutWriter, summary
from app.simulate import SCENARIOS, config_for, generate


def _analysis(key="clear_win"):
    s = SCENARIOS[key]
    return analyse(generate(s), ExperimentConfig.from_dict(config_for(s)))


def test_template_readout_has_every_section_and_readable_names():
    out = ReadoutWriter(api_key="").write(_analysis("guardrail_regression"))
    text = out["readout"]
    for heading in (
        "**TL;DR**",
        "**What we tested**",
        "**Results**",
        "**Is the test trustworthy?**",
        "**Recommendation and next steps**",
    ):
        assert heading in text
    assert "page_load_ms" not in text and "page load ms" in text
    assert out["model"].startswith("offline template")


def test_summary_numbers_match_the_analysis():
    a = _analysis()
    s = summary(a)
    assert s["decision"]["verdict"] == a["decision"]["verdict"]
    assert abs(s["primary_metric"]["relative_lift"] - a["primary"]["rel_lift"]) < 1e-4


def test_claude_request_shape():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "id": "msg_test",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5-5",
                "content": [{"type": "text", "text": "**TL;DR**: Ship it."}],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 900, "output_tokens": 8},
            },
        )

    writer = ReadoutWriter(api_key="sk-test", model="claude-sonnet-5-5")
    assert writer.mode == "claude"
    writer._client = writer._client.with_options(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    out = writer.write(_analysis())

    assert seen["url"].endswith("/v1/messages")
    body = seen["body"]
    assert body["model"] == "claude-sonnet-5-5"
    assert "Use ONLY the numbers" in body["system"]
    payload = json.loads(body["messages"][0]["content"].removeprefix("Analysis:\n"))
    assert payload["decision"]["verdict"] == "ship"
    assert out == {**out, "readout": "**TL;DR**: Ship it.", "model": "claude-sonnet-5-5"}
