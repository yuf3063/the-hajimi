"""Local configuration, provider presets, memory book, and Windows DPAPI key encryption."""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
CONFIG_PATH = DATA_DIR / "config.json"
HISTORY_PATH = DATA_DIR / "chat_history.json"


@dataclass(frozen=True)
class ProviderPreset:
    id: str
    label: str
    base_url: str
    default_model: str
    models: tuple[str, ...]
    needs_key: bool = True
    key_hint: str = "sk-..."
    help_url: str = ""


PROVIDER_PRESETS: tuple[ProviderPreset, ...] = (
    ProviderPreset(
        id="deepseek",
        label="DeepSeek（推荐·性价比高）",
        base_url="https://api.deepseek.com/v1",
        default_model="deepseek-chat",
        models=("deepseek-chat", "deepseek-reasoner"),
        key_hint="sk-...",
        help_url="https://platform.deepseek.com/api_keys",
    ),
    ProviderPreset(
        id="openai",
        label="OpenAI (ChatGPT)",
        base_url="https://api.openai.com/v1",
        default_model="gpt-4o-mini",
        models=("gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1"),
        key_hint="sk-proj-...",
        help_url="https://platform.openai.com/api-keys",
    ),
    ProviderPreset(
        id="gemini",
        label="Google Gemini（OpenAI 兼容接口）",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        default_model="gemini-2.5-flash",
        models=("gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"),
        key_hint="AIza...",
        help_url="https://aistudio.google.com/apikey",
    ),
    ProviderPreset(
        id="kimi",
        label="Kimi / 月之暗面",
        base_url="https://api.moonshot.cn/v1",
        default_model="moonshot-v1-8k",
        models=("moonshot-v1-8k", "moonshot-v1-32k", "kimi-k2-0711-preview"),
        key_hint="sk-...",
        help_url="https://platform.moonshot.cn/console/api-keys",
    ),
    ProviderPreset(
        id="qwen",
        label="通义千问 (阿里云百炼)",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        default_model="qwen-plus",
        models=("qwen-plus", "qwen-turbo", "qwen-max"),
        key_hint="sk-...",
        help_url="https://bailian.console.aliyun.com/",
    ),
    ProviderPreset(
        id="zhipu",
        label="智谱 GLM",
        base_url="https://open.bigmodel.cn/api/paas/v4",
        default_model="glm-4-flash",
        models=("glm-4-flash", "glm-4-plus", "glm-4-air"),
        key_hint="填智谱 API Key",
        help_url="https://open.bigmodel.cn/usercenter/apikeys",
    ),
    ProviderPreset(
        id="siliconflow",
        label="硅基流动 (SiliconFlow)",
        base_url="https://api.siliconflow.cn/v1",
        default_model="deepseek-ai/DeepSeek-V3",
        models=(
            "deepseek-ai/DeepSeek-V3",
            "Qwen/Qwen2.5-72B-Instruct",
            "THUDM/glm-4-9b-chat",
        ),
        key_hint="sk-...",
        help_url="https://cloud.siliconflow.cn/account/ak",
    ),
    ProviderPreset(
        id="openrouter",
        label="OpenRouter（聚合多模型）",
        base_url="https://openrouter.ai/api/v1",
        default_model="google/gemini-2.5-flash",
        models=(
            "google/gemini-2.5-flash",
            "deepseek/deepseek-chat",
            "openai/gpt-4o-mini",
            "anthropic/claude-3.5-sonnet",
        ),
        key_hint="sk-or-v1-...",
        help_url="https://openrouter.ai/keys",
    ),
    ProviderPreset(
        id="ollama",
        label="本地 Ollama（免费·无需 Key）",
        base_url="http://127.0.0.1:11434/v1",
        default_model="qwen2.5:7b",
        models=("qwen2.5:7b", "deepseek-r1:8b", "llama3.1:8b"),
        needs_key=False,
        key_hint="本地运行可留空",
        help_url="https://ollama.com/",
    ),
    ProviderPreset(
        id="custom",
        label="自定义 OpenAI 兼容接口",
        base_url="https://api.openai.com/v1",
        default_model="gpt-4o-mini",
        models=(),
        key_hint="sk-...",
    ),
)


def get_preset(provider_id: str) -> ProviderPreset:
    for preset in PROVIDER_PRESETS:
        if preset.id == provider_id:
            return preset
    return PROVIDER_PRESETS[0]


# --- Windows DPAPI local encryption (bound to current Windows user) ---

class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_protect(plaintext: str) -> str:
    if not plaintext:
        return ""
    raw = plaintext.encode("utf-8")
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(_DATA_BLOB),
            wintypes.LPCWSTR,
            ctypes.POINTER(_DATA_BLOB),
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_DATA_BLOB),
        ]
        crypt32.CryptProtectData.restype = wintypes.BOOL
        buf = ctypes.create_string_buffer(raw, len(raw))
        blob_in = _DATA_BLOB(len(raw), buf)
        blob_out = _DATA_BLOB()
        if crypt32.CryptProtectData(
            ctypes.byref(blob_in),
            "HakimiPetApiKey",
            None,
            None,
            None,
            0x01,  # CRYPTPROTECT_UI_FORBIDDEN
            ctypes.byref(blob_out),
        ):
            try:
                encrypted = ctypes.string_at(blob_out.pbData, blob_out.cbData)
                return "dpapi:" + base64.b64encode(encrypted).decode("ascii")
            finally:
                kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))
    except Exception:
        pass
    # Fallback obfuscation only if DPAPI unavailable
    return "b64:" + base64.b64encode(raw).decode("ascii")


