import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import digest
import pulse


class FakeState:
    def __init__(self):
        self.data = {"alerts": {}}
        self.dirty = False
        self.saved = 0

    def save(self):
        self.saved += 1
        self.dirty = False


class FakeReal:
    def __init__(self, mid=77, fail_edit=False, fail_send=None):
        self.calls, self.mid, self.fail_edit, self.fail_send = [], mid, fail_edit, fail_send

    def send_text(self, chat, text, silent=False):
        self.calls.append(("send", chat, silent))
        if self.fail_send:
            raise self.fail_send
        return {"message_id": self.mid}

    def _post(self, method, data=None, files=None):
        self.calls.append((method, data))
        if method == "editMessageText" and self.fail_edit:
            raise RuntimeError("Bale HTTP 400 on editMessageText")
        return True


def _store(now, specs):
    st = digest.Digest()
    for age_min, imp, topic, s in specs:
        st.items.append({"t": now - age_min * 60, "imp": imp, "topic": topic, "sum": s})
    return st


NOW = datetime(2026, 12, 18, 10, 20, tzinfo=timezone.utc).timestamp()      # ۱۳:۵۰ تهران


def test_weight_and_sparkline():
    assert pulse.weight(5) == 6 and pulse.weight(4) == 3 and pulse.weight(None) == 1 and pulse.weight(True) == 1 and pulse.weight(1) == 0
    assert pulse.sparkline([0, 0, 0]) == "▁▁▁"
    s = pulse.sparkline([0, 3, 10])
    assert len(s) == 3 and s[0] == "▁" and s[2] == "█" and s[1] not in "▁█"


