"""شبیه‌ساز نرمال‌سازی حجم: جریان مصنوعی با آمار واقعی ربات (از شاخه‌ی state) و مقایسه‌ی سیاست‌ها.
اجرا:  python3 tools/sim_volume.py [روز=30] [هدف=6]

نکته‌ی صادقانه: این شبیه‌ساز «ویژگی‌های کنترلی» را می‌سنجد (نرخ، اوج، عبورِ فوری‌ها، تنوع منبع)؛ کیفیتِ تحریریه را
نمی‌سنجد (برچسب انسانی ندارد). کیفیت را با NORM_MODE=shadow روی جریان واقعی ببین.
"""
import os
import random
import statistics as st
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import volume

# پروفایل ساعتیِ واقعی (ارسال‌های ۲۴ ساعت اخیر؛ ساعت محلی ۰..۲۳). سقف قدیمی هرگز فعال نبود، پس این همان جریان نامزدهاست.
HOURLY = [14, 12, 7, 3, 1, 1, 0, 1, 4, 5, 6, 14, 7, 13, 15, 15, 13, 12, 11, 9, 14, 16, 10, 11]
# سهم منبع‌ها (۲۲ منبع فعال؛ بزرگ‌ترین ۲۹٪)
SRC = [29, 10, 9, 7, 7, 6, 5, 4] + [1.9] * 14
P5 = 0.124                                          # سهم اهمیت ۵ میان عبورکرده‌ها (۷۶۶ از ۶۱۷۶)


def gen(days, seed, flood_at=None):
    rnd = random.Random(seed)
    out, story_n = [], 0
    for d in range(days):
        for h in range(24):
            n = max(0, int(rnd.gauss(HOURLY[h], max(1.0, HOURLY[h] ** 0.5))))
            if flood_at == (d, h):
                n = 70                               # موج خبر فوری: ۷۰ پیام در یک ساعت
            for _ in range(n):
                t = (d * 24 + h) * 3600 + rnd.random() * 3600
                if flood_at == (d, h):
                    t = (d * 24 + h) * 3600 + rnd.random() * 1200
                imp = 5 if rnd.random() < (0.30 if flood_at == (d, h) else P5) else 4
                story_n = story_n + 1 if rnd.random() < 0.35 else 0
                nov = max(0.0, min(1.0, rnd.betavariate(2, 2) - 0.07 * min(story_n, 4)))
                fu = rnd.choice(["development", "commentary", "repeat", ""]) if story_n else ""
                src = f"s{rnd.choices(range(len(SRC)), weights=SRC)[0]}"
                out.append(dict(t=t, imp=imp, nov=nov, n=story_n, fu=fu, src=src, key=f"{src}:{len(out)}"))
    out.sort(key=lambda m: m["t"])
    return out


def legacy(stream, cap):
    sent, ts = [], []
    for m in stream:
        recent = sum(1 for t in ts[-80:] if m["t"] - t < 3600)
        if cap and (recent >= 2 * cap or (recent >= cap and m["imp"] != 5)):
            continue
        ts.append(m["t"]); sent.append(m)
    return sent, 0


def aqg(stream, target, cap=20):
    nz = volume.Normalizer(target=target)
    ts, sent, held = [], [], []
    for m in stream:
        s = nz.score(m["imp"], m["nov"], m["n"], m["fu"], m["src"], m["key"], m["t"])
        reason, _ = nz.decide(m["imp"], s, m["src"], m["t"], ts, m["fu"])
        if reason is None:                           # پشتیبان: سقف سخت قدیمی
            recent = sum(1 for t in ts[-80:] if m["t"] - t < 3600)
            if cap and (recent >= 2 * cap or (recent >= cap and m["imp"] != 5)):
                reason = "rate_cap"
        if reason:
            held.append((m["t"], s, m["imp"])); continue
        ts.append(m["t"]); sent.append(m)
    # مرور فشرده (همان قاعده‌ی poll.held_tick): هر ۳ ساعت اگر ≥۳ مورد؛ اگر خبر فوری در صف باشد، ≥۱۰ دقیقه پس از مرور قبلی
    digests, last = 0, None
    buf = []
    for t, s, imp in held:
        buf.append((t, s, imp))
        gap = None if last is None else t - last
        urgent = any(i == 5 for _t, _s, i in buf)
        if (urgent and (gap is None or gap >= 600)) or ((gap is None or gap >= 3 * 3600) and len(buf) >= 3):
            digests += 1; last = t; buf = []
    return sent, digests


