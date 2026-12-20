import json
import os
import time
import hmac
import hashlib
import logging
from pathlib import Path
import dup_manager # [dup_manager]
import story_memory

STATE_VERSION = 3  # نسخه‌ی ۳: HMAC روی کل فایل state (نه فقط چک‌پوینت‌ها)
HMAC_KEY_VERSION = 1  # برای چرخش کلید در آینده


def _hmac_key():
    """کلید HMAC برای امضای کل state؛ از TG_API_HASH مشتق می‌شود."""
    secret = (os.environ.get("TG_API_HASH", "") + "|balebot-state").encode()
    return secret


def _compute_hmac(data_dict):
    """محاسبه HMAC-SHA256 روی داده‌ها (مرتب‌سازی شده برای قطعی بودن)."""
    key = _hmac_key()
    payload = json.dumps(data_dict, sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def _verify_hmac(data_dict, expected_hmac):
    """بررسی HMAC."""
    return hmac.compare_digest(_compute_hmac(data_dict), expected_hmac)


def _state_hmac_fields():
    """فیلدهای state که در HMAC کل فایل شامل می‌شوند (تمام فیلدهای حیاتی)."""
    return ("version", "hmac_key_version", "checkpoints", "fails", "alerts", "seen", "metrics",
            "reset_token", "tg_seen", "dm_log", "dm_restore", "paused", "tgstats", "panel_offset",
            "panel_last", "ai", "defer_q")


class State:
    """وضعیت کوچک JSON: فقط آخرین شناسه‌ی پردازش‌شده‌ی هر کانال (کلیدها HMAC با راز خصوصی هستند)."""

    def __init__(self, path):
        self.path = Path(path)
        self.data = {"version": STATE_VERSION, "hmac_key_version": HMAC_KEY_VERSION, "checkpoints": {}, "fails": {}, "alerts": {}, "seen": [], "metrics": {}, "reset_token": "", "tg_seen": {},
                     "dm_log": [], "dm_restore": [], # [dup_manager]
                     "paused": False, "tgstats": [], "panel_offset": 0, "panel_last": {}, "ai": {}, "defer_q": []}
        self.data["reactions"] = {}   # شمارنده‌ی واکنش‌های زیر پست (reactions.py): فقط عدد و HMAC کوتاه؛ عمداً بیرون HMAC کل state
        self.data["ledger"] = {}   # دفتر تحویل (outbox.py): فقط هش؛ عمداً در فهرست HMAC نیست تا بازگشت به نسخه‌ی قدیمی state را دور نیندازد
        self.dirty = False
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                loaded_version = loaded.get("version", 0)
                if loaded_version >= 2:
                    # Verify HMAC on entire state (v3) or at least checkpoints (v2)
                    if loaded_version >= 3:
                        state_hmac = loaded.pop("state_hmac", None)
                        if state_hmac is not None:
                            hmac_data = {k: loaded[k] for k in _state_hmac_fields() if k in loaded}
                            if not _verify_hmac(hmac_data, state_hmac):
                                logging.warning("State HMAC verification FAILED - possible tampering, discarding state")
                                loaded = {}  # Discard entire state on HMAC failure
                            else:
                                logging.debug("State HMAC verification OK")
                        else:
                            logging.warning("State file missing HMAC - treating as legacy")
                    else:
                        # v2: verify per-checkpoint HMAC
                        loaded_checkpoints = loaded.get("checkpoints", {})
                        verified_checkpoints = {}
                        for k, v in loaded_checkpoints.items():
                            if isinstance(v, dict) and "hmac" in v:
                                cp_data = {key: val for key, val in v.items() if key != "hmac"}
                                if _verify_hmac(cp_data, v["hmac"]):
                                    verified_checkpoints[k] = cp_data
                                else:
                                    logging.warning(f"Checkpoint HMAC verification FAILED for {k} - discarding")
                            elif isinstance(v, int):
                                verified_checkpoints[k] = {"last_id": v}
                        loaded["checkpoints"] = verified_checkpoints

                    if loaded:  # Only load if HMAC verified (or legacy)
                        # Load checkpoints (v3: already verified via state_hmac; v2: verified above)
                        self.data["checkpoints"] = dict(loaded.get("checkpoints", {}))
                        for name in ("fails", "alerts"):
                            self.data[name].update(loaded.get(name, {}))
                        self.data["seen"] = list(loaded.get("seen", []))
                        self.data["metrics"] = dict(loaded.get("metrics", {}))
                        self.data["reset_token"] = loaded.get("reset_token", "")
                        self.data["tg_seen"] = dict(loaded.get("tg_seen", {}))
                        self.data["paused"] = bool(loaded.get("paused", False))
                        self.data["tgstats"] = list(loaded.get("tgstats", []))
                        self.data["panel_offset"] = int(loaded.get("panel_offset", 0) or 0)
                        self.data["panel_last"] = dict(loaded.get("panel_last", {}))
                        self.data["hmac_key_version"] = loaded.get("hmac_key_version", HMAC_KEY_VERSION)
                        self.data["defer_q"] = loaded.get("defer_q", [])
                        dup_manager.load_into(self.data, loaded) # [dup_manager]
                        led = loaded.get("ledger")
                        if isinstance(led, dict):
                            self.data["ledger"] = {k: v for k, v in led.items() if isinstance(v, dict) and v.get("s") in ("sending", "sent")}
                        rx = loaded.get("reactions")
                        if isinstance(rx, dict):
                            self.data["reactions"] = {k: v for k, v in rx.items() if isinstance(v, dict) and isinstance(v.get("c", {}), dict) and isinstance(v.get("v", {}), dict) and isinstance(v.get("f", {}), dict)}
                        story_memory.load_into(self.data, loaded)                         # حافظه‌ی زنده‌ی اخبار؛ ساختار خراب = حافظه‌ی خالی (عمداً بیرون HMAC)
                        tl = loaded.get("tail_learn")                                    # امضاهای یادگرفته‌شده‌ی هر منبع (فقط هش)؛ ساختارِ خراب نادیده گرفته می‌شود
                        if isinstance(tl, dict):
                            self.data["tail_learn"] = {k: {h: r for h, r in v.items() if isinstance(r, dict) and isinstance(r.get("b", []), list)}
                                                       for k, v in tl.items() if isinstance(v, dict)}
                        if "ai" in loaded:
                            self.data["ai"] = loaded["ai"]
                        ak = loaded.get("api_keys")                                      # کلیدهای API رمزشده‌ی افزوده از پنل (/api)؛ بیرون از HMAC
                        if isinstance(ak, dict):
                            self.data["api_keys"] = {k: v for k, v in ak.items() if isinstance(k, str) and isinstance(v, dict)}
                        ku = loaded.get("ai_keys")                                       # مصرف/اتمام سهمیه‌ی هر کلید (فقط هش کلید)
                        if isinstance(ku, dict):
                            self.data["ai_keys"] = {k: {h: r for h, r in v.items() if isinstance(r, dict)} for k, v in ku.items() if isinstance(v, dict)}
                        gm = loaded.get("groups_model")                                  # انتخاب مدل چت گروه از پنل (/model)
                        if isinstance(gm, dict):
                            self.data["groups_model"] = gm
                else:
                    self.dirty = True
            except (ValueError, OSError):
                pass

    def last_id(self, key):
        cp = self.data["checkpoints"].get(key)
        if isinstance(cp, dict):
            return int(cp.get("last_id", 0))
        return int(cp or 0)

    def set_last_id(self, key, message_id):
        if int(message_id) > self.last_id(key):
            cp_data = {"last_id": int(message_id), "ts": int(time.time())}
            cp_data["hmac"] = _compute_hmac(cp_data)
            self.data["checkpoints"][key] = cp_data
            self.dirty = True

    def fail_count(self, key, message_id):
        return int(self.data["fails"].get(f"{key}:{message_id}", 0))

    def add_fail(self, key, message_id):
        k = f"{key}:{message_id}"
        self.data["fails"][k] = self.fail_count(key, message_id) + 1
        self.dirty = True

    def clear_fail(self, key, message_id):
        if self.data["fails"].pop(f"{key}:{message_id}", None) is not None:
            self.dirty = True

    def alert_due(self, code, now, every=86400):
        return now - float(self.data["alerts"].get(code, 0)) >= every

    def mark_alert(self, code, now):
        self.data["alerts"][code] = now
        self.dirty = True

    def recent_seen(self, now, window=43200):
        return [e for e in self.data["seen"] if now - e.get("t", 0) < window]

    def add_seen(self, sig, now, cap=600):
        self.data["seen"] = (self.recent_seen(now) + [{"t": int(now), "w": sig["w"], "n": sig["n"], "p": sig.get("p", [])}])[-cap:]
        self.dirty = True

    def save(self):
        if not self.dirty:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Compute HMAC for entire state (excluding the HMAC field itself)
        hmac_data = {k: self.data[k] for k in _state_hmac_fields() if k in self.data}
        state_hmac = _compute_hmac(hmac_data)
        save_data = dict(self.data)
        save_data["state_hmac"] = state_hmac
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(save_data, sort_keys=True, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)
        self.dirty = False
