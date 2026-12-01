"""AI provider 名是接口形态别名：responses ≡ codex，chat-vision ≡ qwen（旧名保留）。"""

from __future__ import annotations

import pytest

from smartaccess.runtime.adapters.ai_generator import (
    CHAT_VISION_PROVIDERS,
    RESPONSES_PROVIDERS,
    SmartAccessAiGenerator,
)


def _generator(provider: str, recorded: list[tuple[str, dict]]) -> SmartAccessAiGenerator:
    generator = SmartAccessAiGenerator(
        api_key="k",
        base_url="https://example.invalid/v1",
        model="m",
        provider=provider,
    )

    def fake_post(path, payload, *, timeout_seconds=None):
        recorded.append((path, payload))
        if path == "/responses":
            return {
                "output": [
                    {"type": "message", "content": [{"type": "output_text", "text": '{"ok": true}'}]}
                ]
            }
        return {"choices": [{"message": {"content": '{"ok": true}'}}]}

    generator._post = fake_post  # type: ignore[method-assign]
    return generator


@pytest.mark.parametrize("provider", sorted(RESPONSES_PROVIDERS))
def test_responses_providers_use_responses_api_with_images(provider: str) -> None:
    recorded: list[tuple[str, dict]] = []
    generator = _generator(provider, recorded)
    assert generator.supports_images is True
    assert "Responses" in generator.generator_label() and "vision" in generator.generator_label()

    payload = generator._build_payload("sys", "user", {})
    assert "input" in payload and "messages" not in payload
    assert generator._send(payload) == '{"ok": true}'
    assert [path for path, _ in recorded] == ["/responses"]


@pytest.mark.parametrize("provider", sorted(CHAT_VISION_PROVIDERS))
def test_chat_vision_providers_use_chat_completions_with_images(provider: str) -> None:
    recorded: list[tuple[str, dict]] = []
    generator = _generator(provider, recorded)
    assert generator.supports_images is True
    assert "Chat" in generator.generator_label() and "vision" in generator.generator_label()

    payload = generator._build_payload("sys", "user", {})
    assert "messages" in payload and "input" not in payload
    assert "chat_template_kwargs" in payload
    content = generator._chat_user_content(
        "user",
        {"screenshot": {"data": "AAAA", "mime_type": "image/png"}},
    )
    assert content[1]["type"] == "image_url"
    assert generator._send(payload) == '{"ok": true}'
    assert [path for path, _ in recorded] == ["/chat/completions"]


def test_legacy_names_are_kept_as_aliases() -> None:
    assert {"codex", "responses"} <= RESPONSES_PROVIDERS
    assert {"qwen", "chat-vision"} <= CHAT_VISION_PROVIDERS


def test_other_providers_stay_text_only_chat() -> None:
    recorded: list[tuple[str, dict]] = []
    generator = _generator("deepseek", recorded)

    assert generator.supports_images is False
    assert generator._chat_user_content("user", {"screenshot": {"data": "AAAA"}}) == "user"
    assert generator._send(generator._build_payload("sys", "user", {})) == '{"ok": true}'
    assert [path for path, _ in recorded] == ["/chat/completions"]
