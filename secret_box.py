"""رمزنگاری کوچک برای کلیدهای API که ادمین از ربات اضافه می‌کند (فقط کتابخانه‌ی استاندارد).

چرا لازم است: state در شاخه‌ی `state` مخزن push می‌شود و مخزن عمومی است؛ کلید خام آنجا نباید برود.
ساخت: برای هر رکورد یک nonce تصادفی ۱۶ بایتی؛ از رازِ اصلی و nonce دو زیرکلید جدا (رمز و MAC) ساخته می‌شود؛
جریان کلید = HMAC-SHA256(زیرکلید رمز, شمارنده) (حالت CTR با PRF) و برچسب = HMAC-SHA256(زیرکلید MAC, نام‌اسلات|nonce|متن رمز)
(اول رمز، بعد MAC). نام اسلات (aad) به رکورد بسته می‌شود تا کلید یک سرویس در اسلات سرویس دیگر قابل جابه‌جایی نباشد.

راز اصلی: `API_KEYS_SECRET` (اختیاری) وگرنه `TG_API_HASH`. اگر راز عوض شود، کلیدهای ذخیره‌شده خوانده نمی‌شوند
(نادیده گرفته می‌شوند و ادمین باید دوباره اضافه کند) و هرگز خام جایی نوشته نمی‌شوند.
"""
import hashlib
import hmac
import os
import secrets

VERSION = 1


class SecretError(Exception):
    pass


def _master():
    s = (os.environ.get("API_KEYS_SECRET", "") or os.environ.get("TG_API_HASH", "")).strip()
    if len(s) < 16:
        raise SecretError("no_secret")
    return s.encode()


def available():
    try:
        _master()
        return True
    except SecretError:
        return False


def _h(key, data):
    return hmac.new(key, data, hashlib.sha256).digest()


def _stream(ek, n):
    out, i = b"", 0
    while len(out) < n:
        out += _h(ek, i.to_bytes(8, "big"))
        i += 1
    return out[:n]


def _subkeys(nonce):
    m = _master()
    return _h(m, b"enc|" + nonce), _h(m, b"mac|" + nonce)


def seal(plain, aad):
    """متن ← {"v","n","c","t"} (همه hex)."""
    data = str(plain).encode("utf-8")
    nonce = secrets.token_bytes(16)
    ek, mk = _subkeys(nonce)
    ct = bytes(a ^ b for a, b in zip(data, _stream(ek, len(data))))
    tag = _h(mk, aad.encode() + b"|" + nonce + ct)
    return {"v": VERSION, "n": nonce.hex(), "c": ct.hex(), "t": tag.hex()}


def open_(box, aad):
    """رکورد ← متن اصلی؛ هر خرابی/دستکاری/راز اشتباه = SecretError."""
    try:
        if not isinstance(box, dict) or box.get("v") != VERSION:
            raise SecretError("bad_box")
        nonce, ct, tag = bytes.fromhex(box["n"]), bytes.fromhex(box["c"]), bytes.fromhex(box["t"])
        ek, mk = _subkeys(nonce)
    except (KeyError, ValueError, TypeError):
        raise SecretError("bad_box") from None
    if not hmac.compare_digest(_h(mk, aad.encode() + b"|" + nonce + ct), tag):
        raise SecretError("bad_mac")
    try:
        return bytes(a ^ b for a, b in zip(ct, _stream(ek, len(ct)))).decode("utf-8")
    except UnicodeDecodeError:
        raise SecretError("bad_box") from None
