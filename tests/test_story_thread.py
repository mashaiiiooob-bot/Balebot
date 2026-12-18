"""تست‌های زنجیره‌ی ماجرا (STORY_REPLY): ریپلای ادامه‌ی خبر به پستِ قبلیِ همان ماجرا، در بله و تلگرام."""
import asyncio
import os
import sys
import time
from datetime import datetime, timezone
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import poll                                       # noqa: E402
import render                                     # noqa: E402
import telegram_out as tg                         # noqa: E402
from bale_client import BaleClient, BaleError     # noqa: E402

S = poll.settings


class Flags:
    """تنظیمات را موقتاً عوض می‌کند و برمی‌گرداند."""
    def __init__(self, **kw): self.kw, self.old = kw, {}
    def __enter__(self):
        for k, v in self.kw.items():
            self.old[k] = getattr(S, k, None); setattr(S, k, v)
        poll.PUBLISHED.clear()
    def __exit__(self, *a):
        for k, v in self.old.items():
            setattr(S, k, v)
        poll.PUBLISHED.clear()


# ------------------------------------------------------------------ کلید و والد
def test_keys_and_parent():
    assert poll._story_key("  الف\n ب   ج  ") == "الف ب ج"
    assert len(poll._story_key("x" * 500)) == 200
    olds = ["اولی", "دومی  با   فاصله"]
    assert poll._parent_key({"story_of": 2}, olds) == "دومی با فاصله"
    assert poll._parent_key({"story_of": 0}, olds) == ""
    assert poll._parent_key({"story_of": 3}, olds) == ""            # خارج از فهرست
    assert poll._parent_key({"story_of": True}, olds) == ""         # bool عدد نیست
    assert poll._parent_key({}, olds) == ""


def test_plan_off_and_on():
    with Flags(STORY_REPLY=False, STORY_REPLY_MAX_H=12):
        assert poll._story_plan({"parent": "k"}, "متن") is None
    with Flags(STORY_REPLY=True, STORY_REPLY_MAX_H=12):
        assert poll._story_plan(None, "متن") is None
        p = poll._story_plan({"parent": ""}, "متن")                  # ماجرای تازه: فقط شناسه‌ی خودش (تا بعداً والد شود)
        assert p["send"] == {"ref": p["ref"]} and p["note"] == ""
        t = datetime(2026, 12, 18, 11, 0, tzinfo=timezone.utc).timestamp()    # ۱۴:۳۰ تهران
        poll.PUBLISHED["k"] = {"bale": 55, "ref": "r1", "t": time.time()}
        p = poll._story_plan({"parent": "k"}, "ادامه")
        assert p["send"]["bale"] == 55 and p["send"]["tg_ref"] == "r1" and p["note"].startswith("↩️ ادامه‌ی خبر ساعت ")
        poll.PUBLISHED["k"]["t"] = t
        S.STORY_REPLY_MAX_H = 1e9
        assert poll._story_plan({"parent": "k"}, "ادامه")["note"] == "↩️ ادامه‌ی خبر ساعت ۱۴:۳۰"
        S.STORY_REPLY_MAX_H = 12
        poll.PUBLISHED["k"]["t"] = time.time() - 13 * 3600
        assert poll._story_plan({"parent": "k"}, "ادامه")["send"].get("bale") is None      # والدِ کهنه = بدون ریپلای


def test_record():
    with Flags(STORY_REPLY=True, STORY_REPLY_MAX_H=12):
        plan = poll._story_plan({"imp": 3}, "متن اول")
        poll._story_record("متن اول", {"message_id": 7}, plan)
        assert poll.PUBLISHED[poll._story_key("متن اول")]["bale"] == 7
        poll._story_record("بدون نتیجه", None, poll._story_plan({"imp": 3}, "بدون نتیجه"))
        assert poll.PUBLISHED[poll._story_key("بدون نتیجه")]["bale"] is None
        poll._story_record("x", {"message_id": 1}, None)             # خاموش: چیزی ثبت نمی‌شود
        assert poll._story_key("x") not in poll.PUBLISHED


# ------------------------------------------------------------------ forward سرتاسری
class Bale:
    def __init__(self): self.calls, self.n = [], 100
    def send_text(self, chat, text, **kw):
        self.n += 1; self.calls.append((text, kw)); return {"message_id": self.n}
    def send_media(self, chat, path, cap, kind, **kw):
        self.n += 1; self.calls.append((cap, kw)); return {"message_id": self.n}


