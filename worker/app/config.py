"""Knowledge Distiller Worker - 配置与默认设置。

数据目录解析优先级：
1. 命令行参数 --data-dir
2. 环境变量 KD_DATA_DIR
3. 项目根目录下的 KnowledgeDistillerData/
"""
from __future__ import annotations

import os
from pathlib import Path

# 项目根目录 = worker/ 的上一级
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

DEFAULT_PORT = 8765
DEFAULT_HOST = "127.0.0.1"

SCHEMA_VERSION = 2

# Worker 版本号，写入解析结果便于追溯
WORKER_VERSION = "0.2.0"

# 凭据字段（接口返回时脱敏，更新时忽略脱敏占位符）
CREDENTIAL_KEYS = {"llm_api_key", "bilibili_cookie", "asr_api_key", "llm_profiles"}
CREDENTIAL_MASK_PREFIX = "configured:"

# 各类型默认并发数（方案 §12：保守配置）
DEFAULT_CONCURRENCY = {
    "download": 1,
    "media": 1,
    "llm": 1,
}

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


def resolve_data_dir(cli_value: str | None = None) -> Path:
    """解析数据根目录。"""
    candidate: str | None = cli_value or os.environ.get("KD_DATA_DIR")
    if candidate:
        return Path(candidate).expanduser().resolve()
    return (PROJECT_ROOT / "KnowledgeDistillerData").resolve()


# 默认设置项（写入 settings 表；用户可在设置页修改）
DEFAULT_SETTINGS: dict[str, str] = {
    # 外观
    "theme": "dark",                # dark | light
    "output_language": "zh",        # 蒸馏输出语言
    # LLM Provider（方案 §6.6：不写死模型；仅用于文本总结/蒸馏）
    "llm_provider": "deterministic",  # openai_compatible | deterministic
    "llm_api_format": "openai",       # openai | openai_responses | anthropic
    "llm_api_base": "https://api.openai.com/v1",
    "llm_full_url": "false",          # true = 完全按填写地址原样请求，不自动拼接路径
    "llm_api_key": "",
    "llm_model": "gpt-4o-mini",
    "llm_display_name": "",
    "llm_active_profile_id": "",
    "llm_profiles": "[]",             # JSON 数组（含密钥，永不通过 /api/settings 原样暴露）
    "llm_temperature": "0.3",
    "llm_max_tokens": "4096",
    # 媒体处理
    "ffmpeg_path": "ffmpeg",        # 可执行文件路径、PATH 名称或自动回退 imageio-ffmpeg
    "ffprobe_path": "ffprobe",
    "asr_engine": "faster_whisper",  # faster_whisper（默认本地离线）| openai_compatible | none
    "asr_api_base": "",             # 留空时复用 llm_api_base
    "asr_api_key": "",              # 留空时复用 llm_api_key
    "asr_model": "FunAudioLLM/SenseVoiceSmall",
    "asr_language": "zh",
    "asr_model_size": "base",       # tiny | base | small | medium | large-v3
    "asr_device": "auto",
    "ocr_enabled": "false",
    "keyframe_density": "standard",  # low | standard | high
    # 并发
    "concurrency_download": "1",
    "concurrency_media": "1",
    "concurrency_llm": "1",
    # 平台适配
    "bilibili_cookie": "",          # 可选；AI 字幕通常需要
    # 蒸馏默认产出
    "default_outputs": "summary,transcript,deep_dive",
}

# 值为布尔或整数的键，用于读取时归一化
BOOL_KEYS = {"ocr_enabled", "llm_full_url"}
INT_KEYS = {
    "llm_max_tokens",
    "concurrency_download",
    "concurrency_media",
    "concurrency_llm",
}
FLOAT_KEYS = {"llm_temperature"}


def normalize_setting(key: str, value: str) -> str:
    if key in BOOL_KEYS:
        return "true" if str(value).strip().lower() in ("1", "true", "yes", "on") else "false"
    if key in INT_KEYS:
        try:
            return str(max(1, int(float(value))))
        except (TypeError, ValueError):
            return DEFAULT_SETTINGS.get(key, "1")
    if key in FLOAT_KEYS:
        try:
            return str(min(1.5, max(0.0, float(value))))
        except (TypeError, ValueError):
            return DEFAULT_SETTINGS.get(key, "0.3")
    return value


def setting_int(settings: dict[str, str], key: str, default: int | None = None) -> int:
    raw = settings.get(key, "")
    try:
        return int(float(raw))
    except (TypeError, ValueError):
        return default if default is not None else 1
