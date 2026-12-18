"""设置读写：默认值 + SQLite settings 表合并。"""
from __future__ import annotations

from .config import (
    CREDENTIAL_KEYS,
    CREDENTIAL_MASK_PREFIX,
    DEFAULT_SETTINGS,
    normalize_setting,
)
from .db import Database


def _mask_secret(val: str) -> str:
    if not val:
        return ""
    tail = val[-4:] if len(val) >= 4 else "****"
    return f"{CREDENTIAL_MASK_PREFIX}…{tail}"


class Settings:
    def __init__(self, db: Database) -> None:
        self.db = db
        # 首次启动时补齐默认项
        current = db.get_settings()
        missing = {k: v for k, v in DEFAULT_SETTINGS.items() if k not in current}
        if missing:
            db.set_settings(missing)

    def all(self) -> dict[str, str]:
        merged = dict(DEFAULT_SETTINGS)
        merged.update(self.db.get_settings())
        return {k: normalize_setting(k, v) for k, v in merged.items()}

    def public(self) -> dict[str, str]:
        """返回给前端的设置（API Key / Cookie 只显示是否已配置 + 脱敏尾号）。"""
        s = self.all()
        for k in CREDENTIAL_KEYS:
            s[k] = _mask_secret(s.get(k, ""))
        return s

    def update(self, items: dict[str, str]) -> None:
        clean: dict[str, str] = {}
        for k, v in items.items():
            if k not in DEFAULT_SETTINGS:
                continue
            val = "" if v is None else str(v)
            # 防止前端提交脱敏占位串覆盖真实凭据；空字符串表示显式清空
            if k in CREDENTIAL_KEYS and val.startswith(CREDENTIAL_MASK_PREFIX):
                continue
            clean[k] = normalize_setting(k, val)
        if clean:
            self.db.set_settings(clean)

    def raw(self, key: str) -> str:
        return self.all().get(key, "")

    # ---------- 自定义 AI 总结模型配置列表（密钥严格隔离，不通过 public() 暴露） ----------
    def _load_profiles_raw(self) -> list[dict]:
        import json
        raw = self.db.get_settings().get("llm_profiles", "[]")
        try:
            items = json.loads(raw) if raw else []
        except ValueError:
            items = []
        return [x for x in items if isinstance(x, dict) and x.get("id")]

    def _save_profiles_raw(self, profiles: list[dict]) -> None:
        import json
        self.db.set_settings({"llm_profiles": json.dumps(profiles, ensure_ascii=False)})

    def list_llm_profiles(self) -> dict:
        s = self.all()
        profiles = self._load_profiles_raw()
        active_id = s.get("llm_active_profile_id") or ""
        provider = s.get("llm_provider", "deterministic")
        out = []
        for p in profiles:
            pid = str(p.get("id"))
            out.append({
                "id": pid,
                "display_name": str(p.get("display_name") or "").strip(),
                "api_format": str(p.get("api_format") or "openai"),
                "api_base": str(p.get("api_base") or ""),
                "full_url": bool(p.get("full_url")),
                "model": str(p.get("model") or ""),
                "api_key_masked": _mask_secret(str(p.get("api_key") or "")),
                "temperature": str(p.get("temperature") or "0.3"),
                "max_tokens": str(p.get("max_tokens") or "4096"),
                "active": provider == "openai_compatible" and active_id == pid,
            })
        return {
            "provider": provider,
            "active_id": active_id if provider == "openai_compatible" else "deterministic",
            "items": out,
        }

    def get_profile_secret_key(self, profile_id: str) -> str:
        for p in self._load_profiles_raw():
            if str(p.get("id")) == str(profile_id):
                return str(p.get("api_key") or "")
        return ""

    def save_llm_profile(self, data: dict, *, activate: bool = True) -> dict:
        import uuid
        profiles = self._load_profiles_raw()
        pid = str(data.get("id") or "").strip()
        existing = next((p for p in profiles if str(p.get("id")) == pid), None) if pid else None

        incoming_key = str(data.get("api_key") or "").strip()
        if existing:
            if not incoming_key or incoming_key.startswith(CREDENTIAL_MASK_PREFIX):
                final_key = str(existing.get("api_key") or "")
            else:
                final_key = incoming_key
        else:
            pid = f"mdl_{uuid.uuid4().hex[:8]}"
            final_key = "" if incoming_key.startswith(CREDENTIAL_MASK_PREFIX) else incoming_key

        full_url = bool(data.get("full_url")) if isinstance(data.get("full_url"), bool) else (
            str(data.get("full_url") or "").strip().lower() in ("1", "true", "yes", "on")
        )
        entry = {
            "id": pid,
            "display_name": str(data.get("display_name") or "").strip()[:64],
            "api_format": str(data.get("api_format") or "openai").strip().lower(),
            "api_base": str(data.get("api_base") or "").strip(),
            "full_url": full_url,
            "api_key": final_key,
            "model": str(data.get("model") or "").strip(),
            "temperature": normalize_setting("llm_temperature", str(data.get("temperature") or "0.3")),
            "max_tokens": normalize_setting("llm_max_tokens", str(data.get("max_tokens") or "4096")),
        }
        if existing:
            profiles = [entry if str(p.get("id")) == pid else p for p in profiles]
        else:
            profiles.append(entry)
        self._save_profiles_raw(profiles)

        if activate:
            self._apply_profile_to_flat(entry)
        return self.list_llm_profiles()

    def _apply_profile_to_flat(self, entry: dict) -> None:
        self.db.set_settings({
            "llm_provider": "openai_compatible",
            "llm_active_profile_id": entry["id"],
            "llm_api_format": entry["api_format"],
            "llm_api_base": entry["api_base"],
            "llm_full_url": "true" if entry.get("full_url") else "false",
            "llm_api_key": entry.get("api_key") or "",
            "llm_model": entry["model"],
            "llm_display_name": entry.get("display_name") or "",
            "llm_temperature": str(entry.get("temperature") or "0.3"),
            "llm_max_tokens": str(entry.get("max_tokens") or "4096"),
        })

    def activate_llm_profile(self, profile_id: str) -> dict:
        if profile_id == "deterministic":
            self.db.set_settings({"llm_provider": "deterministic", "llm_active_profile_id": ""})
            return self.list_llm_profiles()
        profiles = self._load_profiles_raw()
        target = next((p for p in profiles if str(p.get("id")) == profile_id), None)
        if not target:
            raise KeyError(profile_id)
        self._apply_profile_to_flat(target)
        return self.list_llm_profiles()

    def delete_llm_profile(self, profile_id: str) -> dict:
        profiles = self._load_profiles_raw()
        remaining = [p for p in profiles if str(p.get("id")) != profile_id]
        self._save_profiles_raw(remaining)
        if self.raw("llm_active_profile_id") == profile_id:
            if remaining:
                self._apply_profile_to_flat(remaining[0])
            else:
                self.db.set_settings({"llm_provider": "deterministic", "llm_active_profile_id": ""})
        return self.list_llm_profiles()