class Msg:
    media = None
    file = None


def _fwd(bale, text, deco):
    import tempfile
    asyncio.run(poll.forward(bale, Msg(), text, tempfile.mkdtemp(), deco=deco))


def test_forward_threads_followup():
    with Flags(STORY_REPLY=True, STORY_REPLY_MAX_H=12, RICH_MODE=True, BADGE=False, STORY_LABEL=False, TOPIC_TAGS=False, TLDR_MIN_CHARS=0,
               RICH_TITLE="off", RICH_TG="plain", RICH_BALE="fancy", RICH_STAMP=False, RICH_CARD=False, RICH_BALE_BTN=False):
        b = Bale()
        first = "زلزله‌ی ۵ ریشتری در شهر رخ داد"
        _fwd(b, first, {"imp": 4, "parent": ""})
        assert "story" in b.calls[0][1] and "bale" not in b.calls[0][1]["story"]          # پست اول والد ندارد
        _fwd(b, "تلفات زلزله به ۱۲ نفر رسید", {"imp": 4, "parent": poll._story_key(first)})
        text2, kw2 = b.calls[1]
        assert kw2["story"]["bale"] == 101 and text2.startswith("↩️ ادامه‌ی خبر ساعت ")      # ریپلای به پیام ۱۰۱ بله + برچسب
        _fwd(b, "سومی", {"imp": 4, "parent": poll._story_key("تلفات زلزله به ۱۲ نفر رسید")})
        assert b.calls[2][1]["story"]["bale"] == 102                                           # زنجیره: ادامه‌ی ادامه


def test_forward_off_is_unchanged():
    with Flags(STORY_REPLY=False, RICH_MODE=False):
        b = Bale()
        _fwd(b, "متن", {"imp": 4, "parent": "k"})
        assert b.calls[0][1] == {} and not poll.PUBLISHED


# ------------------------------------------------------------------ render: برچسب
def test_render_note():
    c = NS(RICH_MODE=True, BADGE=True, STORY_LABEL=False, TOPIC_TAGS=False, TLDR_MIN_CHARS=0, RICH_TITLE="off", RICH_TG="html", RICH_BALE="md",
           RICH_QUOTE_MIN=0, RICH_STAMP=False, SIGNATURE="SIG")
    r = render.for_poll("متن ادامه", {"imp": 5, "reply_note": "↩️ ادامه‌ی خبر ساعت ۱۴:۱۰"}, c)
    assert r["plain"].index("🔴 فوری") < r["plain"].index("↩️ ادامه") < r["plain"].index("متن ادامه")
    assert "<i>↩️ ادامه‌ی خبر ساعت ۱۴:۱۰</i>" in r["extra"]["tg_html"] and "↩️" in r["extra"]["bale_md"]
    assert "↩️" not in render.for_poll("متن", {"imp": 5}, c)["plain"]


# ------------------------------------------------------------------ BaleClient
class Resp:
    def __init__(self, st=200): self.status_code, self._p = st, {"ok": True, "result": {"message_id": 9}}
    def raise_for_status(self):
        import requests
        if self.status_code >= 400:
            e = requests.HTTPError("x"); e.response = self; raise e
    def json(self): return self._p


class Sess:
    def __init__(self, *st): self.calls, self.st = [], list(st)
    def post(self, url, data=None, files=None, timeout=None):
        self.calls.append(dict(data or {})); return Resp(self.st.pop(0) if self.st else 200)


def _bale(*st):
    c = BaleClient("T"); c.session = Sess(*st); return c


def test_bale_reply_and_fallback():
    c = _bale()
    c.send_text("@c", "t", story={"bale": 5, "ref": "r"})
    assert c.session.calls[0] == {"chat_id": "@c", "text": "t", "reply_to_message_id": 5}
    c = _bale()
    c.send_text("@c", "t", story={"ref": "r"})                         # بدون شناسه‌ی والد: پیام عادی
    assert c.session.calls[0] == {"chat_id": "@c", "text": "t"}
    c = _bale(400)                                                      # والد پاک شده/نامعتبر: همان پیام بدون ریپلای
    c.send_text("@c", "t", story={"bale": 5})
    assert c.session.calls == [{"chat_id": "@c", "text": "t", "reply_to_message_id": 5}, {"chat_id": "@c", "text": "t"}]
    assert c._rich_bad == 0 and c._rich_ok                              # شکستِ ریپلای، رندر غنی را خاموش نمی‌کند
    c = _bale(504)                                                      # تحویل نامشخص: هرگز دوباره فرستاده نمی‌شود
    try:
        c.send_text("@c", "t", story={"bale": 5}); assert False
    except BaleError as exc:
        assert exc.delivered is None and len(c.session.calls) == 1


