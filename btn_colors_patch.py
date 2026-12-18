#!/usr/bin/env python3
"""پچ «دکمه‌های رنگی» (TG_BTN_COLORS): دکمه‌های زیر پست‌های تلگرام سبز/قرمز/آبی می‌شوند (Bot API ≥ 9.4).

اجرا از ریشه‌ی مخزن:  python btn_colors_patch.py --check   |   python btn_colors_patch.py
همه‌یا‌هیچ، ایدمپوتنت، پیش‌فرض خاموش (TG_BTN_COLORS=off). پیش‌نیاز: دکمه‌های تلگرام (reactions.py) و پچ‌های قبلی.
"""
import argparse
import base64
import os
import shutil
import sys

MARK = "# btn-colors:v1"

REACTIONS = [
    (r'''_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
''', r'''_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

# رنگ دکمه‌ها (TG_BTN_COLORS=on؛ Bot API ≥ 9.4): success = سبز، primary = آبی، danger = قرمز.
# کلاینت‌های قدیمی (قبل از فوریه‌ی ۲۰۲۶) دکمه‌ی معمولی می‌بینند. برای تغییر پالت همین سه جدول را ویرایش کن.
KIND_STYLE = {"up": "success", "clap": "success", "love": "success", "rise": "success",          # مثبت = سبز
              "down": "danger", "sad": "danger", "angry": "danger", "fall": "danger",            # منفی = قرمز
              "fire": "primary", "think": "primary", "wow": "primary", "pray": "primary"}        # خنثی/هیجان = آبی
ACTION_STYLE = {"stats": "primary", "save": "success", "flag": "danger"}
LINK_STYLE = {"bale": "primary", "share": "success"}


def has_style(markup):
    try:
        return any("style" in b for row in markup["inline_keyboard"] for b in row)
    except (TypeError, KeyError):
        return False


def strip_style(markup):
    """همان صفحه‌کلید بدون رنگ (کپی؛ ورودی تغییر نمی‌کند)."""
    if not markup or "inline_keyboard" not in markup:
        return markup
    return {**markup, "inline_keyboard": [[{k: v for k, v in b.items() if k != "style"} for b in row] for row in markup["inline_keyboard"]]}
''', 1),
    (r'''                 react=False, stats=False, save=False, flag=False, by_topic=True, flag_threshold=3,
''', r'''                 react=False, stats=False, save=False, flag=False, by_topic=True, flag_threshold=3, colors=False,
''', 1),
    (r'''        self.react, self.stats, self.save, self.flag, self.by_topic = react, stats, save, flag, by_topic
''', r'''        self.react, self.stats, self.save, self.flag, self.by_topic = react, stats, save, flag, by_topic
        self.colors = bool(colors)
''', 1),
    (r'''    def markup(self, counts=None, kinds=None, topic=""):
''', r'''    def _b(self, button, style):
        return {**button, "style": style} if (self.colors and style) else button

    def markup(self, counts=None, kinds=None, topic=""):
''', 1),
    (r'''            rows.append([{"text": f"{EMOJI[k]} {c[k]}" if c.get(k) else EMOJI[k], "callback_data": PREFIX + k} for k in ks])''',
     r'''            rows.append([self._b({"text": f"{EMOJI[k]} {c[k]}" if c.get(k) else EMOJI[k], "callback_data": PREFIX + k}, KIND_STYLE.get(k)) for k in ks])''', 1),
    (r'''                util.append({"text": f"📊 {total}" if total else "📊 آمار", "callback_data": PREFIX + "stats"})''',
     r'''                util.append(self._b({"text": f"📊 {total}" if total else "📊 آمار", "callback_data": PREFIX + "stats"}, ACTION_STYLE["stats"]))''', 1),
    (r'''                util.append({"text": "🔖 ذخیره", "callback_data": PREFIX + "save"})''',
     r'''                util.append(self._b({"text": "🔖 ذخیره", "callback_data": PREFIX + "save"}, ACTION_STYLE["save"]))''', 1),
    (r'''                util.append({"text": "🚩 گزارش", "callback_data": PREFIX + "flag"})''',
     r'''                util.append(self._b({"text": "🚩 گزارش", "callback_data": PREFIX + "flag"}, ACTION_STYLE["flag"]))''', 1),
    (r'''            links.append({"text": self.bale_text, "url": self.bale_url})''',
     r'''            links.append(self._b({"text": self.bale_text, "url": self.bale_url}, LINK_STYLE["bale"]))''', 1),
    (r'''            links.append({"text": self.share_text, "url": self.share_url})''',
     r'''            links.append(self._b({"text": self.share_text, "url": self.share_url}, LINK_STYLE["share"]))''', 1),
    (r'''        by_topic=settings.TG_REACT_BY_TOPIC, flag_threshold=settings.TG_FLAG_THRESHOLD,
''', r'''        by_topic=settings.TG_REACT_BY_TOPIC, flag_threshold=settings.TG_FLAG_THRESHOLD, colors=getattr(settings, "TG_BTN_COLORS", False),
''', 1),
]

