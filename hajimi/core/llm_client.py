"""OpenAI-compatible streaming LLM client (BYOK) with QThread worker."""

from __future__ import annotations

import json
from typing import Iterator

import httpx
from PySide6.QtCore import QThread, Signal

from core.config_store import AppConfig, get_affection_info, get_preset
from core.persona import build_system_prompt, parse_mood_from_reply, strip_incomplete_mood_tag


def _normalize_completions_url(base_url: str) -> str:
    url = base_url.strip().rstrip("/")
    if url.endswith("/chat/completions"):
        return url
    return f"{url}/chat/completions"


def _build_headers(api_key: str) -> dict[str, str]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
    }
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    return headers


def stream_chat_completion(
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict[str, str]],
    temperature: float = 0.85,
    timeout: float = 45.0,
) -> Iterator[str]:
    """Yield incremental content tokens from an OpenAI-compatible SSE endpoint."""
    url = _normalize_completions_url(base_url)
    payload = {
        "model": model.strip(),
        "messages": messages,
        "temperature": temperature,
        "stream": True,
    }
    with httpx.Client(timeout=httpx.Timeout(timeout, connect=15.0)) as client:
        with client.stream("POST", url, headers=_build_headers(api_key), json=payload) as resp:
            if resp.status_code >= 400:
                body = resp.read().decode("utf-8", errors="ignore")[:300]
                raise RuntimeError(_friendly_http_error(resp.status_code, body))

            for raw_line in resp.iter_lines():
                if not raw_line:
                    continue
                line = raw_line.strip()
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    event = json.loads(data_str)
                except json.JSONDecodeError:
                    continue
                choices = event.get("choices")
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                piece = delta.get("content")
                if piece:
                    yield str(piece)


def test_connection(base_url: str, api_key: str, model: str, provider: str = "custom") -> tuple[bool, str]:
    """Quick non-streaming health check for the Settings dialog."""
    preset = get_preset(provider)
    if not base_url.strip():
        return False, "请先填写接口地址（Base URL）"
    if not model.strip():
        return False, "请先填写模型名称"
    if preset.needs_key and not api_key.strip():
        return False, "请先粘贴你的 API Key"

    url = _normalize_completions_url(base_url)
    payload = {
        "model": model.strip(),
        "messages": [{"role": "user", "content": "回复两个字：喵~"}],
        "max_tokens": 16,
        "stream": False,
    }
    try:
        with httpx.Client(timeout=httpx.Timeout(20.0, connect=10.0)) as client:
            resp = client.post(url, headers=_build_headers(api_key), json=payload)
            if resp.status_code >= 400:
                body = resp.read().decode("utf-8", errors="ignore")[:240]
                return False, _friendly_http_error(resp.status_code, body)
            data = resp.json()
            reply = (
                data.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
                .strip()
            )
            return True, f"连接成功！哈基米回应：{reply or '喵~'}"
    except httpx.ConnectError:
        return False, "连接失败：无法连上接口服务器，请检查网络或代理设置"
    except httpx.TimeoutException:
        return False, "连接超时：服务器响应过慢，请稍后再试"
    except Exception as exc:
        return False, f"测试失败：{exc}"


def _friendly_http_error(status: int, body: str) -> str:
    if status == 401:
        return "API Key 无效或已过期（401）"
    if status == 402:
        return "账号余额不足（402）"
    if status == 403:
        return "没有该模型的访问权限（403）"
    if status == 404:
        return "接口地址或模型名称不存在（404）"
    if status == 429:
        return "请求过于频繁或额度已满（429）"
    if status >= 500:
        return f"模型服务暂时异常（{status}）"
    try:
        parsed = json.loads(body)
        msg = parsed.get("error", {}).get("message")
        if msg:
            return f"接口报错（{status}）：{msg[:100]}"
    except Exception:
        pass
    return f"接口报错（HTTP {status}）"


class LLMStreamWorker(QThread):
    """Background streaming worker so the Qt desktop pet stays 60fps responsive."""

    partial_text = Signal(str)
    finished_reply = Signal(str, str)  # (clean_reply, mood)
    failed = Signal(str)

    def __init__(
        self,
        cfg: AppConfig,
        history: list[dict[str, str]],
        user_text: str,
        desktop_context: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._cfg = cfg
        self._history = list(history)
        self._user_text = user_text
        self._desktop_context = desktop_context
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        lv, title, _ = get_affection_info(self._cfg.affection_points)
        system_prompt = build_system_prompt(
            master_title=self._cfg.master_title or "主人",
            memories=self._cfg.memories,
            extra_note=self._cfg.extra_persona_note,
            desktop_context=self._desktop_context if self._cfg.share_app_context_with_ai else "",
            affection_label=f"Lv.{lv} {title}（亲密度 {self._cfg.affection_points}）",
        )
        max_msgs = max(2, self._cfg.max_history_turns * 2)
        trimmed_history = self._history[-max_msgs:]
        messages = [
            {"role": "system", "content": system_prompt},
            *trimmed_history,
            {"role": "user", "content": self._user_text},
        ]

        chunks: list[str] = []
        try:
            for token in stream_chat_completion(
                base_url=self._cfg.base_url,
                api_key=self._cfg.api_key,
                model=self._cfg.model,
                messages=messages,
                temperature=self._cfg.temperature,
            ):
                if self._cancelled:
                    return
                chunks.append(token)
                raw = "".join(chunks)
                self.partial_text.emit(strip_incomplete_mood_tag(raw))

            full_raw = "".join(chunks)
            clean_text, mood = parse_mood_from_reply(full_raw)
            if not clean_text:
                clean_text = "喵呜……刚刚走神了一下，主人再说一遍嘛~"
                mood = "shy_sad"
            self.finished_reply.emit(clean_text, mood)
        except Exception as exc:
            if not self._cancelled:
                self.failed.emit(str(exc))


class ConnectionTestWorker(QThread):
    """Non-blocking connection test worker for the Settings UI."""

    result_ready = Signal(bool, str)

    def __init__(self, base_url: str, api_key: str, model: str, provider: str, parent=None) -> None:
        super().__init__(parent)
        self._base_url = base_url
        self._api_key = api_key
        self._model = model
        self._provider = provider

    def run(self) -> None:
        ok, msg = test_connection(self._base_url, self._api_key, self._model, self._provider)
        self.result_ready.emit(ok, msg)
