#!/usr/bin/env python3
"""تست واقعیِ مدل‌های NVIDIA برای همین ربات (با کلید خودت، روی گوشی/Codespace).

هر مدل «همان پرامپتِ تحلیل‌گر ربات» را روی سه نمونه اجرا می‌کند: خبر واقعی، تبلیغ، خبر تکراری؛ و می‌سنجد:
JSON معتبر؟ پاسخ درست؟ تأخیر؟ در پایان خطِ آماده‌ی NVIDIA_MODELS را می‌دهد (فقط مدل‌های سالم و سریع).

  export NVIDIA_API_KEY=...        # کلید را فقط در همان ترمینال بگذار، نه در فایل و نه در چت
  python3 tools/nvidia_probe.py                # همه‌ی مدل‌های چتِ لیست‌شده
  python3 tools/nvidia_probe.py a/x b/y        # فقط همین مدل‌ها
سرعت درخواست‌ها زیر سقف (حدود ۲۷ در دقیقه) نگه داشته می‌شود.
"""
import csv
import os
import statistics
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import ai as A  # noqa: E402
from state import State  # noqa: E402

NEWS = "حمله پهپادی به یک پایگاه نظامی در جنوب عراق؛ سه نفر کشته و پنج نفر زخمی شدند"
CASES = [
    ("news", NEWS, [], lambda r: not r["banned"] and not r["ad"] and r["newsworthy"] and r["importance"] >= 4),
    ("ad", "🔥 فرصت محدود! پکیج آموزش ترید رایگان؛ همین الان از لینک زیر ثبت نام کنید و هدیه بگیرید 🎁", [],
     lambda r: r["ad"] or not r["newsworthy"] or r["importance"] <= 2),
    ("dup", "پهپاد به یک پایگاه نظامی در جنوب عراق حمله کرد؛ سه نفر کشته شدند", [NEWS],
     lambda r: r["same_event_as"] > 0 and not r["adds_new_info"]),
]
PACE = 2.2           # ثانیه بین درخواست‌ها
MAX_OK_LATENCY = 8.0


def run(models, key, pace=PACE, out_csv="nvidia_probe_report.csv", log=print):
    st = State(tempfile.mkdtemp() + "/s.json")
    budget = A._NvBudget(38)
    rows = []
    for m in models:
        p = A.Nvidia(key, model=m, budget=budget)
        st.data.setdefault("ai", {})[p.name] = 0
        p.ok = True
        score, lats, errs = 0, [], 0
        for _, text, olds, check in CASES:
            t0 = time.perf_counter()
            res = p.analyze(text, olds, ["x"], st)
            dt = time.perf_counter() - t0
            if res is None:
                errs += 1
            else:
                lats.append(dt)
                score += bool(check(res))
            time.sleep(pace)
        med = round(statistics.median(lats), 2) if lats else None
        rows.append({"model": m, "score": score, "valid_json": len(CASES) - errs, "median_s": med})
        log(f"{m:55s} correct={score}/3 valid={len(CASES) - errs}/3 median={med}s")
    rows.sort(key=lambda r: (-r["score"], r["median_s"] if r["median_s"] is not None else 99))
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["model", "score", "valid_json", "median_s"])
        w.writeheader()
        w.writerows(rows)
    good = [r["model"] for r in rows if r["score"] == 3 and r["valid_json"] == 3 and r["median_s"] is not None and r["median_s"] <= MAX_OK_LATENCY]
    if len(good) < 2:                                        # اگر کم بود، سخت‌گیری را کم کن
        good = [r["model"] for r in rows if r["score"] >= 2 and r["valid_json"] >= 2 and r["median_s"] is not None and r["median_s"] <= MAX_OK_LATENCY]
    return rows, good


def main(argv):
    key = os.environ.get("NVIDIA_API_KEY", "").strip()
    if not key:
        print("اول کلید را بگذار: export NVIDIA_API_KEY=...")
        return 2
    models = argv[1:]
    if not models:
        os.environ["NVIDIA_MODELS_MAX"] = "200"
        models = A.Nvidia(key).discover()
        print(f"{len(models)} مدلِ چت پیدا شد؛ هرکدام ۳ درخواست (حدود {len(models) * 3 * PACE / 60:.0f} دقیقه)...")
    rows, good = run(models, key)
    print("\nگزارش: nvidia_probe_report.csv")
    print("\n✅ این را به‌عنوان Variable با نام NVIDIA_MODELS در GitHub بگذار (هر مدل در یک خط یا با کاما):\n")
    print("\n".join(good) if good else "(هیچ مدلی از آزمون نگذشت؛ خروجی بالا را برای من بفرست)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