def report(name, stream, sent, digests, days):
    byh = {}
    for m in sent:
        byh[int(m["t"] // 3600)] = byh.get(int(m["t"] // 3600), 0) + 1
    hrs = list(byh.values()) or [0]
    b10 = {}
    for m in sent:
        b10[int(m["t"] // 600)] = b10.get(int(m["t"] // 600), 0) + 1
    i5 = [m for m in stream if m["imp"] == 5]
    s5 = [m for m in sent if m["imp"] == 5]
    nov_all = st.mean(m["nov"] for m in stream)
    nov_sent = st.mean(m["nov"] for m in sent) if sent else 0
    top = max((sum(1 for m in sent if m["src"] == f"s{i}") for i in range(len(SRC))), default=0) / max(1, len(sent))
    print(f"{name:<22} پیام/روز={(len(sent)+digests)/days:6.1f}  (+مرور={digests/days:4.1f})  اوج‌ساعتی={max(hrs):3d}  p95ساعتی={sorted(hrs)[int(.95*len(hrs))-1]:3d}  "
          f"اوج۱۰دقیقه={max(b10.values()) if b10 else 0:2d}  فوری‌های‌رسیده={len(s5)/max(1,len(i5)):5.1%}  تازگی={nov_sent:.2f}(پایه {nov_all:.2f})  بزرگ‌ترین‌منبع={top:4.0%}")


def main():
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    target = float(sys.argv[2]) if len(sys.argv) > 2 else 6.0
    print(f"=== جریان عادی، {days} روز، هدف={target}/ساعت (≈{target*24:.0f}/روز) ===")
    rows = []
    for seed in (1, 2, 3):
        stream = gen(days, seed)
        rows.append(stream)
    stream = rows[0]
    print(f"ورودی (نامزدها): {len(stream)/days:.1f}/روز")
    for nm, fn in (("فعلی (سقف ۲۰)", lambda s: legacy(s, 20)), (f"فعلی با سقف {int(target)}", lambda s: legacy(s, int(target))), (f"AQG هدف {target:g}", lambda s: aqg(s, target))):
        sent, dg = fn(stream)
        report(nm, stream, sent, dg, days)
    print("\n— همان مقایسه در «حجم برابر» (AQG با هدف‌های مختلف):")
    for tg in (4, 5, 6, 8):
        sent, dg = aqg(stream, tg)
        report(f"AQG هدف {tg}", stream, sent, dg, days)
    print("\n— پایداری میان ۳ بذر (AQG): پیام/روز =", ", ".join(f"{(len(aqg(r, target)[0]))/days:.1f}" for r in rows))
    print(f"\n=== موج فوری: ۷۰ پیام در ۲۰ دقیقه (۳۰٪ فوری) روز ۱۰ ساعت ۱۴ ===")
    fl = gen(days, 7, flood_at=(10, 14))
    t0, t1 = (10 * 24 + 14) * 3600, (10 * 24 + 15) * 3600
    for nm, fn in (("فعلی (سقف ۲۰)", lambda s: legacy(s, 20)), (f"AQG هدف {target:g}", lambda s: aqg(s, target))):
        sent, dg = fn(fl)
        w = [m for m in sent if t0 <= m["t"] < t1]
        inc = [m for m in fl if t0 <= m["t"] < t1]
        u_in = [m for m in inc if m["imp"] == 5]
        u_out = [m for m in w if m["imp"] == 5]
        print(f"{nm:<22} در ساعت موج: ورودی={len(inc)}  ارسال={len(w)}  فوری‌های‌رسیده={len(u_out)}/{len(u_in)}")


if __name__ == "__main__":
    main()
