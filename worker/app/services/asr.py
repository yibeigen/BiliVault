"""语音转写（ASR）服务：支持云端 OpenAI 兼容接口（Whisper / SenseVoice）与本地 faster-whisper。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import httpx

from ..adapters.media import extract_audio_mp3, resolve_ffmpeg, split_audio_chunks
from ..settings import Settings
from ..storage import Storage


class ASRError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class ASRService:
    def __init__(self, settings: Settings, storage: Storage) -> None:
        self.settings = settings
        self.storage = storage

    def engine(self) -> str:
        return (self.settings.raw("asr_engine") or "none").strip()

    def is_enabled(self) -> bool:
        return self.engine() in ("openai_compatible", "faster_whisper")

    def transcribe(
        self,
        media_path: Path,
        *,
        work_key: str,
        duration_ms: int | None = None,
    ) -> list[dict[str, Any]]:
        """把本地视频或音频文件转成带时间戳的 Segment 列表。"""
        eng = self.engine()
        if eng == "none":
            raise ASRError(
                "ASR_NOT_CONFIGURED",
                "未启用语音转写（ASR）：请在设置页选择「云端语音转写 API」或「本地 faster-whisper」，或手动导入字幕文件。",
            )

        ffmpeg_bin = self.settings.raw("ffmpeg_path") or "ffmpeg"
        cache_dir = self.storage.root / "cache" / "asr" / work_key
        cache_dir.mkdir(parents=True, exist_ok=True)

        # 如果是视频或非轻量化音频，优先提取 16kHz 单声道 MP3（大幅减小上传体积）
        ext = media_path.suffix.lower()
        audio_path = media_path
        if ext in (".mp4", ".mkv", ".mov", ".avi", ".flv", ".webm", ".m4v", ".ts", ".wmv", ".wav", ".flac"):
            ff = resolve_ffmpeg(ffmpeg_bin)
            if ff:
                audio_path = extract_audio_mp3(media_path, cache_dir / "audio.mp3", ffmpeg_bin)
            elif ext in (".mp4", ".mkv", ".mov", ".avi", ".flv", ".webm", ".m4v", ".ts", ".wmv"):
                raise ASRError("FFMPEG_UNAVAILABLE", "从视频提取音频需要 FFmpeg，当前未检测到可执行文件。")

        if eng == "openai_compatible":
            return self._transcribe_cloud(audio_path, cache_dir, ffmpeg_bin, duration_ms)
        if eng == "faster_whisper":
            return self._transcribe_local(audio_path)
        raise ASRError("ASR_UNSUPPORTED", f"不支持的 ASR 引擎：{eng}")

    def _transcribe_cloud(
        self,
        audio_path: Path,
        cache_dir: Path,
        ffmpeg_bin: str,
        duration_ms: int | None,
    ) -> list[dict[str, Any]]:
        api_base = (self.settings.raw("asr_api_base") or self.settings.raw("llm_api_base") or "").strip().rstrip("/")
        api_key = (self.settings.raw("asr_api_key") or self.settings.raw("llm_api_key") or "").strip()
        model = (self.settings.raw("asr_model") or "FunAudioLLM/SenseVoiceSmall").strip()
        lang = (self.settings.raw("asr_language") or "zh").strip()

        if not api_key:
            raise ASRError(
                "ASR_NO_API_KEY",
                "云端语音转写未配置 API Key：请在设置页填写语音转写 API Key（或配置上方大模型 API Key 并留空复用）。",
            )
        if not api_base:
            raise ASRError("ASR_NO_API_BASE", "请在设置页填写语音转写 API Base URL。")

        chunks = split_audio_chunks(audio_path, cache_dir / "chunks", ffmpeg_bin)
        segments: list[dict[str, Any]] = []
        seq = 0
        url = f"{api_base}/audio/transcriptions"
        headers = {"Authorization": f"Bearer {api_key}"}

        for chunk_path, offset_ms in chunks:
            raw = self._post_transcription(url, headers, chunk_path, model, lang)
            raw_segs = raw.get("segments")
            if isinstance(raw_segs, list) and raw_segs:
                for s in raw_segs:
                    txt = (s.get("text") or "").strip()
                    if not txt:
                        continue
                    seq += 1
                    start_ms = offset_ms + int(float(s.get("start") or 0) * 1000)
                    end_ms = offset_ms + int(float(s.get("end") or 0) * 1000)
                    segments.append({
                        "sequence": seq,
                        "start_ms": start_ms,
                        "end_ms": max(start_ms, end_ms),
                        "text": txt,
                        "source_locator": f"asr:{start_ms}",
                    })
            else:
                text = (raw.get("text") or "").strip()
                if text:
                    est_dur = max(1000, (duration_ms or 60000) // max(1, len(chunks)))
                    for piece in _split_sentences_with_ts(text, offset_ms, est_dur):
                        seq += 1
                        segments.append({"sequence": seq, **piece})

        if not segments:
            raise ASRError("ASR_EMPTY", "语音转写未识别到有效文字（可能是纯音乐或静音音频）")
        return segments

    @staticmethod
    def _post_transcription(
        url: str,
        headers: dict[str, str],
        audio_file: Path,
        model: str,
        lang: str,
    ) -> dict[str, Any]:
        mime = "audio/mpeg" if audio_file.suffix.lower() == ".mp3" else "application/octet-stream"
        for fmt in ("verbose_json", "json"):
            data_fields: dict[str, str] = {"model": model, "response_format": fmt}
            if lang and lang != "auto":
                data_fields["language"] = lang
            try:
                with open(audio_file, "rb") as f:
                    files = {"file": (audio_file.name, f, mime)}
                    with httpx.Client(timeout=180.0, trust_env=True) as client:
                        resp = client.post(url, headers=headers, data=data_fields, files=files)
            except httpx.HTTPError as e:
                raise ASRError("ASR_REQUEST_FAILED", f"云端语音转写请求失败：{e}") from e

            if resp.status_code == 401:
                raise ASRError("ASR_UNAUTHORIZED", "语音转写 API Key 无效或已过期")
            if resp.status_code == 429:
                raise ASRError("ASR_RATE_LIMITED", "语音转写接口限流，请稍后重试")
            if resp.status_code == 400 and fmt == "verbose_json":
                # 兼容部分只支持 response_format=json 的模型（如 SenseVoiceSmall）
                continue
            if resp.status_code >= 400:
                raise ASRError("ASR_HTTP_ERROR", f"语音转写接口错误 {resp.status_code}：{resp.text[:260]}")
            try:
                return resp.json()
            except ValueError:
                return {"text": resp.text}
        raise ASRError("ASR_FAILED", "云端语音转写未能解析返回结果")

    def _transcribe_local(self, audio_path: Path) -> list[dict[str, Any]]:
        import json
        import os
        import subprocess
        from ..config import PROJECT_ROOT

        model_size = (self.settings.raw("asr_model_size") or "base").strip()
        device = (self.settings.raw("asr_device") or "auto").strip()
        lang = (self.settings.raw("asr_language") or "zh").strip()
        compute = "int8" if device in ("auto", "cpu") else "float16"
        download_root = self.storage.root / "cache" / "whisper"
        download_root.mkdir(parents=True, exist_ok=True)

        # 国内网络默认兼容 hf-mirror（若用户未显式设置 HF_ENDPOINT）
        if not os.environ.get("HF_ENDPOINT"):
            os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

        try:
            from faster_whisper import WhisperModel  # type: ignore
        except ImportError:
            # 若当前以 32 位系统 Python 启动，自动委派给 64 位 worker/.venv 执行
            venv_py = PROJECT_ROOT / "worker" / ".venv" / "Scripts" / "python.exe"
            if venv_py.is_file():
                ff = resolve_ffmpeg(self.settings.raw("ffmpeg_path") or "ffmpeg") or ""
                script = (
                    "import json, subprocess, sys; import numpy as np; from faster_whisper import WhisperModel; "
                    "ff, ap = sys.argv[7], sys.argv[5]; "
                    "audio = ap; "
                    "if ff:\n"
                    "  p = subprocess.run([ff, '-nostdin', '-threads', '0', '-i', ap, '-f', 's16le', '-ac', '1', '-acodec', 'pcm_s16le', '-ar', '16000', '-'], capture_output=True, check=True); "
                    "  audio = np.frombuffer(p.stdout, dtype=np.int16).flatten().astype(np.float32) / 32768.0\n"
                    "m = WhisperModel(sys.argv[1], device=sys.argv[2], compute_type=sys.argv[3], download_root=sys.argv[4]); "
                    "segs, _ = m.transcribe(audio, language=None if sys.argv[6]=='auto' else sys.argv[6], vad_filter=True); "
                    "print(json.dumps([{'start': s.start, 'end': s.end, 'text': s.text} for s in segs], ensure_ascii=False))"
                )
                try:
                    proc = subprocess.run(
                        [str(venv_py), "-c", script, model_size, device, compute, str(download_root), str(audio_path), lang, ff],
                        capture_output=True, text=True, check=True, timeout=900,
                    )
                    raw_list = json.loads(proc.stdout.strip().splitlines()[-1])
                    segments = []
                    for idx, s in enumerate(raw_list, 1):
                        txt = (s.get("text") or "").strip()
                        if not txt:
                            continue
                        start_ms = int(float(s["start"]) * 1000)
                        end_ms = int(float(s["end"]) * 1000)
                        segments.append({
                            "sequence": idx,
                            "start_ms": start_ms,
                            "end_ms": max(start_ms, end_ms),
                            "text": txt,
                            "source_locator": f"asr:{start_ms}",
                        })
                    if not segments:
                        raise ASRError("ASR_EMPTY", "本地语音转写未识别到有效文字")
                    return segments
                except ASRError:
                    raise
                except Exception as sub_err:
                    raise ASRError("LOCAL_ASR_FAILED", f"本地 Whisper 转写失败：{sub_err}") from sub_err
            raise ASRError(
                "FASTER_WHISPER_MISSING",
                "当前 Python 环境未安装 faster-whisper，请使用 64 位 Python 或 worker/.venv 运行。",
            )

        try:
            audio_input: Any = _decode_audio_16k_float32(
                audio_path,
                ffmpeg_bin=self.settings.raw("ffmpeg_path") or "ffmpeg",
            )
            model = WhisperModel(
                model_size,
                device=device,
                compute_type=compute,
                download_root=str(download_root),
            )
            segs_iter, _info = model.transcribe(
                audio_input,
                language=None if lang == "auto" else lang,
                vad_filter=True,
            )
            segments: list[dict[str, Any]] = []
            for idx, s in enumerate(segs_iter, 1):
                txt = (s.text or "").strip()
                if not txt:
                    continue
                start_ms = int(s.start * 1000)
                end_ms = int(s.end * 1000)
                segments.append({
                    "sequence": idx,
                    "start_ms": start_ms,
                    "end_ms": max(start_ms, end_ms),
                    "text": txt,
                    "source_locator": f"asr:{start_ms}",
                })
        except Exception as e:
            raise ASRError("LOCAL_ASR_FAILED", f"本地 Whisper 转写失败：{e}") from e
        if not segments:
            raise ASRError("ASR_EMPTY", "本地语音转写未识别到有效文字")
        return segments


def _decode_audio_16k_float32(audio_path: Path, ffmpeg_bin: str = "ffmpeg") -> Any:
    """用 FFmpeg 解码为 16kHz 单声道 float32 PCM，绕过 faster-whisper 对 PyAV metadata_errors 的版本兼容问题。"""
    import subprocess

    ff = resolve_ffmpeg(ffmpeg_bin)
    if not ff:
        return str(audio_path)
    try:
        import numpy as np  # type: ignore

        proc = subprocess.run(
            [
                ff,
                "-nostdin",
                "-threads",
                "0",
                "-i",
                str(audio_path),
                "-f",
                "s16le",
                "-ac",
                "1",
                "-acodec",
                "pcm_s16le",
                "-ar",
                "16000",
                "-",
            ],
            capture_output=True,
            timeout=600,
        )
        if proc.returncode == 0 and proc.stdout:
            return np.frombuffer(proc.stdout, dtype=np.int16).flatten().astype(np.float32) / 32768.0
    except Exception:
        pass
    return str(audio_path)


def _split_sentences_with_ts(text: str, offset_ms: int, total_ms: int) -> list[dict[str, Any]]:
    raw_parts = [p.strip() for p in re.split(r"(?<=[。！？!?；;\n])", text) if p.strip()]
    if not raw_parts:
        raw_parts = [text]
    total_chars = max(1, sum(len(p) for p in raw_parts))
    cur_ms = offset_ms
    out: list[dict[str, Any]] = []
    for p in raw_parts:
        span = max(500, int(total_ms * len(p) / total_chars))
        out.append({
            "start_ms": cur_ms,
            "end_ms": cur_ms + span,
            "text": p,
            "source_locator": f"asr:{cur_ms}",
        })
        cur_ms += span
    return out