def test_heartbeat_merges_and_prunes():
    alerts = {}
    h = int(NOW // 3600)
    alerts[f"pulse_hb:{h - 1}"] = 9                       # از اجرای قبلی
    alerts[f"pulse_hb:{h - 100}"] = 5                     # قدیمی
    items = [{"t": NOW - 60, "imp": 5}, {"t": NOW - 120, "imp": 4}]
    hb, changed = pulse.heartbeat(alerts, items, NOW, 12)
    assert changed and len(hb) == 12
    assert hb[-1] == 9 and hb[-2] == 9                    # امتیاز ماندگار با max حفظ شد
    assert f"pulse_hb:{h - 100}" not in alerts
    hb2, changed2 = pulse.heartbeat(alerts, items, NOW, 12)
    assert hb2 == hb and not changed2


def test_build_content():
    st = _store(NOW, [(5, 5, "economy", "دلار رکورد زد"), (10, 4, "economy", "بانک مرکزی بیانیه داد"), (20, 4, "sports", "تیم ملی برد"), (30, 3, "", "خبر کم‌اهمیت")])
    local = pulse.pres.tehran_now(datetime.fromtimestamp(NOW, timezone.utc))
    text, h = pulse.build(st.pick(NOW, 4, 10), st.items, "▁▃█", 12, local, [9, 15, 21], "SIG")
    assert "🌍 نبض جهان" in text and "🔴 دلار رکورد زد" in text and "🟠 بانک مرکزی بیانیه داد" in text
    assert "خبر کم‌اهمیت" not in text
    assert "#اقتصاد (۲ خبر)" in text and "ساعت ۱۵:۰۰" in text and "۱۳:۵۰" in text and text.endswith("SIG")
    assert "۱۲ ساعت" in text


def test_build_quiet_and_next_day_digest():
    local = pulse.pres.tehran_now(datetime(2026, 12, 18, 19, 0, tzinfo=timezone.utc))      # ۲۲:۳۰ تهران
    text, _ = pulse.build([], [], "▁▁", 12, local, [9, 15, 21])
    assert "فعلاً خبر فوری" in text and "ساعت ۰۹:۰۰" in text


def test_plan_off_or_empty():
    assert pulse.Pulse(enabled=False).plan(FakeState(), _store(NOW, [(1, 5, "", "x")]), dest="@c", now=NOW) is None
    assert pulse.Pulse(enabled=True).plan(FakeState(), _store(NOW, []), dest="@c", now=NOW) is None
    assert pulse.Pulse(enabled=True).plan(FakeState(), _store(NOW, [(1, 5, "", "x")]), dest="", now=NOW) is None


def test_create_then_edit_cycle():
    p, stt, real = pulse.Pulse(enabled=True, interval=180), FakeState(), FakeReal(mid=77)
    store = _store(NOW, [(5, 5, "economy", "خبر یک")])
    plan = p.plan(stt, store, signature="S", dest="@chan", now=NOW)
    assert plan["mid"] == 0
    res = p.execute(real, plan)
    assert res["ok"] and res["mid"] == 77 and res["pinned"] and real.calls[0] == ("send", "@chan", True)
    p.apply(stt, plan, res, now=NOW)
    assert stt.data["alerts"]["pulse_mid"] == 77 and stt.saved == 1 and p.stats["created"] == 1 and p.stats["pinned"] == 1
    assert p.plan(stt, store, dest="@chan", now=NOW + 100) is None                      # زود است
    store.items.append({"t": NOW + 150, "imp": 4, "topic": "", "sum": "خبر دو"})
    plan2 = p.plan(stt, store, signature="S", dest="@chan", now=NOW + 200)
    assert plan2["mid"] == 77
    res2 = p.execute(real, plan2)
    assert res2["ok"] and real.calls[-1][0] == "editMessageText" and real.calls[-1][1]["message_id"] == 77
    p.apply(stt, plan2, res2, now=NOW + 200)
    assert p.stats["edits"] == 1
    assert p.plan(stt, store, signature="S", dest="@chan", now=NOW + 400) is None        # محتوا همان است و هنوز نیم‌ساعت نشده
    assert p.plan(stt, store, signature="S", dest="@chan", now=NOW + 400 + pulse.REFRESH_S) is not None


def test_dest_change_creates_new_message():
    p, stt = pulse.Pulse(enabled=True), FakeState()
    stt.data["alerts"].update({"pulse_mid": 5, "pulse_dest": pulse._dest_id("@old"), "pulse_ts": NOW - 9999, "pulse_created": NOW - 9999999})
    plan = p.plan(stt, _store(NOW, [(1, 5, "", "x")]), dest="@new", now=NOW)
    assert plan["mid"] == 0


def test_edit_failures_reset_then_create_cooldown():
    p, stt, real = pulse.Pulse(enabled=True, interval=60), FakeState(), FakeReal(fail_edit=True)
    stt.data["alerts"].update({"pulse_mid": 5, "pulse_dest": pulse._dest_id("@c"), "pulse_ts": NOW - 5000, "pulse_created": NOW - 100})
    store, t = _store(NOW, [(1, 5, "", "x")]), NOW
    for _ in range(3):
        plan = p.plan(stt, store, dest="@c", now=t)
        assert plan and plan["mid"] == 5
        p.apply(stt, plan, p.execute(real, plan), now=t)
        t += 61
    assert stt.data["alerts"]["pulse_mid"] == 0 and p.stats["errors"] == 3
    assert p.plan(stt, store, dest="@c", now=t) is None                                  # سقف ساخت پیام: بلافاصله پیام تازه نمی‌سازد
    assert p.plan(stt, store, dest="@c", now=NOW - 100 + pulse.CREATE_COOLDOWN_S + 1) is not None


def test_create_failure_backoff_and_ambiguous_cooldown():
    p, stt = pulse.Pulse(enabled=True), FakeState()
    store = _store(NOW, [(1, 5, "", "x")])
    plan = p.plan(stt, store, dest="@c", now=NOW)
    e = RuntimeError("Bale HTTP 403 on sendMessage"); e.delivered = False
    res = p.execute(FakeReal(fail_send=e), plan)
    assert not res["ok"] and res["sent"] is False
    p.apply(stt, plan, res, now=NOW)
    assert "pulse_created" not in stt.data["alerts"] and p.plan(stt, store, dest="@c", now=NOW + 10) is None
    assert p.plan(stt, store, dest="@c", now=NOW + 301) is not None
    amb = RuntimeError("timeout"); amb.delivered = None
    res = p.execute(FakeReal(fail_send=amb), plan)
    assert res["sent"] is True
    p.apply(stt, plan, res, now=NOW + 400)
    assert p.plan(stt, store, dest="@c", now=NOW + 1000) is None                          # تحویل نامشخص ⇒ تا ۶ ساعت پیام تازه نمی‌سازد


def test_pin_failure_is_harmless():
    class NoPin(FakeReal):
        def _post(self, method, data=None, files=None):
            if method == "pinChatMessage":
                raise RuntimeError("no rights")
            return super()._post(method, data, files)
    p = pulse.Pulse(enabled=True)
    plan = p.plan(FakeState(), _store(NOW, [(1, 5, "", "x")]), dest="@c", now=NOW)
    res = p.execute(NoPin(), plan)
    assert res["ok"] and not res["pinned"]
