#!/usr/bin/env python3
"""پچ «زنجیره‌ی ماجرا» (STORY_REPLY): پیامِ ادامه به پستِ قبلیِ همان ماجرا ریپلای می‌شود، با برچسب «↩️ ادامه‌ی خبر ساعت ۱۴:۱۰».

پیش‌نیاز: پچ rich-render (v1) قبلاً اعمال شده باشد.
اجرا از ریشه‌ی مخزن:  python story_thread_patch.py --check   |   python story_thread_patch.py
همه‌یا‌هیچ، ایدمپوتنت، پیش‌فرض خاموش (STORY_REPLY=off).
"""
import argparse
import os
import shutil
import sys

import base64
MARK = "# story-thread:v1"

POLL = [
    (r'''def _decorated(text, deco):
''', r'''# ---- زنجیره‌ی «ماجرا» (STORY_REPLY): ادامه‌ی یک ماجرا به پستِ قبلیِ همان ماجرا ریپلای می‌شود ----
PUBLISHED = {}          # کلید محتوا -> {"bale": شناسه‌ی پیام در بله, "ref": شناسه‌ی داخلی برای تلگرام, "t": زمان}؛ فقط RAM


def _story_key(text):
    """همان کلیدِ ۲۰۰ نویسه‌ی اولِ متنِ پاک‌شده که حافظه‌ی معنایی هم ماجرا را با آن می‌شناسد (فاصله‌ها یکدست)."""
    return " ".join((text or "").split())[:200]


def _parent_key(res, olds):
    """story_of تحلیل‌گر = شماره‌ی (۱..N) یکی از «خبرهای قبلی» (olds) → کلید آن خبر؛ بدون ماجرا = ''."""
    k = res.get("story_of") or 0
    return _story_key(olds[k - 1]) if isinstance(k, int) and not isinstance(k, bool) and 0 < k <= len(olds) else ""


def _story_plan(deco, text):
    """None = بدون ریپلای (خاموش یا deco نیست). وگرنه: send (به FanoutBale/BaleClient)، ref (شناسه‌ی همین پست)، note (برچسب متن)."""
    if not settings.STORY_REPLY or not deco:
        return None
    ref = hashlib.sha1(_story_key(text).encode("utf-8")).hexdigest()[:16]
    send, note = {"ref": ref}, ""
    parent = PUBLISHED.get(deco.get("parent") or "")
    if parent and time.time() - parent["t"] <= settings.STORY_REPLY_MAX_H * 3600:
        if parent.get("bale"):
            send["bale"] = parent["bale"]
        if parent.get("ref"):
            send["tg_ref"] = parent["ref"]
        if len(send) > 1:
            hhmm = presentation.tehran_now(datetime.fromtimestamp(parent["t"], timezone.utc)).strftime("%H:%M")
            note = "↩️ ادامه‌ی خبر ساعت " + render.fa_digits(hhmm)
    return {"send": send, "ref": ref, "note": note}


def _story_record(text, res, plan):
    """بعد از ارسال موفق: شناسه‌ی پیامِ بله را نگه می‌داریم تا ادامه‌های بعدی به آن ریپلای شوند."""
    if not plan:
        return
    mid = res.get("message_id") if isinstance(res, dict) else None
    PUBLISHED[_story_key(text)] = {"bale": mid, "ref": plan["ref"], "t": time.time()}
    while len(PUBLISHED) > 300:
        PUBLISHED.pop(next(iter(PUBLISHED)))


def _decorated(text, deco):
''', 1),
    (r'''STORY_META["topic"], STORY_META["sum"], STORY_META["title"] = res.get("topic", ""), res.get("summary", ""), res.get("title", "")''',
     r'''STORY_META["topic"], STORY_META["sum"], STORY_META["title"] = res.get("topic", ""), res.get("summary", ""), res.get("title", ""); STORY_META["parent"] = _parent_key(res, olds)''', 2),
    (r'''STORY_META.update(n=0, fu="", of=0, topic="", sum="", title="")''', r'''STORY_META.update(n=0, fu="", of=0, topic="", sum="", title="", parent="")''', 3),
    (r'''    deco["title"] = STORY_META.get("title", "")''', r'''    deco["title"] = STORY_META.get("title", "")
    deco["parent"] = STORY_META.get("parent", "")''', 1),
    (r'''    _rich = render.for_poll(text, deco, settings)''', r'''    _story = _story_plan(deco, text)                  # STORY_REPLY خاموش = None
    if _story:
        deco = {**deco, "reply_note": _story["note"]}
    _rich = render.for_poll(text, deco, settings)''', 1),
    (r'''        caption, qkw = _rich["plain"], {**qkw, "rich": _rich["extra"]}
''', r'''        caption, qkw = _rich["plain"], {**qkw, "rich": _rich["extra"]}
    if _story:
        qkw = {**qkw, "story": _story["send"]}
''', 1),
    (r'''            await asyncio.to_thread(
                bale.send_media, settings.BALE_DESTINATION, media_path, caption, _ckind or media_kind(message), **qkw
            )
        else:
            await asyncio.to_thread(bale.send_text, settings.BALE_DESTINATION, caption, **qkw)
''', r'''            _res = await asyncio.to_thread(
                bale.send_media, settings.BALE_DESTINATION, media_path, caption, _ckind or media_kind(message), **qkw
            )
        else:
            _res = await asyncio.to_thread(bale.send_text, settings.BALE_DESTINATION, caption, **qkw)
        _story_record(text, _res, _story)
''', 1),
]

