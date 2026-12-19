"""نرمال‌سازی تعداد پیام (Adaptive Quantile Gate).

مسئله: خروجی کانال بیشتر از ظرفیت توجه خواننده است. سقف ثابتِ ساعتی (MAX_PER_HOUR) سه ضعف دارد:
  ۱) اولین‌آمده اولویت دارد، نه مهم‌ترین؛  ۲) اگر عدد بالا باشد اصلاً فعال نمی‌شود؛  ۳) همه‌ی «۴»ها با هم برابرند
  (در داده‌ی واقعی ≈۸۸٪ پیام‌های عبورکرده از فیلتر اهمیت دقیقاً «۴» هستند) پس رتبه‌بندی ممکن نیست.

راه‌حل: سه لایه، همه بدون تماس اضافه به AI و بدون I/O (منطق خالص و قابل‌تست):

  لایه ۱ — امتیاز پیوسته (score): s = اهمیت + تعدیل کوچک (|تعدیل| < ۰٫۵) از «تازگی نسبت به ارسال‌شده‌ها»،
           «اندازه‌ی ماجرا»، «نوع ادامه‌ی ماجرا» و «غلبه‌ی منبع». چون تعدیل < ۰٫۵ است، هرگز پیامی با اهمیت کمتر
           از پیامی با اهمیت بیشتر جلو نمی‌افتد؛ فقط درون یک رده (مثلاً بین «۴»ها) ترتیب می‌دهد.
  لایه ۲ — دروازه‌ی چندکی (نرخ بلندمدت): نرخ ورودی λ را با میانگین وزنیِ نمایی (نیمه‌عمر ۱٫۵ ساعت) از خودِ جریان
           نامزدها تخمین می‌زند و فقط بخش q = هدف/λ از بالای توزیع امتیاز را می‌پذیرد. ورودی کم ⇒ q=۱ (همه می‌روند)؛
           ورودی زیاد ⇒ آستانه خودکار بالا می‌رود. چون λ از «نامزدها» (نه پذیرفته‌شده‌ها) تخمین زده می‌شود، حلقه‌ی بازخورد
           ناپایدار نیست.
  لایه ۳ — سطل توکن (کوتاه‌مدت): ظرفیت burst و نرخ پرشدنِ کمی بیشتر از هدف؛ پشت‌سرهم‌های ناگهانی را صاف می‌کند.
           فوری‌ها (اهمیت ۵ با واقعیتِ تازه) از لایه‌ی ۲ معافند و می‌توانند تا `debt` (پیش‌فرض ۲×burst) توکن قرض بگیرند؛
           اگر باز هم سطل خالی بود، خبر گم نمی‌شود: به مرورِ فشرده می‌رود که برای فوری‌ها ظرف ~۱۰ دقیقه ارسال می‌شود؛
           سقف سخت قدیمی (rate_limit_reason) همچنان پشتیبان است.

پیامِ ردشده حذف نمی‌شود: خلاصه‌اش به «مرورِ فشرده» می‌رود (poll.held_tick) تا تعداد پیام کم شود نه اطلاعات.
سطل توکن از SENT_TS (که از قبل بین اجراها ذخیره می‌شود) بازسازی می‌شود؛ فقط امتیاز نامزدها لازم است ذخیره شود (dump/load).
"""
import hashlib
import math
from collections import deque

LN2 = math.log(2)
_FU = {"development": 0.30, "commentary": -0.30, "repeat": -0.60}   # نوعِ ادامه‌ی ماجرا (قضاوت تحلیل‌گر)
_MAX_ADJ = 0.49                                                      # < ۰٫۵: هیچ تعدیلی رده‌ی اهمیت را عوض نمی‌کند


def _clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def bucket_level(sent_ts, now, burst, per_hour):
    """سطح سطل توکن با بازپخشِ زمان‌های ارسال. فرض: پیش از اولین ارسال سطل پر بوده. می‌تواند منفی شود (قرضِ فوری‌ها)."""
    r = per_hour / 3600.0
    lvl, prev = float(burst), None
    for t in sorted(t for t in sent_ts if 0 <= now - t < 6 * 3600):
        if prev is not None:
            lvl = min(float(burst), lvl + (t - prev) * r)
        lvl -= 1.0
        prev = t
    if prev is not None:
        lvl = min(float(burst), lvl + (now - prev) * r)
    return lvl


