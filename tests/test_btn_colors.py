"""تست‌های دکمه‌های رنگی تلگرام (TG_BTN_COLORS)."""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import reactions                                   # noqa: E402
import telegram_out as tg                          # noqa: E402

OK = {"success", "primary", "danger"}


class St:
    def __init__(self): self.data, self.dirty = {}, False


def btns(colors, **kw):
    kw = {"react": True, "stats": True, "save": True, "flag": True, "bale_url": "https://ble.ir/x", "share_url": "https://t.me/share/url?url=x", **kw}
    return reactions.Buttons(St(), colors=colors, **kw)


def flat(mk):
    return [b for row in mk["inline_keyboard"] for b in row]


def test_default_has_no_style_and_is_unchanged():
    mk = btns(False).markup(topic="accident")
    assert not reactions.has_style(mk) and all("style" not in b for b in flat(mk))
    assert reactions.strip_style(btns(True).markup(topic="accident")) == mk       # بی‌رنگ‌شده‌ی رنگی = دقیقاً همان قبلی


def test_palette():
    mk = btns(True).markup(topic="accident")                                      # 🙏 😢 😡
    styles = {b["text"]: b["style"] for b in flat(mk)}
    assert styles["🙏"] == "primary" and styles["😢"] == "danger" and styles["😡"] == "danger"
    mk2 = btns(True).markup(topic="politics")                                     # 👍 👎 🤔
    s2 = {b["text"]: b["style"] for b in flat(mk2)}
    assert s2["👍"] == "success" and s2["👎"] == "danger" and s2["🤔"] == "primary"
    assert {b["style"] for b in flat(mk)} <= OK and all("style" in b for b in flat(mk))
    util = mk["inline_keyboard"][1]
    assert [b["style"] for b in util] == ["primary", "success", "danger"]          # 📊 آبی · 🔖 سبز · 🚩 قرمز
    links = mk["inline_keyboard"][2]
    assert [b["style"] for b in links] == ["primary", "success"]                   # بله آبی · اشتراک سبز


def test_every_reaction_has_a_valid_style_and_callbacks_intact():
    assert set(reactions.KIND_STYLE) == set(reactions.EMOJI) and set(reactions.KIND_STYLE.values()) <= OK
    mk = btns(True).markup(counts={"up": 3}, kinds=("up", "fire", "sad"))
    assert [b["callback_data"] for b in mk["inline_keyboard"][0]] == ["rx:up", "rx:fire", "rx:sad"]
    assert mk["inline_keyboard"][0][0]["text"] == "👍 3" and mk["inline_keyboard"][0][0]["style"] == "success"


def test_strip_does_not_mutate():
    mk = btns(True).markup(); before = copy.deepcopy(mk)
    out = reactions.strip_style(mk)
    assert mk == before and reactions.has_style(mk) and not reactions.has_style(out)
    assert reactions.strip_style(None) is None


# ------------------------------------------------------------------ lane
class Bot:
    """تلگرامِ قدیمی/ناسازگار: هر کیبوردِ دارای style را با ۴۰۰ رد می‌کند."""
    def __init__(self, reject_style=True, reject_all_markup=False): self.calls, self.rs, self.ra = [], reject_style, reject_all_markup
    def send_text(self, chat, text, markup=None, parse_mode=None, reply_to=None):
        self.calls.append(markup)
        if markup and ((self.rs and reactions.has_style(markup)) or self.ra):
            raise tg.TgError("x", status=400, kind="other")
        return {"message_id": 1}


def lane(bot, colors=True):
    l = tg.TelegramLane(bot, "@c", St()); l.buttons = btns(colors); return l


def test_style_rejected_falls_back_to_plain_buttons_not_no_buttons():
    b = Bot(); l = lane(b)
    l.submit_text("متن")
    assert l._send(l._head()) is None
    assert reactions.has_style(b.calls[0]) and b.calls[1] and not reactions.has_style(b.calls[1])      # دکمه‌ها ماندند، فقط بی‌رنگ
    assert l.counters["style_rejected"] == 1 and l.counters["markup_rejected"] == 0 and l._style_bad == 1


def test_after_three_rejections_buttons_go_plain_upfront():
    b = Bot(); l = lane(b)
    for i in range(3):
        l.submit_text(f"m{i}"); it = l._head(); l._send(it); l._finish(it)
    assert l._style_bad == 3
    b.calls.clear()
    l.submit_text("بعدی"); l._send(l._head())
    assert len(b.calls) == 1 and not reactions.has_style(b.calls[0]) and b.calls[0]              # از ابتدا بی‌رنگ، یک تلاش


def test_other_400_still_drops_buttons_as_before():
    b = Bot(reject_style=False, reject_all_markup=True); l = lane(b)
    l.submit_text("متن")
    assert l._send(l._head()) is None
    assert b.calls[-1] is None and l.counters["markup_rejected"] == 1                            # رفتار قبلی: خبر بدون دکمه می‌رود


def test_colors_off_never_adds_style_or_retries():
    b = Bot(); l = lane(b, colors=False)
    l.submit_text("متن")
    assert l._send(l._head()) is None and len(b.calls) == 1 and not reactions.has_style(b.calls[0]) and l.counters["style_rejected"] == 0


if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn(); n += 1
    print(f"{n} tests passed")