BALE = [
    (r'''    def pin_message(self, chat_id, message_id):''', r'''    def _reply_extra(self, story):
        """ریپلای به پستِ قبلیِ همان ماجرا (story از poll.forward)؛ بدون شناسه = {}."""
        mid = (story or {}).get("bale")
        return {"reply_to_message_id": mid} if mid else {}

    def pin_message(self, chat_id, message_id):''', 1),
    (r'''            self._rich_bad += 1
            if self._rich_bad >= 3:
                self._rich_ok = False
''', r'''            if any(rich_data.get(k) != plain.get(k) for k in ("text", "caption", "parse_mode", "reply_markup")):
                self._rich_bad += 1                 # فقط وقتی خودِ بخش غنی (نه ریپلای) می‌تواند مقصر باشد
                if self._rich_bad >= 3:
                    self._rich_ok = False
''', 1),
    (r'''    def send_text(self, chat_id, text, silent=False, rich=None):''', r'''    def send_text(self, chat_id, text, silent=False, rich=None, story=None):''', 1),
    (r'''            rd = self._rich_data(rich, plain, TEXT_LIMIT, "text") if len(chunks) == 1 else None
''', r'''            rd = self._rich_data(rich, plain, TEXT_LIMIT, "text") if len(chunks) == 1 else None
            if i == 0 and self._reply_extra(story):         # ریپلای فقط روی تکه‌ی اول؛ رد شدنش = همان پیام بدون ریپلای
                rd = {**(rd or plain), **self._reply_extra(story)}
''', 1),
    (r'''    def send_media(self, chat_id, path, caption, media_type, silent=False, rich=None):''', r'''    def send_media(self, chat_id, path, caption, media_type, silent=False, rich=None, story=None):''', 1),
    (r'''        rd = self._rich_data(rich, data, CAPTION_LIMIT, "caption") if (caption and not too_long) else None
''', r'''        rd = self._rich_data(rich, data, CAPTION_LIMIT, "caption") if (caption and not too_long) else None
        if self._reply_extra(story):
            rd = {**(rd or data), **self._reply_extra(story)}
''', 1),
]

TG = [
    (r'''    def send_text(self, chat, text, markup=None, parse_mode=None):''', r'''    def send_text(self, chat, text, markup=None, parse_mode=None, reply_to=None):''', 1),
    (r'''            if parse_mode:
                data["parse_mode"] = parse_mode
            if markup and i == len(chunks) - 1:''', r'''            if parse_mode:
                data["parse_mode"] = parse_mode
            if reply_to and i == 0:                       # ریپلای به پستِ قبلیِ همان ماجرا؛ اگر آن پست پاک شده بود بدون ریپلای می‌رود
                data["reply_to_message_id"] = reply_to
                data["allow_sending_without_reply"] = "true"
            if markup and i == len(chunks) - 1:''', 1),
    (r'''    def send_media(self, chat, path, caption, kind, markup=None, parse_mode=None):''', r'''    def send_media(self, chat, path, caption, kind, markup=None, parse_mode=None, reply_to=None):''', 1),
    (r'''        data = {"chat_id": chat}
        if caption and not too_long:''', r'''        data = {"chat_id": chat}
        if reply_to:
            data["reply_to_message_id"] = reply_to
            data["allow_sending_without_reply"] = "true"
        if caption and not too_long:''', 1),
    (r'''        self._markup_bad = 0
''', r'''        self._markup_bad = 0
        self.ref_ids = collections.OrderedDict()   # شناسه‌ی داخلی پست -> message_id در تلگرام (برای ریپلای ماجرا)؛ فقط RAM
''', 1),
    (r'''    def submit_text(self, text, html=None, topic=""):
        return self._submit(_key("t", text), {"type": "text", "text": text, "html": html, "topic": topic or ""})''',
     r'''    def submit_text(self, text, html=None, topic="", ref="", reply_ref=""):
        return self._submit(_key("t", text), {"type": "text", "text": text, "html": html, "topic": topic or "", "ref": ref, "reply_ref": reply_ref})''', 1),
    (r'''    def submit_media(self, path, caption, kind, html=None, topic=""):''', r'''    def submit_media(self, path, caption, kind, html=None, topic="", ref="", reply_ref=""):''', 1),
    (r'''"kind": kind, "html": html, "topic": topic or ""})''', r'''"kind": kind, "html": html, "topic": topic or "", "ref": ref, "reply_ref": reply_ref})''', 1),
    (r'''        if html:
            kw["parse_mode"] = "HTML"
''', r'''        if html:
            kw["parse_mode"] = "HTML"
        rid = self.ref_ids.get(item.get("reply_ref") or "")
        if rid:
            kw["reply_to"] = rid
''', 1),
    (r'''                self.counters["sent"] += 1
                self.last_ok, self.last_error = self.clock(), None
''', r'''                self.counters["sent"] += 1
                self._note_ref(item)
                self.last_ok, self.last_error = self.clock(), None
''', 1),
    (r'''    def _head(self):
''', r'''    def _note_ref(self, item):
        ref, res = item.get("ref"), item.get("res")
        mid = res.get("message_id") if isinstance(res, dict) else None
        if ref and mid:
            self.ref_ids[ref] = mid
            while len(self.ref_ids) > 500:
                self.ref_ids.popitem(last=False)

    def _head(self):
''', 1),
    (r'''    def send_text(self, chat_id, text, **kw):
''', r'''    @staticmethod
    def _split_story(kw):
        """story (از poll.forward): ref/tg_ref برای مسیر تلگرام؛ شناسه‌ی پیام بله برای ریپلای در بله (فقط وقتی هست به کلاینت واقعی می‌رسد)."""
        st = kw.pop("story", None) or {}
        lane = {k: v for k, v in (("ref", st.get("ref")), ("reply_ref", st.get("tg_ref"))) if v}
        if st.get("bale"):
            kw["story"] = {"bale": st["bale"]}
        return lane, kw

    def send_text(self, chat_id, text, **kw):
''', 1),
    (r'''topic = kw.pop("tg_topic", "")''', r'''topic = kw.pop("tg_topic", "")
        lane_kw, kw = self._split_story(kw)''', 2),
    (r'''**({"topic": topic} if topic else {}))''', r'''**({"topic": topic} if topic else {}), **lane_kw)''', 2),
]

RENDER = [
    (r'''    signature: str = ""


def build_post''', r'''    signature: str = ""
    note: str = ""        # «↩️ ادامه‌ی خبر ساعت ۱۴:۱۰» (STORY_REPLY)


def build_post''', 1),
    (r'''        signature=getattr(cfg, "SIGNATURE", "") or "",
    )''', r'''        signature=getattr(cfg, "SIGNATURE", "") or "",
        note=" ".join(str(deco.get("reply_note") or "").split()),
    )''', 1),
    (r'''    if p.title:
        top.append("▌ " + p.title)''', r'''    if p.note:
        top.append(p.note)
    if p.title:
        top.append("▌ " + p.title)''', 1),
    (r'''    top = "\n".join(x for x in (hdr, "<b>%s</b>" % e(p.title) if p.title else "") if x)''',
     r'''    top = "\n".join(x for x in (hdr, "<i>%s</i>" % e(p.note) if p.note else "", "<b>%s</b>" % e(p.title) if p.title else "") if x)''', 1),
    (r'''    if p.title:
        top.append("*%s*" % _md(p.title))''', r'''    if p.note:
        top.append(_md(p.note))
    if p.title:
        top.append("*%s*" % _md(p.title))''', 1),
]