def test_bale_reply_with_rich_and_long_text():
    c = _bale()
    c.send_text("@c", "plain", rich={"bale_md": "*md*"}, story={"bale": 5})
    d = c.session.calls[0]
    assert d["text"] == "*md*" and d["reply_to_message_id"] == 5 and d["parse_mode"] == "Markdown"
    c = _bale()
    c.send_text("@c", "x" * 5000, story={"bale": 5})                    # متن بلند: ریپلای فقط روی تکه‌ی اول
    assert "reply_to_message_id" in c.session.calls[0] and "reply_to_message_id" not in c.session.calls[1]


# ------------------------------------------------------------------ تلگرام
def test_telegrambot_reply_payload():
    class S:
        def __init__(self): self.calls = []
        def post(self, url, data=None, files=None, timeout=None): self.calls.append(dict(data)); return Resp()
    s = S(); bot = tg.TelegramBot("T", session=s)
    bot.send_text("@c", "x")
    bot.send_text("@c", "y", reply_to=44)
    assert "reply_to_message_id" not in s.calls[0]
    assert s.calls[1]["reply_to_message_id"] == 44 and s.calls[1]["allow_sending_without_reply"] == "true"


class St:
    def __init__(self): self.data, self.dirty = {}, False


class Bot:
    def __init__(self): self.calls, self.n = [], 500
    def send_text(self, chat, text, markup=None, parse_mode=None, reply_to=None):
        self.n += 1; self.calls.append((text, reply_to)); return {"message_id": self.n}


class OldBot:
    def __init__(self): self.calls = []
    def send_text(self, chat, text, markup=None):
        self.calls.append(text); return {"message_id": 1}


def test_lane_threads_by_ref():
    b = Bot(); l = tg.TelegramLane(b, "@c", St())
    l.submit_text("اول", ref="A")
    l.submit_text("ادامه", ref="B", reply_ref="A")
    l.submit_text("بی‌والد", ref="C", reply_ref="ZZZ")                  # والد ناشناخته (مثلاً قبل از ریستارت): پیام عادی
    for _ in range(3):
        item = l._head(); assert l._send(item) is None; l._note_ref(item); l._finish(item)
    assert b.calls == [("اول", None), ("ادامه", 501), ("بی‌والد", None)]


def test_lane_old_bot_unaffected_without_reply():
    b = OldBot(); l = tg.TelegramLane(b, "@c", St())
    l.submit_text("متن", ref="A")                                       # ref هست ولی reply_ref نه: امضای قدیمی کافی است
    assert l._send(l._head()) is None and b.calls == ["متن"]


class RealBale:
    def __init__(self): self.calls = []
    def send_text(self, chat, text, **kw): self.calls.append(kw); return {"message_id": 1}
    def send_media(self, chat, path, cap, kind, **kw): self.calls.append(kw); return {"message_id": 1}


class Lane:
    def __init__(self): self.calls, self.counters = [], __import__("collections").Counter()
    def submit_text(self, *a, **kw): self.calls.append((a, kw))
    def submit_media(self, *a, **kw): self.calls.append((a, kw))


def test_fanout_splits_story():
    real, ln = RealBale(), Lane()
    fb = tg.FanoutBale(real, ln, "@main")
    fb.send_text("@main", "t", story={"ref": "B", "bale": 9, "tg_ref": "A"})
    assert ln.calls[0][1] == {"ref": "B", "reply_ref": "A"} and real.calls[0] == {"story": {"bale": 9}}
    fb.send_text("@main", "t", story={"ref": "C"})                      # والد ندارد: به بله story نمی‌رسد
    assert ln.calls[1][1] == {"ref": "C"} and real.calls[1] == {}
    fb.send_text("@main", "t")                                          # بدون story: دقیقاً مثل قبل
    assert ln.calls[2] == (("t",), {}) and real.calls[2] == {}
    fb.send_media("@main", "/p", "cap", "photo", story={"ref": "D", "bale": 3}, tg_topic="world")
    assert ln.calls[3][1] == {"topic": "world", "ref": "D"} and real.calls[3] == {"story": {"bale": 3}}


if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn(); n += 1
    print(f"{n} tests passed")