TG = [
    (r'''import render
''', r'''import render
import reactions
''', 1),
    (r'''        self._markup_bad = 0
''', r'''        self._markup_bad = 0
        self._style_bad = 0             # رد شدنِ «رنگ دکمه‌ها» توسط تلگرام؛ سه بار = دکمه‌ها بی‌رنگ می‌روند (نه حذف دکمه)
''', 1),
    (r'''        return self.buttons.markup(topic=(item or {}).get("topic", ""))''',
     r'''        mk = self.buttons.markup(topic=(item or {}).get("topic", ""))
        return reactions.strip_style(mk) if (mk and self._style_bad >= 3) else mk''', 1),
    (r'''        if err is not None and mk and err.status == 400 and getattr(err, "kind", "") != "chat":
''', r'''        if err is not None and mk and err.status == 400 and getattr(err, "kind", "") not in ("chat", "too_large") and reactions.has_style(mk):
            # ۴۰۰ یعنی قطعاً نرفته؛ شاید رنگ دکمه‌ها رد شده: اول همان دکمه‌ها بی‌رنگ، تا دکمه‌ها (و خبر) از دست نروند
            self.counters["style_rejected"] += 1
            self._style_bad += 1
            mk = reactions.strip_style(mk)
            err = self._send_once(item, mk)
        if err is not None and mk and err.status == 400 and getattr(err, "kind", "") != "chat":
''', 1),
]

SETTINGS_BLOCK = r'''

# ---- دکمه‌های رنگی تلگرام (reactions.py)؛ پیش‌فرض خاموش ----
TG_BTN_COLORS = _flag("TG_BTN_COLORS")     # روشن = دکمه‌های زیر پست سبز/قرمز/آبی (Bot API ≥ 9.4؛ کلاینت قدیمی بی‌رنگ می‌بیند)
''' + MARK + "\n"