class Normalizer:
    def __init__(self, target=6.0, burst=4.0, half_life_h=1.5, refill_boost=1.25, debt=None, min_samples=20, min_span_h=0.5,
                 imp_unknown=3.5, w_nov=0.8, w_story=0.15, w_src=0.25, cap=400):
        self.target = float(target)                 # پیام در ساعت (هدف میانگین بلندمدت)
        self.burst = float(burst)                   # بیشترین پیام پشت‌سرهم
        self.hl_h = float(half_life_h)
        self.refill = self.target * float(refill_boost)
        self.debt = 2.0 * self.burst if debt is None else float(debt)   # قرضِ فوری‌ها: تا burst+debt پیام پشت‌سرهم
        self.min_samples, self.min_span_h = int(min_samples), float(min_span_h)
        self.imp_unknown = float(imp_unknown)
        self.w_nov, self.w_story, self.w_src = float(w_nov), float(w_story), float(w_src)
        self.cands = deque(maxlen=int(cap))         # (زمان، امتیاز، برچسب منبع)

    # ---- کمک‌ها
    def _w(self, now, t):
        return 0.5 ** (max(0.0, now - t) / (self.hl_h * 3600.0))

    def _src_over(self, src, now):
        """غلبه‌ی منبع: log2(سهمِ منبع ÷ سهمِ عادلانه ÷ ۱٫۵) وقتی بیش از ۱٫۵ برابر سهم عادلانه باشد، وگرنه صفر."""
        if not src or len(self.cands) < self.min_samples:
            return 0.0
        tot = mine = 0.0
        seen = set()
        for t, _s, c in self.cands:
            w = self._w(now, t)
            tot += w
            seen.add(c)
            if c == src:
                mine += w
        if tot <= 0 or len(seen) < 2:
            return 0.0
        ratio = (mine / tot) * len(seen)            # ۱ = سهم عادلانه
        return math.log2(ratio / 1.5) if ratio > 1.5 else 0.0

    # ---- لایه ۱: امتیاز
    def score(self, imp, novelty=None, story_n=0, follow_up="", src=None, key="", now=0.0):
        """novelty ∈ [0,1] یا None (۱ = کاملاً تازه، ۰ = نزدیک به تکراری)."""
        base = float(imp) if imp else self.imp_unknown
        adj = 0.0
        if novelty is not None:
            adj += self.w_nov * (_clamp(novelty, 0.0, 1.0) - 0.5)
        adj -= self.w_story * min(max(int(story_n or 0), 0), 4)
        adj += _FU.get(follow_up or "", 0.0)
        adj -= self.w_src * self._src_over(src, now)
        adj = _MAX_ADJ * math.tanh(adj / _MAX_ADJ)  # نرم‌سازی: همیشه در (−۰٫۴۹، +۰٫۴۹)
        jit = int(hashlib.blake2b(str(key).encode("utf-8"), digest_size=2).hexdigest(), 16) / 65535.0 * 0.01   # شکستن تساوی، قطعی و بی‌سوگیری زمانی
        return base + adj + jit

    # ---- لایه ۲: دروازه‌ی چندکی
    def keep_fraction(self, now):
        """(q, λ̂): q = بخشی از نامزدها که باید برسد؛ λ̂ = نرخ ورودی در ساعت. نمونه‌ی کم ⇒ (۱، None)."""
        if len(self.cands) < self.min_samples:
            return 1.0, None
        span_h = (now - self.cands[0][0]) / 3600.0
        if span_h < self.min_span_h:
            return 1.0, None
        sw = sum(self._w(now, t) for t, _s, _c in self.cands)
        lam = sw * LN2 / (self.hl_h * (1.0 - 0.5 ** (span_h / self.hl_h)))   # برای نرخ ثابتِ λ: Σw ≈ λ·h½·(1−۰٫۵^(span/h½))/ln۲
        return (min(1.0, self.target / lam) if lam > 0 else 1.0), lam

    def frac_above(self, s, now):
        """سهم وزنیِ نامزدهای اخیر که امتیازشان از s بیشتر است (تساوی نیم‌شمار)."""
        sw = sa = 0.0
        for t, v, _c in self.cands:
            w = self._w(now, t)
            sw += w
            if v > s:
                sa += w
            elif v == s:
                sa += 0.5 * w
        return sa / sw if sw > 0 else 0.0

    # ---- تصمیم
    def decide(self, imp, s, src, now, sent_ts, follow_up=""):
        """(reason, info). reason: None (بفرست) | 'norm_rate' (پایین‌تر از آستانه‌ی چندکی) | 'norm_burst' (سطل خالی).
        نامزد همیشه ثبت می‌شود (حتی اگر رد شود) تا تخمین λ به تصمیم‌های خودمان وابسته نباشد."""
        q, lam = self.keep_fraction(now)
        frac = self.frac_above(s, now)
        lvl = bucket_level(sent_ts, now, self.burst, self.refill)
        self.cands.append((now, round(s, 3), src))
        urgent = bool(imp) and imp >= 5 and follow_up not in ("repeat", "commentary")   # فوریِ بدونِ واقعیتِ تازه، فوری حساب نمی‌شود
        reason = None
        if urgent:
            if lvl <= -self.debt:
                reason = "norm_burst"
        elif lvl < 1.0:
            reason = "norm_burst"
        elif q < 1.0 and frac > q:
            reason = "norm_rate"
        return reason, {"q": round(q, 3), "lam": None if lam is None else round(lam, 2), "frac": round(frac, 3), "level": round(lvl, 2), "score": round(s, 3)}

    # ---- ذخیره بین اجراها (فقط عدد و برچسب کوتاهِ منبع؛ مثل ledger)
    def dump(self, n=300):
        return [[round(t), round(s, 3), c] for t, s, c in list(self.cands)[-n:]]

    def load(self, rows):
        for r in rows or []:
            try:
                self.cands.append((float(r[0]), float(r[1]), str(r[2]) if r[2] is not None else None))
            except (TypeError, ValueError, IndexError):
                continue


def from_settings(st):
    return Normalizer(target=st.NORM_TARGET, burst=st.NORM_BURST, half_life_h=st.NORM_HALF_LIFE_H, w_src=st.NORM_W_SRC, w_nov=st.NORM_W_NOV)