def _dpapi_unprotect(stored: str) -> str:
    if not stored:
        return ""
    if stored.startswith("dpapi:"):
        try:
            encrypted = base64.b64decode(stored[6:])
            crypt32 = ctypes.windll.crypt32
            kernel32 = ctypes.windll.kernel32
            kernel32.LocalFree.argtypes = [ctypes.c_void_p]
            kernel32.LocalFree.restype = ctypes.c_void_p
            crypt32.CryptUnprotectData.argtypes = [
                ctypes.POINTER(_DATA_BLOB),
                ctypes.POINTER(wintypes.LPWSTR),
                ctypes.POINTER(_DATA_BLOB),
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(_DATA_BLOB),
            ]
            crypt32.CryptUnprotectData.restype = wintypes.BOOL
            buf = ctypes.create_string_buffer(encrypted, len(encrypted))
            blob_in = _DATA_BLOB(len(encrypted), buf)
            blob_out = _DATA_BLOB()
            if crypt32.CryptUnprotectData(
                ctypes.byref(blob_in),
                None,
                None,
                None,
                None,
                0x01,
                ctypes.byref(blob_out),
            ):
                try:
                    raw = ctypes.string_at(blob_out.pbData, blob_out.cbData)
                    return raw.decode("utf-8")
                finally:
                    kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))
        except Exception:
            return ""
    if stored.startswith("b64:"):
        try:
            return base64.b64decode(stored[4:]).decode("utf-8")
        except Exception:
            return ""
    return stored


@dataclass
class AppConfig:
    # LLM settings
    provider: str = "deepseek"
    base_url: str = "https://api.deepseek.com/v1"
    model: str = "deepseek-chat"
    api_key_enc: str = ""
    temperature: float = 0.85
    max_history_turns: int = 12

    # Pet display & behavior
    pet_height: int = 330  # logical pixels (graceful anime girl height)
    always_on_top: bool = True
    lock_position: bool = False
    click_through: bool = False
    quiet_mode: bool = False
    auto_hide_fullscreen: bool = True
    enable_window_perch: bool = True
    enable_app_awareness: bool = True
    share_app_context_with_ai: bool = True
    enable_free_roam: bool = True
    enable_live_motion: bool = True
    enable_hover_dock: bool = True
    proactive_cooldown_min: int = 18

    # Lightweight affection & playful stats
    affection_points: int = 12
    fish_fed_count: int = 0

    # Global summon hotkey
    hotkey_mod: str = "Alt"  # Alt / Ctrl+Alt / Ctrl+Shift
    hotkey_key: str = "Space"

    # Persona customization & lightweight memory book
    master_title: str = "主人"
    extra_persona_note: str = ""
    memories: list[str] = field(default_factory=list)

    # Last saved window position
    last_x: int | None = None
    last_y: int | None = None

    @property
    def api_key(self) -> str:
        return _dpapi_unprotect(self.api_key_enc)

    @api_key.setter
    def api_key(self, value: str) -> None:
        self.api_key_enc = _dpapi_protect(value.strip())

    def has_valid_llm_setup(self) -> bool:
        preset = get_preset(self.provider)
        if not self.base_url.strip() or not self.model.strip():
            return False
        if preset.needs_key and not self.api_key.strip():
            return False
        return True


def get_affection_info(points: int) -> tuple[int, str, int]:
    """Return (level, title, next_threshold) for Hakimi's affection bond."""
    if points < 30:
        return 1, "初遇小贵族", 30
    if points < 90:
        return 2, "傲娇小搭子", 90
    if points < 200:
        return 3, "粘人星海猫娘", 200
    return 4, "专属本命猫娘 ✦", 999


def load_config() -> AppConfig:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_PATH.exists():
        cfg = AppConfig()
        save_config(cfg)
        return cfg
    try:
        raw: dict[str, Any] = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        valid_fields = {f.name for f in AppConfig.__dataclass_fields__.values()}
        filtered = {k: v for k, v in raw.items() if k in valid_fields}
        return AppConfig(**filtered)
    except Exception:
        return AppConfig()


def save_config(cfg: AppConfig) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(
        json.dumps(asdict(cfg), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_chat_history(max_messages: int = 40) -> list[dict[str, str]]:
    if not HISTORY_PATH.exists():
        return []
    try:
        data = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        if isinstance(data, list):
            clean = [
                {"role": str(m["role"]), "content": str(m["content"])}
                for m in data
                if isinstance(m, dict) and m.get("role") in ("user", "assistant") and m.get("content")
            ]
            return clean[-max_messages:]
    except Exception:
        pass
    return []


def save_chat_history(messages: list[dict[str, str]], max_messages: int = 40) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.write_text(
        json.dumps(messages[-max_messages:], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