SETTINGS_BLOCK = r'''

# ---- زنجیره‌ی ماجرا (STORY_REPLY)؛ پیش‌فرض خاموش ----
STORY_REPLY = _flag("STORY_REPLY")                                       # روشن = پیامِ ادامه به پستِ قبلیِ همان ماجرا ریپلای می‌شود (بله و تلگرام)
STORY_REPLY_MAX_H = max(0.1, float(_get("STORY_REPLY_MAX_H", "12") or 12))   # پستِ قدیمی‌تر از این (ساعت) والد حساب نمی‌شود
''' + MARK + "\n"

TEST_B64 = """
IiIi2KrYs9iq4oCM2YfYp9uMINiy2YbYrNuM2LHZh+KAjNuMINmF2KfYrNix2KcgKFNUT1JZX1JFUExZKTog2LHbjNm+2YTYp9uM
INin2K/Yp9mF2YfigIzbjCDYrtio2LEg2KjZhyDZvtiz2KrZkCDZgtio2YTbjNmQINmH2YXYp9mGINmF2KfYrNix2KfYjCDYr9ix
INio2YTZhyDZiCDYqtmE2q/Ysdin2YUuIiIiCmltcG9ydCBhc3luY2lvCmltcG9ydCBvcwppbXBvcnQgc3lzCmltcG9ydCB0aW1l
CmZyb20gZGF0ZXRpbWUgaW1wb3J0IGRhdGV0aW1lLCB0aW1lem9uZQpmcm9tIHR5cGVzIGltcG9ydCBTaW1wbGVOYW1lc3BhY2Ug
YXMgTlMKCnN5cy5wYXRoLmluc2VydCgwLCBvcy5wYXRoLmRpcm5hbWUob3MucGF0aC5kaXJuYW1lKG9zLnBhdGguYWJzcGF0aChf
X2ZpbGVfXykpKSkKCmltcG9ydCBwb2xsICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgIyBub3FhOiBFNDAy
CmltcG9ydCByZW5kZXIgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgIyBub3FhOiBFNDAyCmltcG9ydCB0ZWxl
Z3JhbV9vdXQgYXMgdGcgICAgICAgICAgICAgICAgICAgICAgICAgIyBub3FhOiBFNDAyCmZyb20gYmFsZV9jbGllbnQgaW1wb3J0
IEJhbGVDbGllbnQsIEJhbGVFcnJvciAgICAgIyBub3FhOiBFNDAyCgpTID0gcG9sbC5zZXR0aW5ncwoKCmNsYXNzIEZsYWdzOgog
ICAgIiIi2KrZhti424zZhdin2Kog2LHYpyDZhdmI2YLYqtin2Ysg2LnZiNi2INmF24zigIzaqdmG2K8g2Ygg2KjYsdmF24zigIza
r9ix2K/Yp9mG2K8uIiIiCiAgICBkZWYgX19pbml0X18oc2VsZiwgKiprdyk6IHNlbGYua3csIHNlbGYub2xkID0ga3csIHt9CiAg
ICBkZWYgX19lbnRlcl9fKHNlbGYpOgogICAgICAgIGZvciBrLCB2IGluIHNlbGYua3cuaXRlbXMoKToKICAgICAgICAgICAgc2Vs
Zi5vbGRba10gPSBnZXRhdHRyKFMsIGssIE5vbmUpOyBzZXRhdHRyKFMsIGssIHYpCiAgICAgICAgcG9sbC5QVUJMSVNIRUQuY2xl
YXIoKQogICAgZGVmIF9fZXhpdF9fKHNlbGYsICphKToKICAgICAgICBmb3IgaywgdiBpbiBzZWxmLm9sZC5pdGVtcygpOgogICAg
ICAgICAgICBzZXRhdHRyKFMsIGssIHYpCiAgICAgICAgcG9sbC5QVUJMSVNIRUQuY2xlYXIoKQoKCiMgLS0tLS0tLS0tLS0tLS0t
LS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tINqp2YTbjNivINmIINmI2KfZhNivCmRl
ZiB0ZXN0X2tleXNfYW5kX3BhcmVudCgpOgogICAgYXNzZXJ0IHBvbGwuX3N0b3J5X2tleSgiICDYp9mE2YFcbiDYqCAgINisICAi
KSA9PSAi2KfZhNmBINioINisIgogICAgYXNzZXJ0IGxlbihwb2xsLl9zdG9yeV9rZXkoIngiICogNTAwKSkgPT0gMjAwCiAgICBv
bGRzID0gWyLYp9mI2YTbjCIsICLYr9mI2YXbjCAg2KjYpyAgINmB2KfYtdmE2YciXQogICAgYXNzZXJ0IHBvbGwuX3BhcmVudF9r
ZXkoeyJzdG9yeV9vZiI6IDJ9LCBvbGRzKSA9PSAi2K/ZiNmF24wg2KjYpyDZgdin2LXZhNmHIgogICAgYXNzZXJ0IHBvbGwuX3Bh
cmVudF9rZXkoeyJzdG9yeV9vZiI6IDB9LCBvbGRzKSA9PSAiIgogICAgYXNzZXJ0IHBvbGwuX3BhcmVudF9rZXkoeyJzdG9yeV9v
ZiI6IDN9LCBvbGRzKSA9PSAiIiAgICAgICAgICAgICMg2K7Yp9ix2Kwg2KfYsiDZgdmH2LHYs9iqCiAgICBhc3NlcnQgcG9sbC5f
cGFyZW50X2tleSh7InN0b3J5X29mIjogVHJ1ZX0sIG9sZHMpID09ICIiICAgICAgICAgIyBib29sINi52K/YryDZhtuM2LPYqgog
ICAgYXNzZXJ0IHBvbGwuX3BhcmVudF9rZXkoe30sIG9sZHMpID09ICIiCgoKZGVmIHRlc3RfcGxhbl9vZmZfYW5kX29uKCk6CiAg
ICB3aXRoIEZsYWdzKFNUT1JZX1JFUExZPUZhbHNlLCBTVE9SWV9SRVBMWV9NQVhfSD0xMik6CiAgICAgICAgYXNzZXJ0IHBvbGwu
X3N0b3J5X3BsYW4oeyJwYXJlbnQiOiAiayJ9LCAi2YXYqtmGIikgaXMgTm9uZQogICAgd2l0aCBGbGFncyhTVE9SWV9SRVBMWT1U
cnVlLCBTVE9SWV9SRVBMWV9NQVhfSD0xMik6CiAgICAgICAgYXNzZXJ0IHBvbGwuX3N0b3J5X3BsYW4oTm9uZSwgItmF2KrZhiIp
IGlzIE5vbmUKICAgICAgICBwID0gcG9sbC5fc3RvcnlfcGxhbih7InBhcmVudCI6ICIifSwgItmF2KrZhiIpICAgICAgICAgICAg
ICAgICAgIyDZhdin2KzYsdin24wg2KrYp9iy2Yc6INmB2YLYtyDYtNmG2KfYs9mH4oCM24wg2K7ZiNiv2LQgKNiq2Kcg2KjYudiv
2KfZiyDZiNin2YTYryDYtNmI2K8pCiAgICAgICAgYXNzZXJ0IHBbInNlbmQiXSA9PSB7InJlZiI6IHBbInJlZiJdfSBhbmQgcFsi
bm90ZSJdID09ICIiCiAgICAgICAgdCA9IGRhdGV0aW1lKDIwMjYsIDEyLCAxOCwgMTEsIDAsIHR6aW5mbz10aW1lem9uZS51dGMp
LnRpbWVzdGFtcCgpICAgICMg27HbtDrbs9uwINiq2YfYsdin2YYKICAgICAgICBwb2xsLlBVQkxJU0hFRFsiayJdID0geyJiYWxl
IjogNTUsICJyZWYiOiAicjEiLCAidCI6IHRpbWUudGltZSgpfQogICAgICAgIHAgPSBwb2xsLl9zdG9yeV9wbGFuKHsicGFyZW50
IjogImsifSwgItin2K/Yp9mF2YciKQogICAgICAgIGFzc2VydCBwWyJzZW5kIl1bImJhbGUiXSA9PSA1NSBhbmQgcFsic2VuZCJd
WyJ0Z19yZWYiXSA9PSAicjEiIGFuZCBwWyJub3RlIl0uc3RhcnRzd2l0aCgi4oap77iPINin2K/Yp9mF2YfigIzbjCDYrtio2LEg
2LPYp9i52KogIikKICAgICAgICBwb2xsLlBVQkxJU0hFRFsiayJdWyJ0Il0gPSB0CiAgICAgICAgUy5TVE9SWV9SRVBMWV9NQVhf
SCA9IDFlOQogICAgICAgIGFzc2VydCBwb2xsLl9zdG9yeV9wbGFuKHsicGFyZW50IjogImsifSwgItin2K/Yp9mF2YciKVsibm90
ZSJdID09ICLihqnvuI8g2KfYr9in2YXZh+KAjNuMINiu2KjYsSDYs9in2LnYqiDbsdu0Otuz27AiCiAgICAgICAgUy5TVE9SWV9S
RVBMWV9NQVhfSCA9IDEyCiAgICAgICAgcG9sbC5QVUJMSVNIRURbImsiXVsidCJdID0gdGltZS50aW1lKCkgLSAxMyAqIDM2MDAK
ICAgICAgICBhc3NlcnQgcG9sbC5fc3RvcnlfcGxhbih7InBhcmVudCI6ICJrIn0sICLYp9iv2KfZhdmHIilbInNlbmQiXS5nZXQo
ImJhbGUiKSBpcyBOb25lICAgICAgIyDZiNin2YTYr9mQINqp2YfZhtmHID0g2KjYr9mI2YYg2LHbjNm+2YTYp9uMCgoKZGVmIHRl
c3RfcmVjb3JkKCk6CiAgICB3aXRoIEZsYWdzKFNUT1JZX1JFUExZPVRydWUsIFNUT1JZX1JFUExZX01BWF9IPTEyKToKICAgICAg
ICBwbGFuID0gcG9sbC5fc3RvcnlfcGxhbih7ImltcCI6IDN9LCAi2YXYqtmGINin2YjZhCIpCiAgICAgICAgcG9sbC5fc3Rvcnlf
cmVjb3JkKCLZhdiq2YYg2KfZiNmEIiwgeyJtZXNzYWdlX2lkIjogN30sIHBsYW4pCiAgICAgICAgYXNzZXJ0IHBvbGwuUFVCTElT
SEVEW3BvbGwuX3N0b3J5X2tleSgi2YXYqtmGINin2YjZhCIpXVsiYmFsZSJdID09IDcKICAgICAgICBwb2xsLl9zdG9yeV9yZWNv
cmQoItio2K/ZiNmGINmG2KrbjNis2YciLCBOb25lLCBwb2xsLl9zdG9yeV9wbGFuKHsiaW1wIjogM30sICLYqNiv2YjZhiDZhtiq
24zYrNmHIikpCiAgICAgICAgYXNzZXJ0IHBvbGwuUFVCTElTSEVEW3BvbGwuX3N0b3J5X2tleSgi2KjYr9mI2YYg2YbYqtuM2KzZ
hyIpXVsiYmFsZSJdIGlzIE5vbmUKICAgICAgICBwb2xsLl9zdG9yeV9yZWNvcmQoIngiLCB7Im1lc3NhZ2VfaWQiOiAxfSwgTm9u
ZSkgICAgICAgICAgICAgIyDYrtin2YXZiNi0OiDahtuM2LLbjCDYq9io2Kog2YbZhduM4oCM2LTZiNivCiAgICAgICAgYXNzZXJ0
IHBvbGwuX3N0b3J5X2tleSgieCIpIG5vdCBpbiBwb2xsLlBVQkxJU0hFRAoKCiMgLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0t
LS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tIGZvcndhcmQg2LPYsdiq2KfYs9ix24wKY2xhc3MgQmFsZToK
ICAgIGRlZiBfX2luaXRfXyhzZWxmKTogc2VsZi5jYWxscywgc2VsZi5uID0gW10sIDEwMAogICAgZGVmIHNlbmRfdGV4dChzZWxm
LCBjaGF0LCB0ZXh0LCAqKmt3KToKICAgICAgICBzZWxmLm4gKz0gMTsgc2VsZi5jYWxscy5hcHBlbmQoKHRleHQsIGt3KSk7IHJl
dHVybiB7Im1lc3NhZ2VfaWQiOiBzZWxmLm59CiAgICBkZWYgc2VuZF9tZWRpYShzZWxmLCBjaGF0LCBwYXRoLCBjYXAsIGtpbmQs
ICoqa3cpOgogICAgICAgIHNlbGYubiArPSAxOyBzZWxmLmNhbGxzLmFwcGVuZCgoY2FwLCBrdykpOyByZXR1cm4geyJtZXNzYWdl
X2lkIjogc2VsZi5ufQoKCmNsYXNzIE1zZzoKICAgIG1lZGlhID0gTm9uZQogICAgZmlsZSA9IE5vbmUKCgpkZWYgX2Z3ZChiYWxl
LCB0ZXh0LCBkZWNvKToKICAgIGltcG9ydCB0ZW1wZmlsZQogICAgYXN5bmNpby5ydW4ocG9sbC5mb3J3YXJkKGJhbGUsIE1zZygp
LCB0ZXh0LCB0ZW1wZmlsZS5ta2R0ZW1wKCksIGRlY289ZGVjbykpCgoKZGVmIHRlc3RfZm9yd2FyZF90aHJlYWRzX2ZvbGxvd3Vw
KCk6CiAgICB3aXRoIEZsYWdzKFNUT1JZX1JFUExZPVRydWUsIFNUT1JZX1JFUExZX01BWF9IPTEyLCBSSUNIX01PREU9VHJ1ZSwg
QkFER0U9RmFsc2UsIFNUT1JZX0xBQkVMPUZhbHNlLCBUT1BJQ19UQUdTPUZhbHNlLCBUTERSX01JTl9DSEFSUz0wLAogICAgICAg
ICAgICAgICBSSUNIX1RJVExFPSJvZmYiLCBSSUNIX1RHPSJwbGFpbiIsIFJJQ0hfQkFMRT0iZmFuY3kiLCBSSUNIX1NUQU1QPUZh
bHNlLCBSSUNIX0NBUkQ9RmFsc2UsIFJJQ0hfQkFMRV9CVE49RmFsc2UpOgogICAgICAgIGIgPSBCYWxlKCkKICAgICAgICBmaXJz
dCA9ICLYstmE2LLZhNmH4oCM24wg27Ug2LHbjNi02KrYsduMINiv2LEg2LTZh9ixINix2K4g2K/Yp9ivIgogICAgICAgIF9md2Qo
YiwgZmlyc3QsIHsiaW1wIjogNCwgInBhcmVudCI6ICIifSkKICAgICAgICBhc3NlcnQgInN0b3J5IiBpbiBiLmNhbGxzWzBdWzFd
IGFuZCAiYmFsZSIgbm90IGluIGIuY2FsbHNbMF1bMV1bInN0b3J5Il0gICAgICAgICAgIyDZvtiz2Kog2KfZiNmEINmI2KfZhNiv
INmG2K/Yp9ix2K8KICAgICAgICBfZndkKGIsICLYqtmE2YHYp9iqINiy2YTYstmE2Ycg2KjZhyDbsduyINmG2YHYsSDYsdiz24zY
ryIsIHsiaW1wIjogNCwgInBhcmVudCI6IHBvbGwuX3N0b3J5X2tleShmaXJzdCl9KQogICAgICAgIHRleHQyLCBrdzIgPSBiLmNh
bGxzWzFdCiAgICAgICAgYXNzZXJ0IGt3Mlsic3RvcnkiXVsiYmFsZSJdID09IDEwMSBhbmQgdGV4dDIuc3RhcnRzd2l0aCgi4oap
77iPINin2K/Yp9mF2YfigIzbjCDYrtio2LEg2LPYp9i52KogIikgICAgICAjINix24zZvtmE2KfbjCDYqNmHINm+24zYp9mFINux
27DbsSDYqNmE2YcgKyDYqNix2obYs9ioCiAgICAgICAgX2Z3ZChiLCAi2LPZiNmF24wiLCB7ImltcCI6IDQsICJwYXJlbnQiOiBw
b2xsLl9zdG9yeV9rZXkoItiq2YTZgdin2Kog2LLZhNiy2YTZhyDYqNmHINux27Ig2YbZgdixINix2LPbjNivIil9KQogICAgICAg
IGFzc2VydCBiLmNhbGxzWzJdWzFdWyJzdG9yeSJdWyJiYWxlIl0gPT0gMTAyICAgICAgICAgICAgICAgICAgICAgICAgICAgICAg
ICAgICAgICAgICAgICMg2LLZhtis24zYsdmHOiDYp9iv2KfZhdmH4oCM24wg2KfYr9in2YXZhwoKCmRlZiB0ZXN0X2ZvcndhcmRf
b2ZmX2lzX3VuY2hhbmdlZCgpOgogICAgd2l0aCBGbGFncyhTVE9SWV9SRVBMWT1GYWxzZSwgUklDSF9NT0RFPUZhbHNlKToKICAg
ICAgICBiID0gQmFsZSgpCiAgICAgICAgX2Z3ZChiLCAi2YXYqtmGIiwgeyJpbXAiOiA0LCAicGFyZW50IjogImsifSkKICAgICAg
ICBhc3NlcnQgYi5jYWxsc1swXVsxXSA9PSB7fSBhbmQgbm90IHBvbGwuUFVCTElTSEVECgoKIyAtLS0tLS0tLS0tLS0tLS0tLS0t
LS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0gcmVuZGVyOiDYqNix2obYs9ioCmRlZiB0ZXN0
X3JlbmRlcl9ub3RlKCk6CiAgICBjID0gTlMoUklDSF9NT0RFPVRydWUsIEJBREdFPVRydWUsIFNUT1JZX0xBQkVMPUZhbHNlLCBU
T1BJQ19UQUdTPUZhbHNlLCBUTERSX01JTl9DSEFSUz0wLCBSSUNIX1RJVExFPSJvZmYiLCBSSUNIX1RHPSJodG1sIiwgUklDSF9C
QUxFPSJtZCIsCiAgICAgICAgICAgUklDSF9RVU9URV9NSU49MCwgUklDSF9TVEFNUD1GYWxzZSwgU0lHTkFUVVJFPSJTSUciKQog
ICAgciA9IHJlbmRlci5mb3JfcG9sbCgi2YXYqtmGINin2K/Yp9mF2YciLCB7ImltcCI6IDUsICJyZXBseV9ub3RlIjogIuKGqe+4
jyDYp9iv2KfZhdmH4oCM24wg2K7YqNixINiz2KfYudiqINux27Q627HbsCJ9LCBjKQogICAgYXNzZXJ0IHJbInBsYWluIl0uaW5k
ZXgoIvCflLQg2YHZiNix24wiKSA8IHJbInBsYWluIl0uaW5kZXgoIuKGqe+4jyDYp9iv2KfZhdmHIikgPCByWyJwbGFpbiJdLmlu
ZGV4KCLZhdiq2YYg2KfYr9in2YXZhyIpCiAgICBhc3NlcnQgIjxpPuKGqe+4jyDYp9iv2KfZhdmH4oCM24wg2K7YqNixINiz2KfY
udiqINux27Q627HbsDwvaT4iIGluIHJbImV4dHJhIl1bInRnX2h0bWwiXSBhbmQgIuKGqe+4jyIgaW4gclsiZXh0cmEiXVsiYmFs
ZV9tZCJdCiAgICBhc3NlcnQgIuKGqe+4jyIgbm90IGluIHJlbmRlci5mb3JfcG9sbCgi2YXYqtmGIiwgeyJpbXAiOiA1fSwgYylb
InBsYWluIl0KCgojIC0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0t
LS0tLSBCYWxlQ2xpZW50CmNsYXNzIFJlc3A6CiAgICBkZWYgX19pbml0X18oc2VsZiwgc3Q9MjAwKTogc2VsZi5zdGF0dXNfY29k
ZSwgc2VsZi5fcCA9IHN0LCB7Im9rIjogVHJ1ZSwgInJlc3VsdCI6IHsibWVzc2FnZV9pZCI6IDl9fQogICAgZGVmIHJhaXNlX2Zv
cl9zdGF0dXMoc2VsZik6CiAgICAgICAgaW1wb3J0IHJlcXVlc3RzCiAgICAgICAgaWYgc2VsZi5zdGF0dXNfY29kZSA+PSA0MDA6
CiAgICAgICAgICAgIGUgPSByZXF1ZXN0cy5IVFRQRXJyb3IoIngiKTsgZS5yZXNwb25zZSA9IHNlbGY7IHJhaXNlIGUKICAgIGRl
ZiBqc29uKHNlbGYpOiByZXR1cm4gc2VsZi5fcAoKCmNsYXNzIFNlc3M6CiAgICBkZWYgX19pbml0X18oc2VsZiwgKnN0KTogc2Vs
Zi5jYWxscywgc2VsZi5zdCA9IFtdLCBsaXN0KHN0KQogICAgZGVmIHBvc3Qoc2VsZiwgdXJsLCBkYXRhPU5vbmUsIGZpbGVzPU5v
bmUsIHRpbWVvdXQ9Tm9uZSk6CiAgICAgICAgc2VsZi5jYWxscy5hcHBlbmQoZGljdChkYXRhIG9yIHt9KSk7IHJldHVybiBSZXNw
KHNlbGYuc3QucG9wKDApIGlmIHNlbGYuc3QgZWxzZSAyMDApCgoKZGVmIF9iYWxlKCpzdCk6CiAgICBjID0gQmFsZUNsaWVudCgi
VCIpOyBjLnNlc3Npb24gPSBTZXNzKCpzdCk7IHJldHVybiBjCgoKZGVmIHRlc3RfYmFsZV9yZXBseV9hbmRfZmFsbGJhY2soKToK
ICAgIGMgPSBfYmFsZSgpCiAgICBjLnNlbmRfdGV4dCgiQGMiLCAidCIsIHN0b3J5PXsiYmFsZSI6IDUsICJyZWYiOiAiciJ9KQog
ICAgYXNzZXJ0IGMuc2Vzc2lvbi5jYWxsc1swXSA9PSB7ImNoYXRfaWQiOiAiQGMiLCAidGV4dCI6ICJ0IiwgInJlcGx5X3RvX21l
c3NhZ2VfaWQiOiA1fQogICAgYyA9IF9iYWxlKCkKICAgIGMuc2VuZF90ZXh0KCJAYyIsICJ0Iiwgc3Rvcnk9eyJyZWYiOiAiciJ9
KSAgICAgICAgICAgICAgICAgICAgICAgICAjINio2K/ZiNmGINi02YbYp9iz2YfigIzbjCDZiNin2YTYrzog2b7bjNin2YUg2LnY
p9iv24wKICAgIGFzc2VydCBjLnNlc3Npb24uY2FsbHNbMF0gPT0geyJjaGF0X2lkIjogIkBjIiwgInRleHQiOiAidCJ9CiAgICBj
ID0gX2JhbGUoNDAwKSAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICMg2YjYp9mE
2K8g2b7Yp9qpINi02K/Zhy/Zhtin2YXYudiq2KjYsTog2YfZhdin2YYg2b7bjNin2YUg2KjYr9mI2YYg2LHbjNm+2YTYp9uMCiAg
ICBjLnNlbmRfdGV4dCgiQGMiLCAidCIsIHN0b3J5PXsiYmFsZSI6IDV9KQogICAgYXNzZXJ0IGMuc2Vzc2lvbi5jYWxscyA9PSBb
eyJjaGF0X2lkIjogIkBjIiwgInRleHQiOiAidCIsICJyZXBseV90b19tZXNzYWdlX2lkIjogNX0sIHsiY2hhdF9pZCI6ICJAYyIs
ICJ0ZXh0IjogInQifV0KICAgIGFzc2VydCBjLl9yaWNoX2JhZCA9PSAwIGFuZCBjLl9yaWNoX29rICAgICAgICAgICAgICAgICAg
ICAgICAgICAgICAgIyDYtNqp2LPYqtmQINix24zZvtmE2KfbjNiMINix2YbYr9ixINi62YbbjCDYsdinINiu2KfZhdmI2LQg2YbZ
hduM4oCM2qnZhtivCiAgICBjID0gX2JhbGUoNTA0KSAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAg
ICAgICAgICAgICMg2KrYrdmI24zZhCDZhtin2YXYtNiu2LU6INmH2LHar9iyINiv2YjYqNin2LHZhyDZgdix2LPYqtin2K/ZhyDZ
htmF24zigIzYtNmI2K8KICAgIHRyeToKICAgICAgICBjLnNlbmRfdGV4dCgiQGMiLCAidCIsIHN0b3J5PXsiYmFsZSI6IDV9KTsg
YXNzZXJ0IEZhbHNlCiAgICBleGNlcHQgQmFsZUVycm9yIGFzIGV4YzoKICAgICAgICBhc3NlcnQgZXhjLmRlbGl2ZXJlZCBpcyBO
b25lIGFuZCBsZW4oYy5zZXNzaW9uLmNhbGxzKSA9PSAxCgoKZGVmIHRlc3RfYmFsZV9yZXBseV93aXRoX3JpY2hfYW5kX2xvbmdf
dGV4dCgpOgogICAgYyA9IF9iYWxlKCkKICAgIGMuc2VuZF90ZXh0KCJAYyIsICJwbGFpbiIsIHJpY2g9eyJiYWxlX21kIjogIipt
ZCoifSwgc3Rvcnk9eyJiYWxlIjogNX0pCiAgICBkID0gYy5zZXNzaW9uLmNhbGxzWzBdCiAgICBhc3NlcnQgZFsidGV4dCJdID09
ICIqbWQqIiBhbmQgZFsicmVwbHlfdG9fbWVzc2FnZV9pZCJdID09IDUgYW5kIGRbInBhcnNlX21vZGUiXSA9PSAiTWFya2Rvd24i
CiAgICBjID0gX2JhbGUoKQogICAgYy5zZW5kX3RleHQoIkBjIiwgIngiICogNTAwMCwgc3Rvcnk9eyJiYWxlIjogNX0pICAgICAg
ICAgICAgICAgICAgICAjINmF2KrZhiDYqNmE2YbYrzog2LHbjNm+2YTYp9uMINmB2YLYtyDYsdmI24wg2KraqdmH4oCM24wg2KfZ
iNmECiAgICBhc3NlcnQgInJlcGx5X3RvX21lc3NhZ2VfaWQiIGluIGMuc2Vzc2lvbi5jYWxsc1swXSBhbmQgInJlcGx5X3RvX21l
c3NhZ2VfaWQiIG5vdCBpbiBjLnNlc3Npb24uY2FsbHNbMV0KCgojIC0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0t
LS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLSDYqtmE2q/Ysdin2YUKZGVmIHRlc3RfdGVsZWdyYW1ib3RfcmVwbHlfcGF5
bG9hZCgpOgogICAgY2xhc3MgUzoKICAgICAgICBkZWYgX19pbml0X18oc2VsZik6IHNlbGYuY2FsbHMgPSBbXQogICAgICAgIGRl
ZiBwb3N0KHNlbGYsIHVybCwgZGF0YT1Ob25lLCBmaWxlcz1Ob25lLCB0aW1lb3V0PU5vbmUpOiBzZWxmLmNhbGxzLmFwcGVuZChk
aWN0KGRhdGEpKTsgcmV0dXJuIFJlc3AoKQogICAgcyA9IFMoKTsgYm90ID0gdGcuVGVsZWdyYW1Cb3QoIlQiLCBzZXNzaW9uPXMp
CiAgICBib3Quc2VuZF90ZXh0KCJAYyIsICJ4IikKICAgIGJvdC5zZW5kX3RleHQoIkBjIiwgInkiLCByZXBseV90bz00NCkKICAg
IGFzc2VydCAicmVwbHlfdG9fbWVzc2FnZV9pZCIgbm90IGluIHMuY2FsbHNbMF0KICAgIGFzc2VydCBzLmNhbGxzWzFdWyJyZXBs
eV90b19tZXNzYWdlX2lkIl0gPT0gNDQgYW5kIHMuY2FsbHNbMV1bImFsbG93X3NlbmRpbmdfd2l0aG91dF9yZXBseSJdID09ICJ0
cnVlIgoKCmNsYXNzIFN0OgogICAgZGVmIF9faW5pdF9fKHNlbGYpOiBzZWxmLmRhdGEsIHNlbGYuZGlydHkgPSB7fSwgRmFsc2UK
CgpjbGFzcyBCb3Q6CiAgICBkZWYgX19pbml0X18oc2VsZik6IHNlbGYuY2FsbHMsIHNlbGYubiA9IFtdLCA1MDAKICAgIGRlZiBz
ZW5kX3RleHQoc2VsZiwgY2hhdCwgdGV4dCwgbWFya3VwPU5vbmUsIHBhcnNlX21vZGU9Tm9uZSwgcmVwbHlfdG89Tm9uZSk6CiAg
ICAgICAgc2VsZi5uICs9IDE7IHNlbGYuY2FsbHMuYXBwZW5kKCh0ZXh0LCByZXBseV90bykpOyByZXR1cm4geyJtZXNzYWdlX2lk
Ijogc2VsZi5ufQoKCmNsYXNzIE9sZEJvdDoKICAgIGRlZiBfX2luaXRfXyhzZWxmKTogc2VsZi5jYWxscyA9IFtdCiAgICBkZWYg
c2VuZF90ZXh0KHNlbGYsIGNoYXQsIHRleHQsIG1hcmt1cD1Ob25lKToKICAgICAgICBzZWxmLmNhbGxzLmFwcGVuZCh0ZXh0KTsg
cmV0dXJuIHsibWVzc2FnZV9pZCI6IDF9CgoKZGVmIHRlc3RfbGFuZV90aHJlYWRzX2J5X3JlZigpOgogICAgYiA9IEJvdCgpOyBs
ID0gdGcuVGVsZWdyYW1MYW5lKGIsICJAYyIsIFN0KCkpCiAgICBsLnN1Ym1pdF90ZXh0KCLYp9mI2YQiLCByZWY9IkEiKQogICAg
bC5zdWJtaXRfdGV4dCgi2KfYr9in2YXZhyIsIHJlZj0iQiIsIHJlcGx5X3JlZj0iQSIpCiAgICBsLnN1Ym1pdF90ZXh0KCLYqNuM
4oCM2YjYp9mE2K8iLCByZWY9IkMiLCByZXBseV9yZWY9IlpaWiIpICAgICAgICAgICAgICAgICAgIyDZiNin2YTYryDZhtin2LTZ
htin2K7YqtmHICjZhdir2YTYp9mLINmC2KjZhCDYp9iyINix24zYs9iq2KfYsdiqKTog2b7bjNin2YUg2LnYp9iv24wKICAgIGZv
ciBfIGluIHJhbmdlKDMpOgogICAgICAgIGl0ZW0gPSBsLl9oZWFkKCk7IGFzc2VydCBsLl9zZW5kKGl0ZW0pIGlzIE5vbmU7IGwu
X25vdGVfcmVmKGl0ZW0pOyBsLl9maW5pc2goaXRlbSkKICAgIGFzc2VydCBiLmNhbGxzID09IFsoItin2YjZhCIsIE5vbmUpLCAo
Itin2K/Yp9mF2YciLCA1MDEpLCAoItio24zigIzZiNin2YTYryIsIE5vbmUpXQoKCmRlZiB0ZXN0X2xhbmVfb2xkX2JvdF91bmFm
ZmVjdGVkX3dpdGhvdXRfcmVwbHkoKToKICAgIGIgPSBPbGRCb3QoKTsgbCA9IHRnLlRlbGVncmFtTGFuZShiLCAiQGMiLCBTdCgp
KQogICAgbC5zdWJtaXRfdGV4dCgi2YXYqtmGIiwgcmVmPSJBIikgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAg
ICAjIHJlZiDZh9iz2Kog2YjZhNuMIHJlcGx5X3JlZiDZhtmHOiDYp9mF2LbYp9uMINmC2K/bjNmF24wg2qnYp9mB24wg2KfYs9iq
CiAgICBhc3NlcnQgbC5fc2VuZChsLl9oZWFkKCkpIGlzIE5vbmUgYW5kIGIuY2FsbHMgPT0gWyLZhdiq2YYiXQoKCmNsYXNzIFJl
YWxCYWxlOgogICAgZGVmIF9faW5pdF9fKHNlbGYpOiBzZWxmLmNhbGxzID0gW10KICAgIGRlZiBzZW5kX3RleHQoc2VsZiwgY2hh
dCwgdGV4dCwgKiprdyk6IHNlbGYuY2FsbHMuYXBwZW5kKGt3KTsgcmV0dXJuIHsibWVzc2FnZV9pZCI6IDF9CiAgICBkZWYgc2Vu
ZF9tZWRpYShzZWxmLCBjaGF0LCBwYXRoLCBjYXAsIGtpbmQsICoqa3cpOiBzZWxmLmNhbGxzLmFwcGVuZChrdyk7IHJldHVybiB7
Im1lc3NhZ2VfaWQiOiAxfQoKCmNsYXNzIExhbmU6CiAgICBkZWYgX19pbml0X18oc2VsZik6IHNlbGYuY2FsbHMsIHNlbGYuY291
bnRlcnMgPSBbXSwgX19pbXBvcnRfXygiY29sbGVjdGlvbnMiKS5Db3VudGVyKCkKICAgIGRlZiBzdWJtaXRfdGV4dChzZWxmLCAq
YSwgKiprdyk6IHNlbGYuY2FsbHMuYXBwZW5kKChhLCBrdykpCiAgICBkZWYgc3VibWl0X21lZGlhKHNlbGYsICphLCAqKmt3KTog
c2VsZi5jYWxscy5hcHBlbmQoKGEsIGt3KSkKCgpkZWYgdGVzdF9mYW5vdXRfc3BsaXRzX3N0b3J5KCk6CiAgICByZWFsLCBsbiA9
IFJlYWxCYWxlKCksIExhbmUoKQogICAgZmIgPSB0Zy5GYW5vdXRCYWxlKHJlYWwsIGxuLCAiQG1haW4iKQogICAgZmIuc2VuZF90
ZXh0KCJAbWFpbiIsICJ0Iiwgc3Rvcnk9eyJyZWYiOiAiQiIsICJiYWxlIjogOSwgInRnX3JlZiI6ICJBIn0pCiAgICBhc3NlcnQg
bG4uY2FsbHNbMF1bMV0gPT0geyJyZWYiOiAiQiIsICJyZXBseV9yZWYiOiAiQSJ9IGFuZCByZWFsLmNhbGxzWzBdID09IHsic3Rv
cnkiOiB7ImJhbGUiOiA5fX0KICAgIGZiLnNlbmRfdGV4dCgiQG1haW4iLCAidCIsIHN0b3J5PXsicmVmIjogIkMifSkgICAgICAg
ICAgICAgICAgICAgICAgIyDZiNin2YTYryDZhtiv2KfYsdivOiDYqNmHINio2YTZhyBzdG9yeSDZhtmF24zigIzYsdiz2K8KICAg
IGFzc2VydCBsbi5jYWxsc1sxXVsxXSA9PSB7InJlZiI6ICJDIn0gYW5kIHJlYWwuY2FsbHNbMV0gPT0ge30KICAgIGZiLnNlbmRf
dGV4dCgiQG1haW4iLCAidCIpICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgIyDYqNiv2YjZhiBzdG9y
eTog2K/ZgtuM2YLYp9mLINmF2KvZhCDZgtio2YQKICAgIGFzc2VydCBsbi5jYWxsc1syXSA9PSAoKCJ0IiwpLCB7fSkgYW5kIHJl
YWwuY2FsbHNbMl0gPT0ge30KICAgIGZiLnNlbmRfbWVkaWEoIkBtYWluIiwgIi9wIiwgImNhcCIsICJwaG90byIsIHN0b3J5PXsi
cmVmIjogIkQiLCAiYmFsZSI6IDN9LCB0Z190b3BpYz0id29ybGQiKQogICAgYXNzZXJ0IGxuLmNhbGxzWzNdWzFdID09IHsidG9w
aWMiOiAid29ybGQiLCAicmVmIjogIkQifSBhbmQgcmVhbC5jYWxsc1szXSA9PSB7InN0b3J5IjogeyJiYWxlIjogM319CgoKaWYg
X19uYW1lX18gPT0gIl9fbWFpbl9fIjoKICAgIG4gPSAwCiAgICBmb3IgbmFtZSwgZm4gaW4gc29ydGVkKGdsb2JhbHMoKS5pdGVt
cygpKToKICAgICAgICBpZiBuYW1lLnN0YXJ0c3dpdGgoInRlc3RfIikgYW5kIGNhbGxhYmxlKGZuKToKICAgICAgICAgICAgZm4o
KTsgbiArPSAxCiAgICBwcmludChmIntufSB0ZXN0cyBwYXNzZWQiKQo=
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    root = os.path.abspath(a.root)
    out, problems = {}, []
    for rel, edits in (("poll.py", POLL), ("bale_client.py", BALE), ("telegram_out.py", TG), ("render.py", RENDER)):
        path = os.path.join(root, rel)
        if not os.path.isfile(path):
            problems.append(f"{rel}: فایل پیدا نشد (پچ rich-render اعمال شده؟)"); continue
        src = open(path, encoding="utf-8").read()
        if MARK in src:
            print(f"= {rel}: قبلاً پچ شده؛ رد شد"); continue
        if "# rich-render:v1" not in src and rel != "render.py":
            problems.append(f"{rel}: پچ rich-render (v1) روی آن اعمال نشده")
            continue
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
    dst = os.path.join(root, "tests", "test_story_thread.py")
    if not os.path.exists(dst):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        open(dst, "wb").write(base64.b64decode(TEST_B64))
        print("  added   tests/test_story_thread.py")
    print("\nبعدش: pytest -q ؛ و Variable «STORY_REPLY=on» را در workflow بگذار (مثل RICH_MODE).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