TEST_B64 = """
IiIi2KrYs9iq4oCM2YfYp9uMINiv2qnZhdmH4oCM2YfYp9uMINix2Ybar9uMINiq2YTar9ix2KfZhSAoVEdfQlROX0NPTE9SUyku
IiIiCmltcG9ydCBjb3B5CmltcG9ydCBvcwppbXBvcnQgc3lzCgpzeXMucGF0aC5pbnNlcnQoMCwgb3MucGF0aC5kaXJuYW1lKG9z
LnBhdGguZGlybmFtZShvcy5wYXRoLmFic3BhdGgoX19maWxlX18pKSkpCgppbXBvcnQgcmVhY3Rpb25zICAgICAgICAgICAgICAg
ICAgICAgICAgICAgICAgICAgICAjIG5vcWE6IEU0MDIKaW1wb3J0IHRlbGVncmFtX291dCBhcyB0ZyAgICAgICAgICAgICAgICAg
ICAgICAgICAgIyBub3FhOiBFNDAyCgpPSyA9IHsic3VjY2VzcyIsICJwcmltYXJ5IiwgImRhbmdlciJ9CgoKY2xhc3MgU3Q6CiAg
ICBkZWYgX19pbml0X18oc2VsZik6IHNlbGYuZGF0YSwgc2VsZi5kaXJ0eSA9IHt9LCBGYWxzZQoKCmRlZiBidG5zKGNvbG9ycywg
Kiprdyk6CiAgICBrdyA9IHsicmVhY3QiOiBUcnVlLCAic3RhdHMiOiBUcnVlLCAic2F2ZSI6IFRydWUsICJmbGFnIjogVHJ1ZSwg
ImJhbGVfdXJsIjogImh0dHBzOi8vYmxlLmlyL3giLCAic2hhcmVfdXJsIjogImh0dHBzOi8vdC5tZS9zaGFyZS91cmw/dXJsPXgi
LCAqKmt3fQogICAgcmV0dXJuIHJlYWN0aW9ucy5CdXR0b25zKFN0KCksIGNvbG9ycz1jb2xvcnMsICoqa3cpCgoKZGVmIGZsYXQo
bWspOgogICAgcmV0dXJuIFtiIGZvciByb3cgaW4gbWtbImlubGluZV9rZXlib2FyZCJdIGZvciBiIGluIHJvd10KCgpkZWYgdGVz
dF9kZWZhdWx0X2hhc19ub19zdHlsZV9hbmRfaXNfdW5jaGFuZ2VkKCk6CiAgICBtayA9IGJ0bnMoRmFsc2UpLm1hcmt1cCh0b3Bp
Yz0iYWNjaWRlbnQiKQogICAgYXNzZXJ0IG5vdCByZWFjdGlvbnMuaGFzX3N0eWxlKG1rKSBhbmQgYWxsKCJzdHlsZSIgbm90IGlu
IGIgZm9yIGIgaW4gZmxhdChtaykpCiAgICBhc3NlcnQgcmVhY3Rpb25zLnN0cmlwX3N0eWxlKGJ0bnMoVHJ1ZSkubWFya3VwKHRv
cGljPSJhY2NpZGVudCIpKSA9PSBtayAgICAgICAjINio24zigIzYsdmG2q/igIzYtNiv2YfigIzbjCDYsdmG2q/bjCA9INiv2YLb
jNmC2KfZiyDZh9mF2KfZhiDZgtio2YTbjAoKCmRlZiB0ZXN0X3BhbGV0dGUoKToKICAgIG1rID0gYnRucyhUcnVlKS5tYXJrdXAo
dG9waWM9ImFjY2lkZW50IikgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICMg8J+ZjyDwn5iiIPCfmKEKICAg
IHN0eWxlcyA9IHtiWyJ0ZXh0Il06IGJbInN0eWxlIl0gZm9yIGIgaW4gZmxhdChtayl9CiAgICBhc3NlcnQgc3R5bGVzWyLwn5mP
Il0gPT0gInByaW1hcnkiIGFuZCBzdHlsZXNbIvCfmKIiXSA9PSAiZGFuZ2VyIiBhbmQgc3R5bGVzWyLwn5ihIl0gPT0gImRhbmdl
ciIKICAgIG1rMiA9IGJ0bnMoVHJ1ZSkubWFya3VwKHRvcGljPSJwb2xpdGljcyIpICAgICAgICAgICAgICAgICAgICAgICAgICAg
ICAgICAgICAgICMg8J+RjSDwn5GOIPCfpJQKICAgIHMyID0ge2JbInRleHQiXTogYlsic3R5bGUiXSBmb3IgYiBpbiBmbGF0KG1r
Mil9CiAgICBhc3NlcnQgczJbIvCfkY0iXSA9PSAic3VjY2VzcyIgYW5kIHMyWyLwn5GOIl0gPT0gImRhbmdlciIgYW5kIHMyWyLw
n6SUIl0gPT0gInByaW1hcnkiCiAgICBhc3NlcnQge2JbInN0eWxlIl0gZm9yIGIgaW4gZmxhdChtayl9IDw9IE9LIGFuZCBhbGwo
InN0eWxlIiBpbiBiIGZvciBiIGluIGZsYXQobWspKQogICAgdXRpbCA9IG1rWyJpbmxpbmVfa2V5Ym9hcmQiXVsxXQogICAgYXNz
ZXJ0IFtiWyJzdHlsZSJdIGZvciBiIGluIHV0aWxdID09IFsicHJpbWFyeSIsICJzdWNjZXNzIiwgImRhbmdlciJdICAgICAgICAg
ICMg8J+TiiDYotio24wgwrcg8J+UliDYs9io2LIgwrcg8J+aqSDZgtix2YXYsgogICAgbGlua3MgPSBta1siaW5saW5lX2tleWJv
YXJkIl1bMl0KICAgIGFzc2VydCBbYlsic3R5bGUiXSBmb3IgYiBpbiBsaW5rc10gPT0gWyJwcmltYXJ5IiwgInN1Y2Nlc3MiXSAg
ICAgICAgICAgICAgICAgICAjINio2YTZhyDYotio24wgwrcg2KfYtNiq2LHYp9qpINiz2KjYsgoKCmRlZiB0ZXN0X2V2ZXJ5X3Jl
YWN0aW9uX2hhc19hX3ZhbGlkX3N0eWxlX2FuZF9jYWxsYmFja3NfaW50YWN0KCk6CiAgICBhc3NlcnQgc2V0KHJlYWN0aW9ucy5L
SU5EX1NUWUxFKSA9PSBzZXQocmVhY3Rpb25zLkVNT0pJKSBhbmQgc2V0KHJlYWN0aW9ucy5LSU5EX1NUWUxFLnZhbHVlcygpKSA8
PSBPSwogICAgbWsgPSBidG5zKFRydWUpLm1hcmt1cChjb3VudHM9eyJ1cCI6IDN9LCBraW5kcz0oInVwIiwgImZpcmUiLCAic2Fk
IikpCiAgICBhc3NlcnQgW2JbImNhbGxiYWNrX2RhdGEiXSBmb3IgYiBpbiBta1siaW5saW5lX2tleWJvYXJkIl1bMF1dID09IFsi
cng6dXAiLCAicng6ZmlyZSIsICJyeDpzYWQiXQogICAgYXNzZXJ0IG1rWyJpbmxpbmVfa2V5Ym9hcmQiXVswXVswXVsidGV4dCJd
ID09ICLwn5GNIDMiIGFuZCBta1siaW5saW5lX2tleWJvYXJkIl1bMF1bMF1bInN0eWxlIl0gPT0gInN1Y2Nlc3MiCgoKZGVmIHRl
c3Rfc3RyaXBfZG9lc19ub3RfbXV0YXRlKCk6CiAgICBtayA9IGJ0bnMoVHJ1ZSkubWFya3VwKCk7IGJlZm9yZSA9IGNvcHkuZGVl
cGNvcHkobWspCiAgICBvdXQgPSByZWFjdGlvbnMuc3RyaXBfc3R5bGUobWspCiAgICBhc3NlcnQgbWsgPT0gYmVmb3JlIGFuZCBy
ZWFjdGlvbnMuaGFzX3N0eWxlKG1rKSBhbmQgbm90IHJlYWN0aW9ucy5oYXNfc3R5bGUob3V0KQogICAgYXNzZXJ0IHJlYWN0aW9u
cy5zdHJpcF9zdHlsZShOb25lKSBpcyBOb25lCgoKIyAtLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0t
LS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0gbGFuZQpjbGFzcyBCb3Q6CiAgICAiIiLYqtmE2q/Ysdin2YXZkCDZgtiv24zZhduML9mG
2KfYs9in2LLar9in2LE6INmH2LEg2qnbjNio2YjYsdiv2ZAg2K/Yp9ix2KfbjCBzdHlsZSDYsdinINio2Kcg27TbsNuwINix2K8g
2YXbjOKAjNqp2YbYry4iIiIKICAgIGRlZiBfX2luaXRfXyhzZWxmLCByZWplY3Rfc3R5bGU9VHJ1ZSwgcmVqZWN0X2FsbF9tYXJr
dXA9RmFsc2UpOiBzZWxmLmNhbGxzLCBzZWxmLnJzLCBzZWxmLnJhID0gW10sIHJlamVjdF9zdHlsZSwgcmVqZWN0X2FsbF9tYXJr
dXAKICAgIGRlZiBzZW5kX3RleHQoc2VsZiwgY2hhdCwgdGV4dCwgbWFya3VwPU5vbmUsIHBhcnNlX21vZGU9Tm9uZSwgcmVwbHlf
dG89Tm9uZSk6CiAgICAgICAgc2VsZi5jYWxscy5hcHBlbmQobWFya3VwKQogICAgICAgIGlmIG1hcmt1cCBhbmQgKChzZWxmLnJz
IGFuZCByZWFjdGlvbnMuaGFzX3N0eWxlKG1hcmt1cCkpIG9yIHNlbGYucmEpOgogICAgICAgICAgICByYWlzZSB0Zy5UZ0Vycm9y
KCJ4Iiwgc3RhdHVzPTQwMCwga2luZD0ib3RoZXIiKQogICAgICAgIHJldHVybiB7Im1lc3NhZ2VfaWQiOiAxfQoKCmRlZiBsYW5l
KGJvdCwgY29sb3JzPVRydWUpOgogICAgbCA9IHRnLlRlbGVncmFtTGFuZShib3QsICJAYyIsIFN0KCkpOyBsLmJ1dHRvbnMgPSBi
dG5zKGNvbG9ycyk7IHJldHVybiBsCgoKZGVmIHRlc3Rfc3R5bGVfcmVqZWN0ZWRfZmFsbHNfYmFja190b19wbGFpbl9idXR0b25z
X25vdF9ub19idXR0b25zKCk6CiAgICBiID0gQm90KCk7IGwgPSBsYW5lKGIpCiAgICBsLnN1Ym1pdF90ZXh0KCLZhdiq2YYiKQog
ICAgYXNzZXJ0IGwuX3NlbmQobC5faGVhZCgpKSBpcyBOb25lCiAgICBhc3NlcnQgcmVhY3Rpb25zLmhhc19zdHlsZShiLmNhbGxz
WzBdKSBhbmQgYi5jYWxsc1sxXSBhbmQgbm90IHJlYWN0aW9ucy5oYXNfc3R5bGUoYi5jYWxsc1sxXSkgICAgICAjINiv2qnZhdmH
4oCM2YfYpyDZhdin2YbYr9mG2K/YjCDZgdmC2Lcg2KjbjOKAjNix2YbarwogICAgYXNzZXJ0IGwuY291bnRlcnNbInN0eWxlX3Jl
amVjdGVkIl0gPT0gMSBhbmQgbC5jb3VudGVyc1sibWFya3VwX3JlamVjdGVkIl0gPT0gMCBhbmQgbC5fc3R5bGVfYmFkID09IDEK
CgpkZWYgdGVzdF9hZnRlcl90aHJlZV9yZWplY3Rpb25zX2J1dHRvbnNfZ29fcGxhaW5fdXBmcm9udCgpOgogICAgYiA9IEJvdCgp
OyBsID0gbGFuZShiKQogICAgZm9yIGkgaW4gcmFuZ2UoMyk6CiAgICAgICAgbC5zdWJtaXRfdGV4dChmIm17aX0iKTsgaXQgPSBs
Ll9oZWFkKCk7IGwuX3NlbmQoaXQpOyBsLl9maW5pc2goaXQpCiAgICBhc3NlcnQgbC5fc3R5bGVfYmFkID09IDMKICAgIGIuY2Fs
bHMuY2xlYXIoKQogICAgbC5zdWJtaXRfdGV4dCgi2KjYudiv24wiKTsgbC5fc2VuZChsLl9oZWFkKCkpCiAgICBhc3NlcnQgbGVu
KGIuY2FsbHMpID09IDEgYW5kIG5vdCByZWFjdGlvbnMuaGFzX3N0eWxlKGIuY2FsbHNbMF0pIGFuZCBiLmNhbGxzWzBdICAgICAg
ICAgICAgICAjINin2LIg2KfYqNiq2K/YpyDYqNuM4oCM2LHZhtqv2Iwg24zaqSDYqtmE2KfYtAoKCmRlZiB0ZXN0X290aGVyXzQw
MF9zdGlsbF9kcm9wc19idXR0b25zX2FzX2JlZm9yZSgpOgogICAgYiA9IEJvdChyZWplY3Rfc3R5bGU9RmFsc2UsIHJlamVjdF9h
bGxfbWFya3VwPVRydWUpOyBsID0gbGFuZShiKQogICAgbC5zdWJtaXRfdGV4dCgi2YXYqtmGIikKICAgIGFzc2VydCBsLl9zZW5k
KGwuX2hlYWQoKSkgaXMgTm9uZQogICAgYXNzZXJ0IGIuY2FsbHNbLTFdIGlzIE5vbmUgYW5kIGwuY291bnRlcnNbIm1hcmt1cF9y
ZWplY3RlZCJdID09IDEgICAgICAgICAgICAgICAgICAgICAgICAgICAgIyDYsdmB2KrYp9ixINmC2KjZhNuMOiDYrtio2LEg2KjY
r9mI2YYg2K/aqdmF2Ycg2YXbjOKAjNix2YjYrwoKCmRlZiB0ZXN0X2NvbG9yc19vZmZfbmV2ZXJfYWRkc19zdHlsZV9vcl9yZXRy
aWVzKCk6CiAgICBiID0gQm90KCk7IGwgPSBsYW5lKGIsIGNvbG9ycz1GYWxzZSkKICAgIGwuc3VibWl0X3RleHQoItmF2KrZhiIp
CiAgICBhc3NlcnQgbC5fc2VuZChsLl9oZWFkKCkpIGlzIE5vbmUgYW5kIGxlbihiLmNhbGxzKSA9PSAxIGFuZCBub3QgcmVhY3Rp
b25zLmhhc19zdHlsZShiLmNhbGxzWzBdKSBhbmQgbC5jb3VudGVyc1sic3R5bGVfcmVqZWN0ZWQiXSA9PSAwCgoKaWYgX19uYW1l
X18gPT0gIl9fbWFpbl9fIjoKICAgIG4gPSAwCiAgICBmb3IgbmFtZSwgZm4gaW4gc29ydGVkKGdsb2JhbHMoKS5pdGVtcygpKToK
ICAgICAgICBpZiBuYW1lLnN0YXJ0c3dpdGgoInRlc3RfIikgYW5kIGNhbGxhYmxlKGZuKToKICAgICAgICAgICAgZm4oKTsgbiAr
PSAxCiAgICBwcmludChmIntufSB0ZXN0cyBwYXNzZWQiKQo=
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    root = os.path.abspath(a.root)
    out, problems = {}, []
    for rel, edits in (("reactions.py", REACTIONS), ("telegram_out.py", TG)):
        path = os.path.join(root, rel)
        if not os.path.isfile(path):
            problems.append(f"{rel}: فایل پیدا نشد"); continue
        src = open(path, encoding="utf-8").read()
        if MARK in src:
            print(f"= {rel}: قبلاً پچ شده؛ رد شد"); continue
        for i, (old, new, n) in enumerate(edits, 1):
            c = src.count(old)
            if c != n:
                problems.append(f"{rel}: لنگر {i} باید {n} بار باشد ولی {c} بار پیدا شد: {old.strip().splitlines()[0][:70]!r}")
                break
            src = src.replace(old, new)
        else:
            out[rel] = src.rstrip("\n") + "\n" + MARK + "\n"
    spath = os.path.join(root, "settings.py")
    s = open(spath, encoding="utf-8").read() if os.path.isfile(spath) else None
    if s is None or "_flag(" not in s:
        problems.append("settings.py: پیدا نشد یا _flag ندارد")
    elif MARK in s:
        print("= settings.py: قبلاً پچ شده؛ رد شد")
    else:
        out["settings.py"] = s.rstrip("\n") + "\n" + SETTINGS_BLOCK
    if problems:
        print("\n✗ پچ اعمال نشد (هیچ فایلی تغییر نکرد):")
        for p in problems:
            print("  -", p)
        return 1
    print(f"\n✓ همه‌ی لنگرها پیدا شد: {', '.join(sorted(out)) or '—'}")
    if a.check:
        print("(حالت --check: چیزی نوشته نشد)")
        return 0
    for rel, text in out.items():
        shutil.copyfile(os.path.join(root, rel), os.path.join(root, rel) + ".orig")
        open(os.path.join(root, rel), "w", encoding="utf-8").write(text)
        print(f"  patched {rel} (پشتیبان: {rel}.orig)")
    dst = os.path.join(root, "tests", "test_btn_colors.py")
    if not os.path.exists(dst):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        open(dst, "wb").write(base64.b64decode(TEST_B64))
        print("  added   tests/test_btn_colors.py")
    print("\nبعدش: pytest -q ؛ و Variable «TG_BTN_COLORS=on» را در workflow بگذار.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
