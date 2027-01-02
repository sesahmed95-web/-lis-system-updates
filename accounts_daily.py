"""الحسابات اليومية والشهرية وكشوفات الأطباء والمختبرات + حفظ PDF تلقائي.
التركيب في app.py (قبل app.run):  from accounts_daily import register_accounts; register_accounts(app)"""
import sys, os, re, json, time, shutil, hashlib, tempfile, threading, subprocess
from datetime import date
from pathlib import Path
from urllib.parse import urlencode, quote
from werkzeug.http import parse_options_header
from flask import current_app, Blueprint, request, session, redirect, send_file, render_template_string
import importlib as _il


class _Lazy:
    """استيراد مؤجل: محمّل التحديثات يحمّل الملفات أبجدياً، فلا نستورد ملفاً شقيقاً وقت التحميل."""
    def __init__(self, name):
        self._n = name

    def __getattr__(self, attr):
        return getattr(_il.import_module(self._n), attr)


d = _Lazy("database")
from calendar import monthrange

bp = Blueprint("accounts_daily", __name__)
LOCK = threading.RLock()
MONTHS = ["كانون الثاني", "شباط", "آذار", "نيسان", "أيار", "حزيران", "تموز", "آب", "أيلول", "تشرين الأول", "تشرين الثاني", "كانون الأول"]
DAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
KINDS = {"ref": "الطبيب المرسل / المختبر المرسِل لنا", "exam": "الطبيب الفاحص", "lab": "مختبر أرسلنا له"}

def db_open():
    db = d.get_db()
    db.execute("CREATE TABLE IF NOT EXISTS acc_expense(id INTEGER PRIMARY KEY, day TEXT, amount REAL, note TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS acc_leave(month TEXT, doctor TEXT, amount REAL, PRIMARY KEY(month,doctor))")
    db.execute("CREATE TABLE IF NOT EXISTS acc_paid(month TEXT, kind TEXT, name TEXT, amount REAL, paid_on TEXT, PRIMARY KEY(month,kind,name))")
    db.execute("CREATE TABLE IF NOT EXISTS acc_holiday(day TEXT PRIMARY KEY)")
    db.execute("CREATE TABLE IF NOT EXISTS acc_edit(k TEXT PRIMARY KEY, val TEXT)")
    if "kind" not in [r[1] for r in db.execute("PRAGMA table_info(acc_expense)")]:
        db.execute("ALTER TABLE acc_expense ADD COLUMN kind TEXT DEFAULT ''")
    return db

NICE = {"RETIC": "Retic", "BFRETIC": "BF, Retic", "FLUIDEXAM": "Fluid", "BMBIOPSY": "BM Biopsy", "LIPID": "Lipid",
        "VITD3": "Vit D", "HBSAG": "HBsAg", "WBCDIFF": "WBC diff", "HBPREP": "HbH prep", "SICKLE": "Sickling", "A1C": "HbA1c"}

CASED = {"IRON": "Iron", "IRONP": "Iron profile", "TBIL": "T.Bil", "BLOODUREA": "Blood urea", "LIPIDPROFIL": "Lipid profile", "LIPIDPROFILE": "Lipid profile", "COAG": "Coag", "BLANK": "Blank"}

def pretty(n):
    """CREATININE -> Creatinine (المختصرات القصيرة مثل CBC و ALT تبقى كما هي)."""
    n = str(n or "").strip()
    if " " in n:   # S. CREATININE -> S. Creatinine
        return re.sub(r"\b[A-Z]{6,}\b", lambda m: m.group(0).capitalize(), n)
    if n.upper() in CASED and n.isupper():
        return CASED[n.upper()]
    return n.capitalize() if len(n) >= 6 and n.isalpha() and n.isupper() else n

_PTINR = re.compile(r"\bPT\s*[,،+]\s*INR\b", re.I)

def split_tests(text):
    """تقسيم نص التحاليل مع إبقاء PT,INR تحليلاً واحداً."""
    out = [pretty(x.strip().replace("\x01", ",")) for x in re.split("[,،]", _PTINR.sub("PT\x01INR", text or "")) if x.strip()]
    return ["PT,INR" if x.upper() in ("PT", "INR", "PT,INR") else x for x in dict.fromkeys(out)]

def one_coag(items):
    """[(الاسم، المبلغ)] : PT و INR سطر واحد باسم PT,INR (INR ناتج حسابي من PT)."""
    out, at = [], None
    for n, x in items:
        if str(n).upper() in ("PT", "INR", "PT,INR"):
            if at is None:
                at = len(out)
                out.append(("PT,INR", x))
            else:
                out[at] = ("PT,INR", out[at][1] + x)
        else:
            out.append((n, x))
    return out

def fluid_name(db, ot_id, name):
    """Fluid -> Fluid (CSF) حسب خانة Specimen بنتيجة التحليل."""
    r = db.execute("""SELECT r.value_text FROM results r JOIN test_parameters tp ON tp.id=r.test_parameter_id
        WHERE r.order_test_id=? AND lower(tp.name) LIKE 'specimen%' AND COALESCE(r.value_text,'')<>''""", (ot_id,)).fetchone()
    kind = (r[0] if r else "").strip()
    return f"{name} ({kind})" if kind else name

def short_names(db):
    """{الاسم الكامل: المختصر} — المختصر اليدوي (short_name) أولاً ثم رمز التحليل."""
    return {r["name"]: pretty(re.sub(r"^(PT|INR)2$", r"\1", (r["short_name"] or "").strip() or NICE.get((r["code"] or "").upper(), r["code"] or r["name"])))
            for r in db.execute("SELECT name, code, short_name FROM test_definitions")}

_TITLE = re.compile(r"^\s*(الدكتورة|الدكتور|دكتورة|دكتور|د\s*[.\-]?|dr\.?)\s*", re.I)
_COMPOUND = {"عبد", "ابو", "أبو", "ام", "أم", "بنت", "ابن"}

def sd(n):
    """اسم الطبيب بشكل مختصر للعرض فقط: د.خليل / د.هدى / د.اسراء (الاسم الكامل يبقى بقاعدة البيانات)."""
    n = _TITLE.sub("", (n or "").strip()).strip()
    if not n: return (n or "")
    w = n.split()
    first = " ".join(w[:2]) if len(w) > 1 and w[0] in _COMPOUND else w[0]
    return "د." + first

def dr_name(n):
    """«د.» قبل اسم الطبيب المرسِل العربي (لا تضاف لمختبر أو مستشفى أو OP)."""
    n = (n or "").strip()
    if not re.match(r"[\u0600-\u06FF]", n) or re.match(r"(د\s*[./]|د\s|دكتور|الدكتور|م\s*\.|مختبر|مستشفى|مركز|عيادة|مجمع|مراجع|طوارئ|ردهة|بدون|لا\s?يوجد)", n):
        return n
    return "د. " + n

def age_short(age, unit):
    """50Y / 1M / 2W / 2D / 2H"""
    if age in (None, ""):
        return ""
    return f"{age}{ {'Hours': 'H', 'Days': 'D', 'Weeks': 'W', 'Months': 'M'}.get(unit, 'Y') }".replace(" ", "")

def short_lab(n):
    """مختبر الكرامه -> م.الكرامه"""
    return re.sub(r"^\s*(المختبر|مختبر)\s+", "م.", n or "")

_TAIL = re.compile(r"(\s+(ال[اأ]هلي|التعليمي|العام|الحكومي|الجراحي))+\s*$")
_INST = re.compile(r"^(?:ال)?(?:مستشف[ىيئ]|مشف[ىي]|مختبرات|مختبر)\s+|^م\s*\.\s*")

def short_ref(center, doc):
    """حقل الطبيب المرسل المختصر: د.طارق / م.واسط (مستشفى) / م.القمه (مختبر)."""
    c = (center or "").strip()
    n = c or (doc or "").strip()
    if not n or re.match(r"(مركز|عيادة|مجمع|صيدلية)", n):
        return n
    if _INST.match(n) or _TAIL.search(n):
        return "م." + _TAIL.sub("", _INST.sub("", n)).strip()
    if c:
        return "م." + n
    if not re.match(r"[\u0600-\u06FF]", n) or re.match(r"(مراجع|طوارئ|ردهة|بدون|لا\s?يوجد)", n):
        return n
    return sd(n)

def ref_shortener(db):
    """نفس short_ref، لكن إذا طبيبان بنفس الاسم الأول (أو مستشفى أهلي وحكومي بنفس الاسم) يبقى التمييز حتى لا تندمج حساباتهم."""
    def extra(name):
        if short_ref("", name).startswith("م."):
            t = _TAIL.search(name.strip())
            if not t:
                return ""
            return "الأهلي" if "هلي" in t.group(0) else "الحكومي"
        w = _TITLE.sub("", name.strip()).split()
        skip = 2 if len(w) > 1 and w[0] in _COMPOUND else 1
        rest = w[skip:]
        return " ".join(rest[:2] if len(rest) > 1 and rest[0] in _COMPOUND else rest[:1])
    seen = {}
    for table, col in (("doctors", "doctor_id"), ("referral_centers", "referral_center_id")):
        name_col = "full_name" if table == "doctors" else "name"
        for r in db.execute(f"SELECT {name_col} FROM {table} WHERE id IN (SELECT {col} FROM visits)").fetchall():
            n = (r[0] or "").strip()
            if n:
                s = short_ref("", n) if table == "doctors" else short_ref(n, "")
                e = extra(n)
                if e:
                    seen.setdefault(s, set()).add(e)
    def f(center, doc):
        s = short_ref(center, doc)
        if len(seen.get(s, ())) > 1:
            e = extra((center or "").strip() or (doc or "").strip())
            if e:
                return f"{s} {e}"
        return s
    return f

def span(p):
    """يوم / شهر / من_إلى -> (أول يوم، آخر يوم)"""
    if "_" in p: return tuple(sorted(p.split("_")))
    return (p, p) if len(p) == 10 else (p + "-01", p + "-31")

def load(db, p):
    """p = يوم YYYY-MM-DD أو شهر YYYY-MM. اليوم من 12 ليلاً إلى 12 ليلاً."""
    visits, sn = [], short_names(db)
    rs = ref_shortener(db)
    ot_c = {r[1] for r in db.execute("PRAGMA table_info(order_tests)")}
    td_c = {r[1] for r in db.execute("PRAGMA table_info(test_definitions)")}
    pc = next((f"ot.{c}" for c in ("price", "final_price", "unit_price", "net_price", "amount") if c in ot_c), None) or \
         next((f"td.{c}" for c in ("price", "default_price") if c in td_c), None) or "1"
    ov = dict(db.execute("SELECT k, val FROM acc_edit").fetchall())
    for v in db.execute("""SELECT v.*, substr(v.created_at,1,10) AS day, p.full_name, p.gender, p.age, p.age_unit,
            dr.full_name AS doc, rc.name AS center,
            (SELECT COALESCE(SUM(paid_amount),0) FROM invoices WHERE visit_id=v.id) AS paid
            FROM visits v JOIN patients p ON p.id=v.patient_id
            LEFT JOIN doctors dr ON dr.id=v.doctor_id LEFT JOIN referral_centers rc ON rc.id=v.referral_center_id
            WHERE substr(v.created_at,1,10) BETWEEN ? AND ? ORDER BY v.created_at""", span(p)).fetchall():
        v = dict(v)
        tests = db.execute("""SELECT ot.id AS ot_id, td.code, td.name, ot.forwarded_lab_name AS lab, ot.forwarded_cost AS cost, ot.hidden_from_log AS hid, COALESCE(%s,0) AS pr
            FROM order_tests ot JOIN orders o ON o.id=ot.order_id JOIN test_definitions td ON td.id=ot.test_definition_id
            WHERE o.visit_id=?""" % pc, (v["id"],)).fetchall()
        tests = list(tests)
        _inr = [t for t in tests if str(t["name"]).strip().upper() == "INR"]
        _pt = [t for t in tests if str(t["name"]).strip().upper() == "PT"]
        if _inr and _pt:   # v388: INR دائماً بعد PT
            tests = [t for t in tests if t not in _inr]
            tests[tests.index(_pt[0]) + 1:tests.index(_pt[0]) + 1] = _inr
        def shown_name(t):
            n = sn.get(t["name"], t["name"])
            if (t["code"] or "").upper() == "FLUIDEXAM" or n.lower() in ("fluid", "fluid examination"):
                return fluid_name(db, t["ot_id"], n)
            return n
        named = [(shown_name(t), t) for t in tests]
        v["tl"] = one_coag([(n, float(t["pr"] or 0)) for n, t in named if not t["hid"]])
        v["tests"] = ", ".join(n for n, _ in v["tl"])
        v["sent"] = [(short_lab(t["lab"]), n, t["cost"] or 0) for n, t in named if t["lab"]]
        v["fees"] = [(sd(a), sn.get(n, n), f) for a, n, f in d.examining_fee_breakdown(db, v["id"])]
        # visits.expenses تشمل كلفة المرسَل، فنطرحها حتى لا تنحسب مرتين
        v["exp"] = max((v["expenses"] or 0) - sum(s[2] for s in v["sent"]), 0)
        typed = ov.get(f'{v["id"]}|ref')   # تعديل يدوي: نختصره فقط إذا كان اسم مستشفى/مختبر كامل
        if typed and (_INST.match(typed.strip()) or _TAIL.search(typed.strip())):
            typed = rs(typed, "")
        v["ref_s"] = typed or rs(v["center"], v["doc"])
        v["cref"] = rs(v["center"], "") if v["center"] else ""
        v["ex_s"] = ov.get(f'{v["id"]}|examt') or "، ".join(dict.fromkeys(f[0] for f in v["fees"])) or (sd(v.get("examining_doctor")) if v.get("examining_doctor") else "")
        v["ref"] = rs(v["center"], v["doc"])
        _src = (v["center"] or v["ref_s"] or "").strip()   # v517: مريض وارد من مختبر (مو مستشفى)
        v["from_lab"] = bool((v["center"] or _src.startswith("م.")) and not re.search(r"مستشف|مشف|هلي|الحكومي|التعليمي", _src))
        _r = (v["ref_s"] or "").strip().lower().replace(".", "")   # v518: o.p / طبيب / مختبر
        v["src"] = "lab" if v["from_lab"] else "op" if _r in ("", "op", "مراجع", "مراجع خارجي") else "dr"
        v["n"] = len(v["tl"])
        v["age_t"] = age_short(v["age"], v["age_unit"])
        v["sex"] = (v["gender"] or "")[:1].upper()
        k = f'{v["id"]}|'
        o = lambda key, x: ov.get(k + key, x)
        v["full_name"], v["age_t"], v["ref"] = o("name", v["full_name"]), o("age", v["age_t"]), (typed or v["ref"])
        v["notes"], v["paid"], v["exp"] = o("notes", v["notes"]), float(o("paid", v["paid"])), float(o("exp", v["exp"]))
        if k + "tests" in ov:
            v["tests"] = ov[k + "tests"]
            v["tl"] = [(x, 1.0) for x in split_tests(v["tests"])]
            v["tests"] = ", ".join(x for x, _ in v["tl"])
            v["n"] = len(v["tl"])
        v["sent"] = [(l, n, float(o(f"sent|{l}|{n}", c))) for l, n, c in v["sent"]]
        v["fees"] = [(a, n, float(o(f"fee|{a}|{n}", x))) for a, n, x in v["fees"]]
        by_lab = {}
        for l, n, c in v["sent"]:
            by_lab.setdefault(l, []).append((n, c))
        v["sent"] = [(l, n, c) for l, items in by_lab.items() for n, c in one_coag(items)]
        v["sent_t"] = ov.get(k + "sentt") or "، ".join(f"{n} ({c:,.0f})" for _, n, c in v["sent"])
        elig = {r["id"] for r in d.get_examining_tests(db)}
        v["nofee"] = db.execute("""SELECT COUNT(*) FROM order_tests ot JOIN orders o ON o.id=ot.order_id WHERE o.visit_id=? AND COALESCE(ot.fee_waived,0)=0
            AND ot.test_definition_id IN (%s)""" % (",".join(map(str, elig)) or "0"), (v["id"],)).fetchone()[0] > len(v["fees"])
        visits.append(v)
    general = [dict(x) for x in db.execute("SELECT * FROM acc_expense WHERE day BETWEEN ? AND ? ORDER BY day", span(p))]
    return visits, general

def last_work(db, lo, hi):
    """آخر يوم عمل (بي مرضى أو صرفيات) بين lo و hi ولا يتجاوز اليوم، أو None."""
    hi = min(hi, date.today().isoformat())
    return db.execute("""SELECT MAX(x) FROM (SELECT substr(created_at,1,10) AS x FROM visits
        UNION ALL SELECT day FROM acc_expense) WHERE x BETWEEN ? AND ?""", (lo, hi)).fetchone()[0]

def shown(db, p):
    """الفترة كما تظهر بالعنوان واسم الملف: إذا بعدها ما خلصت تنتهي بآخر يوم عمل. الحسابات نفسها ما تتغير."""
    if len(p) == 10:
        return p
    lo, hi = span(p)
    today = date.today().isoformat()
    if hi < today or lo > today:
        return p
    end = last_work(db, lo, hi) or today
    return f"{lo}_{end}"

def default_title(p, kind, name, title):
    lab = "مختبر أمراض الدم التخصصي"
    if kind:
        return f"{lab} — {title}"
    if len(p) == 10:
        d = date.fromisoformat(p)
        return f"حسابات يوم {DAYS[d.weekday()]} المصادف {d.day:02d}/{d.month:02d}/{d.year} ل{lab}"
    if len(p) == 7:
        return f"حسابات شهر {MONTHS[int(p[5:7]) - 1]} لسنة {p[:4]} ل{lab}"
    a, b = p.split("_")
    fa, fb = (date.fromisoformat(x) for x in (a, b))
    return f"حسابات الفترة من {fa.day:02d}/{fa.month:02d}/{fa.year} إلى {fb.day:02d}/{fb.month:02d}/{fb.year} ل{lab}"

def apply_th(html, ov, ui):
    """عناوين الأعمدة: تُستبدل بما عدّله المستخدم (بالنص الأصلي كمفتاح)، وتصير قابلة للتعديل في الشاشة."""
    def f(m):
        attrs, txt = m.group(1), m.group(2).strip()
        if not txt:
            return m.group(0)
        new = ov.get("th|" + txt, txt)
        if ui:
            attrs = (attrs.replace('class="', 'class="e ', 1) if 'class="' in attrs else attrs + ' class="e"') + f' data-k="th|{txt}"'
        return f'<th{attrs} data-o="{txt}">{new}</th>'
    return re.sub(r"<th([^>]*)>([^<]*)</th>", f, html)

def test_table(visits):
    """عدد كل تحليل ومبلغه. الوارد لكل زيارة يتوزع على تحاليلها بنسبة أسعارها، فالمجموع = الوارد الكلي بالضبط."""
    cnt, amt = {}, {}
    for v in visits:
        tl = v["tl"] or [("أخرى (بدون تحليل)", 1.0)]
        w = sum(x[1] for x in tl) or float(len(tl))
        for n, pr in tl:
            cnt[n] = cnt.get(n, 0) + (1 if v["tl"] else 0)
            amt[n] = amt.get(n, 0.0) + v["paid"] * ((pr if sum(x[1] for x in tl) else 1.0) / w)
    total = round(sum(v["paid"] for v in visits))
    base = {n: int(a // 1) for n, a in amt.items()}
    left = total - sum(base.values())
    for n in sorted(amt, key=lambda n: amt[n] - base[n], reverse=True)[:max(left, 0)]:
        base[n] += 1
    rows = sorted(((n, cnt[n], base[n]) for n in amt), key=lambda r: (-r[1], -r[2]))
    return rows, total

def totals(visits, general):
    t = dict(paid=sum(v["paid"] for v in visits), vexp=sum(v["exp"] for v in visits),
             gexp=sum(g["amount"] for g in general), sent=sum(s[2] for v in visits for s in v["sent"]),
             fees=sum(f[2] for v in visits for f in v["fees"]))
    t["n"] = sum(v["n"] for v in visits)
    t["ex"] = {}
    for v in visits:
        for doc, _, fee in v["fees"]:
            t["ex"][doc] = t["ex"].get(doc, 0) + fee
    t["net"] = t["paid"] - t["vexp"] - t["gexp"] - t["sent"] - t["fees"]
    return t

CSS = """<title>حسابات {{p.replace("_"," - ")}}</title><meta charset="utf-8"><style>
@page{size:A4 landscape;margin:9mm} body{font-family:Tahoma,Arial,sans-serif;font-size:11px;margin:10px;color:#111}
h2,h3{margin:4px 0;color:#205072} table{width:100%;border-collapse:collapse;margin:4px 0 12px}
th{white-space:nowrap} th,td{border:1px solid #cbd5e1;padding:4px 5px;text-align:center} td.w,.e[data-k$="|paid"]{white-space:nowrap} [contenteditable=true]{background:#fef9c3;outline:1px dashed #ca8a04}
th{background:#dbeafe;white-space:nowrap} thead{display:table-header-group} tfoot{display:table-row-group} tfoot td, tr.tot td{background:#e2e8f0;font-weight:bold} tr{break-inside:avoid} h3{break-after:avoid}
.sum{width:auto;min-width:260px;margin-inline:auto;break-inside:avoid} .net td{background:#dcfce7;font-weight:bold} .flow td.off{background:#f1f5f9;color:#64748b} .flow .sm{border-top:1px solid #94a3b8;margin-top:3px;padding-top:2px} .flow td.final{background:#dcfce7} .flow{font-size:10.5px} .flow.wrap th,.flow.wrap td{white-space:normal} .msum{display:flex;flex-wrap:wrap;gap:14px;align-items:flex-start;justify-content:space-between} .side{display:contents} .msum h3{font-size:13px;margin:0 0 3px;text-align:center} .msum table{width:auto;margin:0 auto} .msum .flow th{height:30px;padding:2px 6px} .msum .flow td{height:18px;padding:1px 6px} .side .sm{max-width:260px} .flow th,.flow td{padding:1px 3px;white-space:nowrap;line-height:1.25} .flow{margin-top:6px}
.bar{margin-bottom:16px} header{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px} header small{color:#64748b;font-size:13px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin:12px 0} .tiles div{background:#fff;border:1px solid #e2e8f0;border-top:3px solid #205072;border-radius:10px;padding:10px;color:#64748b} .tiles b{display:block;font-size:21px;color:#0f172a}
nav{display:flex;flex-wrap:wrap;border-bottom:2px solid #e2e8f0} nav a{padding:9px 16px;cursor:pointer;color:#64748b;font-size:13px} nav a.on{color:#205072;font-weight:bold;border-bottom:3px solid #205072}
section{display:none;background:#f8fafc;border:1px solid #e2e8f0;border-top:0;border-radius:0 0 10px 10px;padding:14px} section.on{display:block}
section form{display:flex;flex-wrap:wrap;gap:10px;align-items:end;margin:4px 0} label{display:flex;flex-direction:column;gap:3px;color:#475569} .ck{flex-direction:row;align-items:center} header .ck{color:#fff} section table{margin:0;background:#fff} td form{justify-content:center}
input,select,button{font:inherit;padding:7px 10px;border:1px solid #cbd5e1;border-radius:7px} button{background:#205072;color:#fff;border-color:#205072;cursor:pointer} button.alt{background:#fff;color:#205072} button.ok{background:#15803d;border-color:#15803d}
.al{background:#fffbeb;border:1px solid #fde68a;border-radius:8px;padding:8px 12px;margin-bottom:10px} .paid{display:inline-block;border:2px solid #15803d;color:#15803d;border-radius:8px;padding:4px 14px;font-weight:bold}
.ui{max-width:1200px;margin:auto} .ui header div{display:flex;gap:8px;flex-wrap:wrap} .ui header .grp{display:inline-flex;gap:6px;align-items:center;flex-wrap:wrap;border:1px solid rgba(255,255,255,.3);border-radius:10px;padding:4px 8px} .ui header .grp em{color:#cfe0ee;font-style:normal;font-size:11px;font-weight:700} .ui header .grp .ck{color:#fff}
.ui header{background:#205072;border-radius:12px;padding:10px 16px} .ui header h2,.ui header small{color:#fff} .ui header button,.ui header select{background:#fff;color:#205072;border-color:#fff} .ui header button.ok{background:#15803d;color:#fff}
.ui nav{gap:4px;border:0;background:#eef2f6;padding:5px;border-radius:10px} .ui nav a{border-radius:7px;border:0} .ui nav a.on{background:#fff;border:0;box-shadow:0 1px 3px #0002}
.ui section{border:1px solid #e2e8f0;border-radius:10px;margin-top:8px} .ui #view.on{display:flex;flex-wrap:wrap;gap:16px 40px}
.ui>h2{margin:18px 0 8px;border-bottom:2px solid #205072;padding-bottom:6px} .ui>h3{background:#eef2f6;border-right:4px solid #205072;border-radius:6px;padding:8px 12px;margin-top:18px}
.ui>table td,.ui>table th{padding:7px} .ui>table tbody tr:nth-child(even){background:#f8fafc} .ui>table tbody tr:hover{background:#eff6ff} .ui .sum{width:360px;margin-right:0;margin-left:auto}
.ui .warn{border:1px solid #fde68a;border-radius:8px;display:flex;gap:8px;align-items:center;flex-wrap:wrap} .ui .warn button{padding:4px 10px;font-size:12px}
.q{display:flex;gap:8px;flex-wrap:wrap;width:100%;margin-bottom:8px} .q a{background:#fff;border:1px solid #205072;color:#205072;border-radius:18px;padding:6px 16px;text-decoration:none}
.warn{background:#fef3c7;padding:8px} .dayb{font-size:13px;font-weight:400;display:inline-flex;gap:6px;align-items:center;margin-inline-start:10px} .dayb button{padding:3px 10px!important;font-size:13px} @media print{.bar,.warn{display:none}}</style>"""

PAGE = CSS + """<style>.ui header{background:{{hbg}}!important}.ui header h2,.ui header small,.ui header .ck,.ui header label{color:{{hfg}}!important}.ui header button,.ui header select{color:{{hbtn}}!important}</style><style>@page{size:A4 {{orient}}}{% if not ui %} body{margin:0;width:{{W}}px} .brk{break-before:page} *{-webkit-print-color-adjust:exact;print-color-adjust:exact} h2{text-align:center;border-bottom:2px solid #205072;padding-bottom:6px;margin-bottom:8px} th,td{border-color:#94a3b8;vertical-align:middle;font-variant-numeric:tabular-nums} th{background:#205072;color:#fff} tbody tr:nth-child(even) td{background:#f1f5f9} tr{break-inside:avoid} .sum{margin-inline:auto} .flow,.flow th,.flow td{font-size:12px!important} .net td{background:#dcfce7!important}{% endif %}</style><div dir="rtl" class="sheet{% if ui %} ui{% endif %}">
{% if ui %}<div class="bar">
<header><h2>لوحة الحسابات <small>{{shown.replace('_',' ← ')}}</small></h2><div><span class="grp"><em>تنقّل</em><button type="button" onclick="if(history.length>1)history.back();else top.location.href='/dashboard'">→ رجوع</button><button type="button" onclick="top.location.href='/dashboard'">🏠 الرئيسية</button>
</span><span class="grp"><em>بحث وتقارير</em><button onclick="top.location.href='/reports/accounts/search'">بحث وتصدير</button><select onchange="if(this.value)top.location.href=this.value"><option value="">التقارير السابقة</option><option value="/reports/daily">يومي</option><option value="/reports/monthly">شهري</option>{% for u,n in oldr %}<option value="{{u}}">{{n}}</option>{% endfor %}</select>
</span><span class="grp"><em>طباعة وإرسال</em><select id="o" title="اتجاه الورقة"><option value="l">أفقي</option><option value="p" {{'selected' if o=='p'}}>عمودي</option></select>
<label class="ck" title="خاص بملخص الشهر"><input type="checkbox" id="il" {{'checked' if il}} onchange="try{localStorage.accIl=this.checked?1:0}catch(e){};location.search=location.search.replace(/[&?]il=[0-9]/,'')+'&il='+(this.checked?1:0)"> مع أجور الإجازة</label>
<button onclick="pdf('view=1')">معاينة</button><button onclick="pdf('')">تنزيل PDF</button><button onclick="share()">واتساب</button>
</span><span class="grp"><em>تعديل</em><button class="alt" id="be" onclick="edit()">تعديل</button><button class="ok" id="bs" onclick="save()" hidden>حفظ التعديلات</button></span></div></header>
<style>@media screen{.qs{padding:4px 10px!important;margin:4px 0!important}.qs .r{margin:0!important;gap:4px!important}.qs a{padding:0 10px!important;font-size:13px}.qs #qq{padding:3px 8px!important}.ui section td{padding:2px 5px!important;line-height:1.25}.ui section h2{margin:4px 0!important;font-size:18px}}</style><style>@media screen{body.acf-closed .acf{display:none!important}}@media print{ #acfBtn{display:none} }</style><script>document.addEventListener('DOMContentLoaded',function(){var q=document.querySelector('.qs');if(!q)return;
var els=[].slice.call(q.querySelectorAll(':scope>.r'),1).concat([].slice.call(document.querySelectorAll('#view>.q,#view>select,#view>form')).filter(function(e){return e.tagName!=='FORM'||/عرض/.test(e.textContent)}));
els.forEach(function(e){e.classList.add('acf')});
var b=document.createElement('button');b.type='button';b.id='acfBtn';var open=false;try{open=localStorage.getItem('acf')==='1'}catch(e){}
function paint(){document.body.classList.toggle('acf-closed',!open);b.textContent=(open?'▲ ':'▼ ')+'المختبرات والأطباء والفترة';b.setAttribute('aria-expanded',open)}
b.onclick=function(){open=!open;paint();try{localStorage.setItem('acf',open?'1':'0')}catch(e){}};
q.querySelector('.r').appendChild(b);paint()})</script><style>.qs{background:#fff;border:2px solid #205072;border-radius:12px;padding:10px 14px;margin:8px 0}.qs .r{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:4px 0}.qs b{min-width:110px;color:#205072}.qs a{border:1px solid #205072;border-radius:18px;padding:5px 14px;color:#205072;text-decoration:none}.qs a.sel{background:#205072;color:#fff}#qq{flex:1;min-width:220px;font-size:15px}
.ui .tiles div{padding:6px 10px}.ui .tiles b{font-size:18px}.ui .tiles div:nth-child(5){background:#dcfce7}.ui .tiles div:nth-child(6){background:#ffedd5}.qs{padding:4px 10px!important}.qs .r{flex-wrap:nowrap!important;overflow-x:auto;margin:2px 0!important;white-space:nowrap}.qs a{padding:2px 12px!important}.ui header{padding:5px 16px}.ui .tiles{margin:6px 0}.ui .tiles div{display:flex;justify-content:space-between;align-items:center}.ui .tiles b{display:inline}.ui .al{padding:3px 12px;margin-bottom:4px}.ui nav{padding:2px}.ui nav a{padding:4px 14px}.ui section{padding:6px 10px;margin-top:4px}.ui section .q{width:auto;margin:0}.ui section form{margin:0}.ui section label{flex-direction:row;align-items:center}.ui section input,.ui section select,.ui section button{padding:3px 8px}.ui #view.on{gap:8px 20px;align-items:center}.ui>h2{margin:8px 0 4px;font-size:16px}.ui>h3{margin:6px 0;padding:4px 12px}.ui .cap{font-size:12px;color:#475569;margin-top:4px}.ui .tiles{margin:2px 0 4px}.ui .act{display:flex;gap:8px;justify-content:flex-end;margin-top:8px}.ui .act button{font-weight:bold;padding:6px 22px}.ui .act .wa{background:#15803d;border-color:#15803d}.ui header button.main{background:#15803d;color:#fff!important;font-weight:bold}</style>
<div class="qs"><div class="r"><button type="button" onclick="mv(-1)">‹ السابق</button><input type="month" id="qm" value="{{p[:7]}}" onchange="mv(0)"><button type="button" onclick="mv(1)">التالي ›</button><input id="qq" placeholder="اكتب اسم مختبر أو طبيب فاحص ثم Enter" oninput="flt()" onkeydown="if(event.key==='Enter'){var a=[...document.querySelectorAll('.qs a')].find(x=>!x.hidden);if(a&&this.value)a.click()}"></div>
{% for k,title,list in parties %}<div class="r"><b>{{title}}</b>{% for n in list %}<a href="#" class="{{'sel' if k==kind and n==name}}" data-k="{{k}}" data-n="{{n}}" onclick="go(this.dataset.k,this.dataset.n);return false">{{n}}</a>{% else %}<span>—</span>{% endfor %}</div>{% endfor %}</div>
<script>var K={{kind|tojson}},N={{name|tojson}};
function go(k,n){location.href='/accounts?p='+qm.value+(k?'&kind='+k+'&name='+encodeURIComponent(n):'')}
function mv(d){if(!qm.value)return;var a=qm.value.split('-'),x=new Date(Date.UTC(+a[0],+a[1]-1+d,1));qm.value=x.toISOString().slice(0,7);go(K,N)}
function nz(t){return t.replace(/[أإآ]/g,'ا').replace(/ة/g,'ه').replace(/ى/g,'ي').replace(/ /g,'').toLowerCase()}
function flt(){var q=nz(qq.value);document.querySelectorAll('.qs a').forEach(a=>a.hidden=!nz(a.dataset.n).includes(q))}</script>
<div class="cap">مجاميع المختبر كله — {{'يوم' if p|length==10 else 'شهر' if p|length==7 else 'الفترة'}} {{shown.replace('_',' إلى ')}}</div><div class="tiles">{% for n,val in tiles %}<div{% if val is number and val<0 %} class="neg"{% endif %}>{{n}}<b>{{money(val)}}</b></div>{% endfor %}</div>{% if mtiles %}<div class="cap">مجاميع المختبر كله — شهر {{p[:7]}} (تراكمي)</div><div class="tiles">{% for n,val in mtiles %}<div{% if val is number and val<0 %} class="neg"{% endif %}>{{n}}<b>{{money(val)}}</b></div>{% endfor %}</div>{% endif %}
{% if alerts %}<details class="al"><summary>⚠ {{alerts|length}} ملاحظة تحتاج مراجعة قبل الطباعة</summary>{% for i,x in alerts %}<div{% if ui and i %} onclick="vd({{i}})" style="cursor:pointer;color:#205072;text-decoration:underline" title="اضغط للتعديل"{% endif %}>{{x}}</div>{% endfor %}</details>{% endif %}
<nav>{% for k,n in [('view','الحسابات'),('name','كشف باسم'),('exp','الصرفيات'),('leave','أجور الإجازة'),('pay','التسديد'),('off','أيام العطل'),('set','الإعدادات')] %}<a data-t="{{k}}" onclick="tab('{{k}}')">{{n}}</a>{% endfor %}</nav>
<section id="view"><div class="q">{% for n,r in quick %}<a href="/accounts?p={{r}}">{{n}}</a>{% endfor %}</div><form><label>يوم<input type="date" name="p" value="{{p if p|length==10 else today}}"></label><button>عرض</button></form>
<form><label>شهر<input type="month" name="p" value="{{p[:7]}}"></label><button>عرض</button></form>
<form><label>من<input type="date" name="from" required></label><label>إلى<input type="date" name="to" required></label><button>عرض الفترة</button></form>
<form id="mr"><label>من شهر<input type="month" id="m1" required></label><label>إلى شهر<input type="month" id="m2" required></label><label>تحليل معين (اختياري)<input name="test" value="{{tfilter}}" placeholder="مثلاً CBC"></label><input type="hidden" name="p" id="mrp"><button onclick="return mrun()">عرض عدة أشهر</button></form>
<form><label>سنة كاملة<select name="p">{% for y in years %}<option value="{{y}}-01-01_{{y}}-12-31">{{y}}</option>{% endfor %}</select></label><label>تحليل معين (اختياري)<input name="test" value="{{tfilter}}" placeholder="مثلاً CBC"></label><button>عرض السنة</button></form>
<script>function mrun(){var a=m1.value,b=m2.value;if(!a||!b)return false;if(a>b){var t=a;a=b;b=t}var y=+b.slice(0,4),m=+b.slice(5,7),l=new Date(y,m,0).getDate();mrp.value=a+'-01_'+b+'-'+('0'+l).slice(-2);return true}
function rng(f,n){var F=document.getElementById(f),d=new Date(),y=d.getFullYear(),m=d.getMonth();var e=new Date(y,m,0),s=new Date(y,m-(n||1),1);var z=function(x){return x.getFullYear()+'-'+('0'+(x.getMonth()+1)).slice(-2)+'-'+('0'+x.getDate()).slice(-2)};F.elements.from.value=z(s);F.elements.to.value=z(e);return false}</script></section>
<section id="name">{% if kind and name %}<div class="q">{% for n,r in quick %}<a href="/accounts?p={{r}}&kind={{kind}}&name={{name|urlencode}}&sd={{sd}}&sa={{sa}}">{{n}}</a>{% endfor %}</div>{% endif %}<form id="nf"><label>الشهر<input type="month" name="p" value="{{(p[:7] if (kind and name) else lastm)}}" required></label><label>نوع الكشف<select name="kind"><option value="">تلقائي</option>{% for k,n in kinds.items() %}<option value="{{k}}" {{'selected' if k==kind}}>{{n}}</option>{% endfor %}</select></label>
<label>الاسم<input name="name" list="names" value="{{name}}" required></label><datalist id="names">{% for n in names %}<option value="{{n}}">{% endfor %}</datalist>
<label>من (اختياري)<input type="date" name="from"></label><label>إلى<input type="date" name="to"></label><span class="q" style="margin:0"><a href="#" onclick="return rng('nf',0)">الشهر المنتهي</a><a href="#" onclick="return rng('nf',3)">آخر 3 أشهر منتهية</a><a href="#" onclick="return rng('nf',12)">آخر سنة</a></span>
<label class="ck"><input type="checkbox" name="sd" value="1" {{'checked' if sd}}> عمود اليوم</label><label class="ck"><input type="checkbox" name="sa" value="1" {{'checked' if sa}}> عمود العمر</label><button>عرض الكشف</button></form></section>
<section id="exp"><form method="post" action="/accounts/expense"><label>التاريخ<input type="date" name="day" value="{{today}}" required></label><label>النوع<input name="kind_x" list="xk" required></label><datalist id="xk">{% for x in xkinds %}<option value="{{x}}">{% endfor %}</datalist><label>المبلغ<input type="number" name="amount" required></label><label>البيان<input name="note"></label><button>إضافة صرفية</button></form>
<form><label>صرفيات شهر<input type="month" value="{{xm}}" onchange="location.href='/accounts?p='+this.value+'#exp';"></label></form>
<table class="xt"><thead><tr><th>التاريخ</th><th>النوع</th><th>المبلغ</th><th>البيان</th><th></th></tr></thead><tbody>
{% for g in xlist %}<tr><form method="post" action="/accounts/expense-edit"><input type="hidden" name="id" value="{{g.id}}"><td><input type="date" name="day" value="{{g.day}}" required></td><td><input name="kind_x" list="xk" value="{{g.kind or ''}}"></td><td><input type="number" step="any" name="amount" value="{{'%g' % g.amount}}" required></td><td><input name="note" value="{{g.note or ''}}"></td><td style="white-space:nowrap"><button class="ok">حفظ</button> <button class="alt" name="delete" value="1" onclick="return confirm('مسح هذه الصرفية؟')">مسح</button></td></form></tr>
{% else %}<tr><td colspan="5">ماكو صرفيات بهذا الشهر.</td></tr>{% endfor %}</tbody><tfoot><tr><td colspan="2">المجموع</td><td>{{money(xlist|sum(attribute='amount'))}}</td><td colspan="2"></td></tr></tfoot></table></section>
<section id="leave"><form method="post" action="/accounts/leave"><input type="hidden" name="month" value="{{p[:7]}}"><label>الطبيب الفاحص<input name="doctor" list="examiners" required></label><datalist id="examiners">{% for n in doctors %}<option value="{{n}}">{% endfor %}</datalist><label>أجور الإجازة لشهر {{p[:7]}}<input type="number" name="amount" required></label><button>حفظ وتجهيز ملف الطبيب</button></form></section>
<section id="pay">{% if p|length!=7 %}اختار شهر من «الحسابات» حتى يطلع التسديد.{% else %}<table><tr><th>الجهة</th><th>الاسم</th><th>المستحق</th><th>المسدَّد</th><th>الباقي</th><th>التاريخ</th><th></th></tr>
{% for x in pays %}<tr><td>{{'طبيب فاحص' if x.kind=='exam' else 'مختبر'}}</td><td>{{x.name}}</td><td>{{money(x.due)}}</td><td>{{money(x.paid)}}</td><td>{{money(x.due-x.paid)}}</td><td>{{x.on}}</td>
<td><form method="post" action="/accounts/pay" onsubmit="return confirm('متأكد؟')"><input type="hidden" name="month" value="{{p}}"><input type="hidden" name="kind" value="{{x.kind}}"><input type="hidden" name="name" value="{{x.name}}"><input type="hidden" name="amount" value="{{x.due}}">{% if x.due>x.paid %}<button class="ok">تم التسديد</button>{% else %}<button class="alt" name="undo" value="1">تراجع</button>{% endif %}</form></td></tr>{% else %}<tr><td colspan="7">ماكو مستحقات بهذا الشهر.</td></tr>{% endfor %}</table>{% endif %}</section>
<section id="off"><form method="post" action="/accounts/holiday"><label>تاريخ يوم العطلة<input type="date" name="day" value="{{today}}" required></label><button>تأشير كعطلة</button></form>
{% for x in off %}<form method="post" action="/accounts/holiday"><span dir="ltr">{{x}}</span><input type="hidden" name="day" value="{{x}}"><button class="alt" name="undo" value="1">إلغاء</button></form>{% endfor %}</section>
<section id="set"><form method="post" action="/accounts/colors"><label>لون الشريط العلوي<input type="color" name="bg" value="{{hbg}}"></label><label>لون الكتابة بالشريط<input type="color" name="fg" value="{{hfg}}"></label><label>لون كتابة الأزرار<input type="color" name="btn" value="{{hbtn}}"></label><button>حفظ الألوان</button><button name="reset" value="1" class="alt">الألوان الافتراضية</button></form>
{% if hide %}<div class="hl"><b>المحذوف من التقرير:</b> {% for k in hide %}<form method="post" action="/accounts/unhide" style="display:inline"><input type="hidden" name="k" value="hide|{{k}}"><span>{{'عمود' if k.startswith('th|') else 'سطر'}}: {{k.split('|',1)[1]}}</span> <button class="alt">استرجاع</button></form> {% endfor %}</div>{% endif %}
<form method="post" action="/accounts/folder"><label>مجلد ملفات PDF<input name="folder" size="50" value="{{folder}}"></label><button>تغيير المجلد</button></form></section>
</div>
{% if changed %}<div class="warn">⚠ تغيّرت حسابات هذه الفترة بعد حفظ ملفها.
{% for m,n in [('replace','استبدال الملف'),('copy','حفظ كنسخة جديدة'),('keep','إبقاء القديم')] %}<form method="post" action="/accounts/changed" style="display:inline"><input type="hidden" name="p" value="{{p}}"><input type="hidden" name="mode" value="{{m}}"><button>{{n}}</button></form>{% endfor %}</div>{% endif %}{% endif %}
{% if ui %}<div class="act"><button type="button" onclick="xopen()">تصدير مخصص</button><span class="dayb">يوم: <input type="date" id="oneday" value="{{p if p|length==10 else ''}}"> <button type="button" onclick="dayOpen(oneday.value)">عرض وتعديل</button> <button type="button" onclick="dayPdf(oneday.value)">PDF اليوم</button></span><button class="wa" onclick="share()">إرسال بالواتساب</button><button onclick="pdf('view=1')">طباعة PDF</button><button class="alt" onclick="xl()">Excel</button><button class="alt" onclick="allPdf()">تقرير الأطباء المجمع</button><button class="alt" onclick="allFiles()">ملف PDF لكل طبيب</button><select title="يعرض كشف طبيب واحد للفترة المعروضة" {% if not exlist %}disabled{% endif %} onchange="if(this.value)go('exam',this.value)"><option value="">{% if exlist %}كشف طبيب فاحص…{% else %}ماكو طبيب فاحص بهذه الفترة{% endif %}</option>{% for n in exlist %}<option value="{{n}}">{{n}}</option>{% endfor %}</select></div>{% endif %}<h2{% if ui %} class="e" data-k="{{tkey}}"{% endif %}>{{full_title}}</h2>
{% if stamp %}<div class="paid">{{stamp}}</div>{% endif %}
{% if kind %}
<table class="paged"><thead><tr><th>ت</th><th>التاريخ</th>{% if sd %}<th>اليوم</th>{% endif %}<th>اسم المريض</th>{% if sa %}<th>العمر</th>{% endif %}<th>التحاليل</th><th>{{'مجموع الأجور' if kind=='exam' else 'المبلغ'}}</th></tr></thead><tbody>
{% for r in rows %}<tr><td>{{loop.index}}</td><td class="w">{{r[0]}}</td>{% if sd %}<td>{{wd(r[0])}}</td>{% endif %}<td class="w e" data-k="{{r[5]}}|name">{{r[1]}}</td>{% if sa %}<td class="w e" data-k="{{r[5]}}|age">{{r[2]}}</td>{% endif %}<td dir="ltr" {% if kind=='ref' %}class="e" data-k="{{r[5]}}|tests"{% endif %} data-s="n" data-v="{{r[6]}}">{{r[3]}}</td><td data-s="paid" data-v="{{r[4]}}">{{money(r[4])}}</td></tr>{% endfor %}
</tbody><tfoot><tr><td colspan="{{3 + sd + sa}}">المجموع الكلي للقائمة</td><td data-s="n">{{rows|sum(attribute=6)}} فحص</td><td data-s="paid">{{money(total)}}</td></tr></tfoot></table><div style="break-inside:avoid"><h3>عدد كل فحص</h3><table><thead><tr><th>ت</th><th>الفحص</th><th>العدد</th><th>المبلغ</th></tr></thead><tbody>{% for n,k,a in ncount %}<tr><td>{{loop.index}}</td><td>{{n}}</td><td>{{k}}</td><td>{{money(a)}}</td></tr>{% endfor %}</tbody><tfoot><tr><td colspan="2">المجموع</td><td>{{ncount|sum(attribute=1)}}</td><td>{{money(ncount|sum(attribute=2))}}</td></tr></tfoot></table></div><table class="sum"><tr><td>عدد المرضى</td><td>{{rows|map(attribute=5)|unique|list|length}}</td></tr>
{% if kind=='exam' %}<tr><td>أجور التحاليل</td><td>{{money(total)}}</td></tr><tr><td>أجور الإجازة</td><td>{{money(leave)}}</td></tr>{% endif %}
<tr class="net"><td>المجموع</td><td>{{money(total+leave)}}</td></tr></table>
{% else %}
{% if ui or p|length==10 %}{% for day,vs,gs,t in days if vs or gs %}<h3>{{day}} — {{wd(day)}} ({{vs|length}} مريض){% if ui %} <span class="dayb"><button type="button" onclick="dayOpen('{{day}}')">فتح هذا اليوم للتعديل</button> <button type="button" onclick="dayPdf('{{day}}')">PDF هذا اليوم</button></span>{% endif %}</h3>
<table class="paged"><thead><tr><th>ت</th><th>Patient Name</th><th>الجنس</th><th>العمر</th><th>المرسل</th><th>Tests</th><th>الوارد</th><th>التحاليل المرسلة</th><th>الطبيب الفاحص</th><th>الصرفيات</th><th>الملاحظات</th></tr></thead><tbody>
{% for v in vs %}<tr><td>{{loop.index}}{% if ui %}<button type="button" class="vx" data-v="{{v.id}}" onclick="vd({{v.id}})" title="تعديل الطبيب الفاحص / المختبر">✎</button>{% endif %}</td><td class="w e" data-k="{{v.id}}|name">{{v.full_name}}</td><td>{{v.sex}}</td><td class="w e" data-k="{{v.id}}|age">{{v.age_t}}</td><td class="w e" data-k="{{v.id}}|ref">{{v.ref_s}}</td><td dir="ltr" class="e" data-k="{{v.id}}|tests" data-s="n" data-v="{{v.n}}">{{v.tests}}</td><td data-s="paid" data-v="{{v.paid}}">{{money(v.paid)}}</td>
<td class="w e" data-k="{{v.id}}|sentt" data-s="sent" data-v="{{v.sent|sum(attribute=2)}}">{{v.sent_t}}</td><td class="w e" data-k="{{v.id}}|examt" data-s="fees" data-v="{{v.fees|sum(attribute=2)}}">{{v.ex_s}}</td><td data-s="exp" data-v="{{v.exp}}">{{money(v.exp) if v.exp}}</td><td class="e" data-k="{{v.id}}|notes">{{v.notes or ''}}</td></tr>{% endfor %}</tbody><tfoot><tr><td colspan="5">عدد المرضى: {{vs|length}} — o.p: {{vs|selectattr("src","equalto","op")|list|length}} — مرسل من طبيب: {{vs|selectattr("src","equalto","dr")|list|length}} — من المختبرات: {{vs|selectattr("src","equalto","lab")|list|length}}</td><td data-s="n">{{t.n}} فحص</td><td data-s="paid">{{money(t.paid)}}</td><td data-s="sent">{{money(t.sent)}}</td><td data-s="fees">{{money(t.fees)}}</td><td data-s="exp">{{money(t.vexp)}}</td><td></td></tr></tfoot></table>
{% if gs %}<table style="width:70%;margin:8px auto"><thead><tr><th colspan="3">صرفيات المختبر لهذا اليوم (غير خاصة بمريض)</th></tr><tr><th>النوع</th><th>البيان</th><th>المبلغ</th></tr></thead><tbody>{% for g in gs %}<tr><td>{{g.kind}}</td><td class="e" data-k="x|{{g.id}}|note">{{g.note}}</td><td class="e" data-k="x|{{g.id}}|amount">{{money(g.amount)}}</td></tr>{% endfor %}</tbody></table>{% endif %}
<table class="sum"><tr><td>الوارد</td><td>{{money(t.paid)}}</td></tr><tr><td>الصرفيات</td><td>{{money(t.vexp+t.gexp)}}</td></tr><tr><td>المختبرات المرسل لها</td><td>{{money(t.sent)}}</td></tr>{% if t.ex %}<tr><td>أجور الطبيب الفاحص</td><td>{{money(t.ex.values()|sum)}}</td></tr>{% endif %}{% set dq=namespace(a=0) %}{% for v in vs if v.center and 'القم' in v.cref %}{% set dq.a=dq.a+v.paid %}{% endfor %}<tr class="net"><td>الصافي زائد القمه</td><td>{{money(t.net)}}</td></tr><tr><td>منه على مختبر القمه</td><td>{{money(dq.a)}}</td></tr><tr class="net"><td>الصافي بدون القمه</td><td>{{money(t.net-dq.a)}}</td></tr></table>
{% else %}<p>لا توجد بيانات.</p>{% endfor %}{% endif %}
{% if p|length!=10 %}<style>/* v402: ورقة واحدة عمودية */
@page{size:A4 portrait;margin:6mm}
.msum table[data-t=days] thead th:nth-child(5),.msum table[data-t=days] tbody td:nth-child(5),.msum table[data-t=days] tfoot td:nth-child(4){display:none}
.msum{display:grid!important;gap:8px;align-items:start;grid-template-columns:minmax(0,1.35fr) minmax(0,1fr)}
.msum.l2{grid-template-columns:minmax(0,1fr)}.msum:not(.l2)>div:first-child{grid-row:span 2}.msum.l3{grid-template-columns:repeat(2,minmax(0,1fr))}.msum.l3>div:first-child{grid-row:auto;grid-column:1/-1}
.msum>div,.msum .side{width:auto!important;min-width:0}.msum table{width:auto!important;max-width:100%;margin:0 auto!important;table-layout:auto}
.msum .side .sm{max-width:240px;margin:2px auto;white-space:normal}
.msum th,.msum td{padding:2px 4px!important;font-size:11px!important}
@media print{ #lay{display:none}}</style>
<label id="lay">ترتيب الورقة: <select><option value="">عمودين: اليومي | المختبرات والتحاليل</option><option value="l2">كل الجداول واحد جوه الثاني</option><option value="l3">اليومي فوگ، وجوه المختبرات بصف التحاليل</option></select></label>
<h3>ملخص نهاية الشهر</h3>
<div>أيام العمل: {{days|selectattr(1)|list|length}} — المرضى: {{count}} — الفحوصات: {{month.n}}</div>
{% if ui %}<div style="color:#1d4ed8;margin:4px 0">لتعديل الملف: اضغط «تعديل» فوق، غيّر أي خانة، ثم «حفظ التعديلات». مسح الخانة يرجّع القيمة الأصلية.</div>{% endif %}
<div class="msum"><div><h3>الحساب اليومي</h3><table class="flow" data-t="days"><thead><tr><th>التاريخ</th><th>اليوم</th><th>المجموع الكلي</th><th>الصرفيات</th><th>المختبرات المرسل لها</th><th>أجور الطبيب الفاحص</th><th>الصافي زائد القمه</th><th>القمه</th><th>الصافي بدون القمه</th></tr></thead><tbody>{% set qm=namespace(a=0) %}
{% for day,vs,gs,t in days %}<tr><td class="w" dir="ltr">{{day}}</td><td>{{wd(day)}}</td>{% if vs or gs %}<td>{{money(t.paid)}}</td><td>{{money(t.vexp+t.gexp)}}</td><td>{% for n,a in t.labs.items() %}{{n}}: {{money(a)}}{% if not loop.last %} | {% endif %}{% else %}—{% endfor %}</td><td>{% for n,a in t.ex.items() %}{{n}}: {{money(a)}}{% if not loop.last %} | {% endif %}{% else %}—{% endfor %}</td>{% set q=namespace(a=0) %}{% for v in vs if v.center and 'القم' in v.cref %}{% set q.a=q.a+v.paid %}{% endfor %}{% set qm.a=qm.a+q.a %}<td><b>{{money(t.net)}}</b></td><td>{{money(q.a)}}</td><td>{{money(t.net-q.a)}}</td>{% else %}<td colspan="7" class="off">المختبر في عطلة</td>{% endif %}</tr>
{% else %}<tr><td colspan="9">لا توجد بيانات.</td></tr>{% endfor %}</tbody>
<tfoot><tr><td colspan="2">المجموع الكلي</td><td>{{money(month.paid)}}</td><td>{{money(month.vexp+month.gexp)}}</td>
<td>{% for n,a in labs.items() %}<div>{{n}}: {{money(a)}}</div>{% endfor %}<div class="sm">المجموع: {{money(month.sent)}}</div></td>
<td>{% for n,a in examiners.items() %}<div>{{n}}: {{money(a[0]+a[1])}}</div>{% endfor %}<div class="sm">المجموع: {{money(month.fees+leave)}}</div></td>
<td class="final">{{money(month.net-leave)}}</td><td>{{money(qm.a)}}</td><td>{{money(month.net-leave-qm.a)}}</td></tr></tfoot></table>{% if month.sent %}<h3 style="margin-top:10px">المختبرات المرسل لها</h3><table class="flow"><thead><tr><th>المختبر</th><th>الحساب النهائي</th></tr></thead><tbody>{% for n,a in labs.items() %}<tr><td>{{n}}</td><td>{{money(a)}}</td></tr>{% endfor %}</tbody><tfoot><tr><td>المجموع</td><td class="final">{{money(month.sent)}}</td></tr></tfoot></table>{% endif %}</div>
<div class="side">{% if senders %}<div><h3>المختبرات المرسِلة لنا</h3><table class="flow" data-t="senders"><thead><tr><th>ت</th><th>المختبر / الجهة</th><th>عدد المرضى</th><th>الحساب النهائي</th></tr></thead><tbody>
{% for n,k,a in senders %}<tr><td>{{loop.index}}</td><td>{{n}}</td><td>{{k}}</td><td>{{money(a)}}</td></tr>{% endfor %}</tbody>
<tfoot><tr><td colspan="2">المجموع</td><td>{{senders|sum(attribute=1)}}</td><td class="final">{{money(senders|sum(attribute=2))}}</td></tr></tfoot></table></div>{% endif %}
<div style="break-inside:avoid"><h3>عدد التحاليل ومبالغها لهذا الشهر</h3>
<table class="flow tt" data-t="tests"><thead><tr><th>ت</th><th>اسم التحليل</th><th>العدد</th><th>المبلغ الكلي</th></tr></thead><tbody>
{% for n,k,a in trows %}<tr><td>{{loop.index}}</td><td>{{n}}</td><td>{{k}}</td><td>{{money(a)}}</td></tr>{% else %}<tr><td colspan="4">لا توجد تحاليل.</td></tr>{% endfor %}</tbody>
<tfoot><tr><td colspan="2">المجموع</td><td>{{trows|sum(attribute=1)}}</td><td class="final">{{money(trows|sum(attribute=2))}}</td></tr></tfoot></table>
<div class="sm" style="font-size:9px;color:#64748b">مبلغ كل تحليل = حصته من وارد زيارته (بنسبة سعره)، لذلك مجموع هذا الجدول يطابق المجموع الكلي للوارد.</div></div></div></div>
<table class="sum v520_eq" style="break-inside:avoid"><tr><td>الوارد</td><td>{{money(month.paid)}}</td></tr><tr><td>− المختبرات المرسل لها</td><td>{{money(month.sent)}}</td></tr><tr><td>− الصرفيات</td><td>{{money(month.vexp+month.gexp)}}</td></tr><tr><td>− أجور الأطباء الفاحصين</td><td>{{money(month.fees+leave)}}</td></tr><tr class="net"><td>= الصافي زائد القمه</td><td>{{money(month.net-leave)}}</td></tr><tr><td>منه على مختبر القمه</td><td>{{money(qm.a)}}</td></tr><tr class="net"><td>الصافي بدون القمه</td><td>{{money(month.net-leave-qm.a)}}</td></tr></table>
<script>(function(){
const OV={{mc|tojson}},MK={{mkey|tojson}};
const num=t=>{const s=t.replace(/,/g,'').trim();return /^-?\\d+(\\.\\d+)?$/.test(s)?+s:null};
const put=(c,v)=>{(c.querySelector('b')||c).textContent=v};
const fmt=x=>Math.round(x).toLocaleString('en-US');
document.querySelectorAll('.msum table[data-t]').forEach(tb=>{
 const t=tb.dataset.t,kc=t==='days'?0:1,delta={};
 const tag=(c,row,i)=>{const k='mc|'+MK+'|'+t+'|'+row+'|'+i;c.dataset.k=k;c.classList.add('e');return OV[k]};
 [...tb.tBodies[0].rows].forEach(r=>{if(r.cells.length<3||r.querySelector('[colspan]'))return;
  const row=r.cells[kc].textContent.trim();
  [...r.cells].forEach((c,i)=>{if(i<=kc)return;const v=tag(c,row,i);if(v===undefined)return;
   const a=num(c.textContent),b=num(v);put(c,b===null?v:fmt(b));if(a===null||b===null)return;delta[i]=(delta[i]||0)+b-a;
   if(t==='days'&&(i===2||i===3)){const net=r.cells[6],d=(i===2?1:-1)*(b-a);put(net,fmt((num(net.textContent)||0)+d));delta[6]=(delta[6]||0)+d;const nq=r.cells[8];put(nq,fmt((num(nq.textContent)||0)+d));delta[8]=(delta[8]||0)+d}if(t==='days'&&i===7){const nq=r.cells[8];put(nq,fmt((num(nq.textContent)||0)-(b-a)));delta[8]=(delta[8]||0)-(b-a)}})});
 let col=0;[...tb.tFoot.rows[0].cells].forEach(c=>{const i=col;col+=c.colSpan;if(c.querySelector('div')||c.colSpan>1)return;
  const a=num(c.textContent);if(delta[i]&&a!==null)put(c,fmt(a+delta[i]));
  const v=tag(c,'__total',i);if(v!==undefined)put(c,v)});
});
})()</script>
<script>(function(){const g=document.querySelector('.msum'),s=document.querySelector('#lay select'),w=g.parentElement,b=document.body;
try{s.value=localStorage.getItem('lisMonthLay')||''}catch(e){}
const set=()=>{g.className='msum '+s.value;try{localStorage.setItem('lisMonthLay',s.value)}catch(e){}};s.onchange=set;set();
const fit=()=>{b.style.zoom=1;w.style.width='748px';let z=1;for(let i=0;i<4;i++){z=Math.min(1,1060/w.offsetHeight);w.style.width=748/z+'px'}z=Math.min(z,1060/w.offsetHeight);b.style.zoom=z};
addEventListener('beforeprint',fit);addEventListener('afterprint',()=>{b.style.zoom=1;w.style.width=''});
{% if not ui %}addEventListener('load',fit);{% endif %}})()</script>{% endif %}
{% endif %}</div>
<script>
const HIDE={{hide|tojson}},PEND={};
function dropCols(list){const by=new Map();list.forEach(th=>{const tb=th.closest('table');let i=0;for(const x of th.parentElement.cells){if(x===th)break;i+=x.colSpan}if(!by.has(tb))by.set(tb,[]);by.get(tb).push(i)});
 by.forEach((ix,tb)=>ix.sort((a,b)=>b-a).forEach(idx=>{for(const r of tb.rows){let p=0;for(const c of [...r.cells]){const s=c.colSpan;if(idx>=p&&idx<p+s){if(s===1)c.style.display='none';else c.colSpan=s-1}p+=s}}}))}
function dropRow(td){td.parentElement.style.display='none'}
dropCols([...document.querySelectorAll('th[data-o]')].filter(th=>HIDE.includes('th|'+th.dataset.o)));
document.querySelectorAll('table.sum tr').forEach(r=>{if(HIDE.includes('row|'+r.cells[0].textContent.trim()))dropRow(r.cells[0])});
</script>
<script>
const money=x=>Math.round(x).toLocaleString('en-US');
{% if ui %}
function tab(t){document.body.classList.toggle('tab-exp',t==='exp');document.querySelectorAll('section,nav a').forEach(e=>e.classList.toggle('on',(e.id||e.dataset.t)===t));try{localStorage.accTab=t}catch(e){}}
let st;try{st=localStorage.accTab}catch(e){}
tab(location.hash.slice(1)||{% if kind %}"name"{% else %}st||"view"{% endif %});
function url(x){return '/accounts/pdf?p={{p}}&kind={{kind}}&name={{name|urlencode}}&sd={{sd}}&sa={{sa}}&il='+(document.getElementById('il').checked?1:0)+'&o='+document.getElementById('o').value+'&'+x}
let editing=false;
function pdf(x){if(editing)return alert('احفظ التعديلات أولاً');if(x&&{{local|tojson}})fetch(url(x)+'&app=1').then(r=>{if(r.status!==204)alert('تعذّر فتح الملف ببرنامج الـPDF')});else window.open(url(x))}
function addX(){document.querySelectorAll('th[data-o],table.sum td:first-child').forEach(c=>{if(c.querySelector('.x'))return;const b=document.createElement('b');b.className='x';b.textContent=' ✕';b.title='حذف من التقرير';b.contentEditable=false;b.style.cssText='color:#dc2626;cursor:pointer';
 b.onclick=ev=>{ev.stopPropagation();ev.preventDefault();if(c.tagName==='TH'){PEND['th|'+c.dataset.o]='1';dropCols([c])}else{PEND['row|'+c.childNodes[0].textContent.trim()]='1';dropRow(c)}};c.appendChild(b)})}
function edit(){editing=true;addX();document.getElementById('bs').hidden=false;document.getElementById('be').hidden=true;document.querySelectorAll('.e').forEach(c=>{c.contentEditable=true;c.dataset.old=c.innerText})}
async function save(){const d={};document.querySelectorAll('[data-old]').forEach(c=>{if(c.innerText!==c.dataset.old)d[c.dataset.k]=c.innerText.replace(/ ?✕/g,'').trim()});Object.keys(PEND).forEach(k=>d['hide|'+k]='1');
 await fetch('/accounts/edit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)});location.reload()}
function dayOpen(x){if(!x)return alert('اختر اليوم أولاً');if(typeof editing!=='undefined'&&editing)return alert('احفظ التعديلات أولاً');location.href='/accounts?p='+x}
function dayPdf(x){if(!x)return alert('اختر اليوم أولاً');window.open('/accounts/pdf?view=1&p='+x+'&il='+(il.checked?1:0)+'&o='+o.value)}
async function share(){if(editing)return alert('احفظ التعديلات أولاً');
 const b=await (await fetch(url(''))).blob(),f=new File([b],'{{fname}}',{type:'application/pdf'});
 if(navigator.canShare&&navigator.canShare({files:[f]})){try{return await navigator.share({files:[f]})}catch(e){if(e.name==='AbortError')return}}
 const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download=f.name;a.click();
 alert('تنزّل الملف. افتح الواتساب وأرفقه بالمحادثة.');window.open('https://web.whatsapp.com')}
{% else %}
// تقسيم الجداول على الأوراق مع مجموع لكل ورقة
const H={{H}},W={{W}},SH=document.querySelector('.sheet');
function fit(min){for(let z=1;z>=min-.001;z-=.02){SH.style.width=(W/z)+'px';if(SH.scrollHeight*z<=H-6){SH.style.zoom=z;return true}}SH.style.width='';return false}
if(!fit({{'0.45' if (not kind and p|length!=10) else '0.6'}})){let used=0;
for(const el of [...SH.children]){
 if(el.tagName==='SCRIPT'||el.classList.contains('msum'))continue;
 const h=el.offsetHeight+10;
 if(!el.classList.contains('paged')){if(used+h>H){const v=el.previousElementSibling,k=v&&v.tagName==='H3'?v:el;k.classList.add('brk');used=k===el?0:k.offsetHeight+10}used+=h;continue}
 const head=el.tHead,foot=el.tFoot.rows[0],rows=[...el.tBodies[0].rows],hs=rows.map(r=>r.offsetHeight);
 const extra=head.offsetHeight+foot.offsetHeight*2+10;
 const pv=el.previousElementSibling;
 if(used+extra+(hs[0]||0)>H&&pv&&pv.tagName==='H3'){pv.classList.add('brk');used=pv.offsetHeight+10}
 const pages=[[]];let u=used+extra;
 rows.forEach((r,i)=>{if(u+hs[i]>H){if(!pages.at(-1).length)pages.pop();pages.push([]);u=extra}pages.at(-1).push(r);u+=hs[i]});
 const fresh=used+extra+(hs[0]||0)>H;
 pages.forEach((list,i)=>{const t=el.cloneNode(false);if(i||fresh)t.classList.add('brk');t.append(head.cloneNode(true));
  const body=t.createTBody();list.forEach(r=>body.append(r));
  const sub=foot.cloneNode(true);sub.className='tot';sub.cells[0].textContent='مجموع هذه الورقة';
  sub.querySelectorAll('[data-s]').forEach(c=>{const k=c.dataset.s;let s=0;list.forEach(r=>{const x=r.querySelector('[data-s="'+k+'"]');if(x)s+=+x.dataset.v});c.textContent=money(s)+(k==='n'?' فحص':'')});
  body.append(sub);if(i===pages.length-1&&pages.length>1){const g=foot.cloneNode(true);g.className='tot';body.append(g)}
  el.before(t)});
 el.remove();used=u;
}}
{% endif %}
</script>{% if ui %}<script>(function(){
var f=[...document.querySelectorAll('#view>form')];if(f.length){var s=document.createElement('select');f.forEach((x,i)=>{var l=[...x.querySelectorAll('label')].map(e=>e.firstChild.textContent.trim());s.add(new Option(l[0]==='من'?'من – إلى':l[0]==='من شهر'?'عدة أشهر':l[0],i))});
function show(){f.forEach((x,i)=>x.style.display=i==s.value?'':'none')}s.onchange=show;f[0].before(s);s.value=Math.min(1,f.length-1);show()}
var more=['leave','off','set'].map(t=>document.querySelector('nav a[data-t="'+t+'"]')).filter(Boolean);if(more.length){var m=document.createElement('a');m.textContent='المزيد ▾';var o=false;function h(){more.forEach(a=>a.style.display=o||a.classList.contains('on')?'':'none')}m.onclick=()=>{o=!o;h()};more[0].parentNode.append(m,...more);h()}
var b=[...document.querySelectorAll('header button')].find(x=>x.textContent.trim()==='تنزيل PDF');if(b)b.className='main'})()</script>{% endif %}{% if ui %}<style id="acc477">@media screen{
.ui header{gap:8px;flex-wrap:wrap;border-radius:12px}.ui header>div{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.ui header button,.ui header select{min-height:36px;border-radius:8px;cursor:pointer}
.ui header button[onclick="pdf('')"]{font-weight:700;box-shadow:0 0 0 2px #fff}
.ui .tiles{display:flex;flex-wrap:wrap;gap:8px}.ui .tiles div{flex:1 1 150px;border-radius:10px;gap:8px}.ui .tiles b{font-size:21px;font-variant-numeric:tabular-nums;direction:ltr}
.ui .tiles div.neg,.ui td.neg{background:#fee2e2!important;color:#b91c1c!important}.ui .tiles div.neg b{color:#b91c1c!important}
.ui .cap{font-weight:700;color:#205072;margin-top:8px}
.ui nav{position:sticky;top:0;z-index:5;border-radius:10px;gap:4px;flex-wrap:wrap}.ui nav a{padding:8px 16px;border-radius:8px;cursor:pointer}.ui nav a:hover{background:#dbeafe}
.ui section form{align-items:center;gap:8px}
.ui input:focus,.ui select:focus{outline:3px solid #38bdf8}
.ui .cap{margin:4px 0 2px;font-size:13px}.ui .tiles{margin:2px 0!important}.ui .tiles div{padding:3px 10px!important;border-top-width:2px}.ui .tiles b{font-size:18px!important}
.ui header{padding:3px 12px!important}.ui .qs{margin:4px 0!important}.ui .qs a{font-size:12px}.ui nav{margin:4px 0}.ui section form{margin:2px 0}
.ui .act{gap:6px;row-gap:6px}}</style>
<script>addEventListener('DOMContentLoaded',function(){document.querySelectorAll('.ui tr').forEach(function(r){if(r.textContent.indexOf('الصافي')<0||r.cells.length>2)return;[].forEach.call(r.cells,function(c){if(/^\\s*(-\\s?[\\d,]+|[\\d,]+\\s?-)\\s*$/.test(c.textContent))[].forEach.call(r.cells,function(x){x.classList.add('neg')})})})})</script>
<style>.ui details.more{display:inline-block;position:relative}.ui details.more>summary{cursor:pointer;border:1px solid #205072;border-radius:8px;padding:7px 16px;color:#205072;font-weight:700}.ui details.more>div{position:absolute;bottom:calc(100% + 6px);inset-inline-end:0;background:#fff;border:1px solid #205072;border-radius:10px;padding:8px;display:flex;flex-direction:column;gap:6px;min-width:220px;z-index:30;box-shadow:0 6px 20px #0003}</style>
<script>addEventListener('load',function(){var c=document.querySelectorAll('.ui .cap'),n=c[1]&&c[1].nextElementSibling;if(n){var x=document.createElement('details'),y=document.createElement('summary');y.textContent='📅 '+c[1].textContent;y.style.cssText='cursor:pointer;font-weight:700;color:#205072';c[1].before(x);x.append(y,n);c[1].style.display='none'}var a=document.querySelector('.ui .act');if(!a)return;var m=[].filter.call(a.querySelectorAll('button'),function(b){var t=b.textContent.trim();return t==='Excel'||t==='طباعة PDF'||t.indexOf('بالواتساب')>-1||t.indexOf('تقرير الأطباء')===0||t.indexOf('لكل طبيب')>-1});if(!m.length)return;var d=document.createElement('details');d.className='more';d.innerHTML='<summary>المزيد ▴</summary><div></div>';a.appendChild(d);m.forEach(function(b){d.lastChild.appendChild(b)})})</script>
<style>/* v490: كل أزرار التصدير بمكان واحد مقسمة — نقل فقط، ما ينمسح شي */
.ui .act.xbar{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:8px;margin:8px 0}
.xbar fieldset{display:flex;flex-wrap:wrap;gap:6px;align-items:center;align-content:flex-start;margin:0;min-width:0;border:1px solid #cbd5e1;border-radius:10px;padding:6px 10px 10px;background:#f8fafc}
.xbar legend{font-weight:700;color:#205072;padding:0 6px}
.ui .act.xbar button{padding:6px 12px}
.xbar select{max-width:100%}
.xbar label.ck{flex-direction:row;color:#475569}
@media print{.ui .act.xbar{display:none}}</style>
<script>addEventListener('load',function(){
var a=document.querySelector('.ui .act');if(!a)return;
function box(t){var f=document.createElement('fieldset'),l=document.createElement('legend');l.textContent=t;f.appendChild(l);return f}
var per=box('طباعة وإرسال هذه الفترة'),doc=box('الأطباء الفاحصين'),day=box('يوم محدد'),other=box('أخرى');
var g=[].filter.call(document.querySelectorAll('.ui header .grp'),function(x){return x.querySelector('#o')})[0];
if(g){[].slice.call(g.children).forEach(function(c){if(c.tagName!=='EM')per.appendChild(c)});g.remove()}
var m=a.querySelector('details.more');
var items=[].slice.call(a.children).filter(function(c){return c!==m}).concat(m?[].slice.call(m.lastChild.children):[]);
items.forEach(function(c){
var k=(c.getAttribute('onclick')||'')+(c.getAttribute('onchange')||'');
if(c.classList.contains('dayb'))day.appendChild(c);
else if(k.indexOf('allPdf')>-1||k.indexOf('allFiles')>-1||k.indexOf("'exam'")>-1)doc.appendChild(c);
else if(k.indexOf('pdf(')>-1||k.indexOf('share(')>-1||k.indexOf('xl(')>-1||k.indexOf('xopen(')>-1)per.appendChild(c);
else other.appendChild(c)});
if(m)m.remove();
[per,doc,day,other].forEach(function(f){if(f.children.length>1)a.appendChild(f)});
a.classList.add('xbar');
var fs=[].slice.call(a.querySelectorAll(':scope>fieldset'));if(!fs.length)return;
var b=document.createElement('button');b.type='button';var open=false;try{open=localStorage.getItem('v496-acc')==='1'}catch(e){}
function paint(){fs.forEach(function(f){f.style.display=open?'':'none'});b.textContent=(open?'▼ إخفاء ':'▲ ')+'الطباعة والإرسال والتقارير';b.setAttribute('aria-expanded',open)}
b.onclick=function(){open=!open;paint();try{localStorage.setItem('v496-acc',open?'1':'')}catch(e){}};paint();a.insertBefore(b,a.firstChild)})</script>
{% endif %}"""

def lis(name):
    """دالة من app.py (فتح الـPDF ببرنامج الجهاز)، أو None."""
    return getattr(sys.modules.get(current_app.import_name), name, None)

def pdf_in_program(resp):
    """أي PDF يُفتح للعرض من جهاز المختبر نفسه يروح لبرنامج الـPDF بدل المتصفح."""
    try:
        app_call = request.args.get("app") == "1"
        cd = resp.headers.get("Content-Disposition", "")
        if (resp.status_code != 200 or resp.mimetype != "application/pdf" or cd.startswith("attachment")
                or not (app_call or request.headers.get("Sec-Fetch-Dest") == "document")):
            return resp
        local, launch = lis("_v88_is_local_request"), lis("_v208_open_pdf")
        if not (local and launch and local()):
            return resp
        name = parse_options_header(cd)[1].get("filename") or "report.pdf"
        out = Path(tempfile.gettempdir(), "lis_pdf", re.sub(r'[\\/:*?"<>|]', "-", name))
        out.parent.mkdir(exist_ok=True)
        resp.direct_passthrough = False
        data = resp.get_data()
        try: out.write_bytes(data)
        except PermissionError:  # نفس الملف مفتوح حالياً
            out = out.with_name(f"{out.stem}_{time.strftime('%H%M%S')}.pdf"); out.write_bytes(data)
        launch(str(out))
        if app_call:
            return current_app.response_class(status=204)
        return current_app.response_class("<meta charset=utf-8><body dir=rtl>انفتح الملف ببرنامج الـPDF"
            "<script>if(history.length>1)history.back();else window.close()</script>", mimetype="text/html")
    except Exception:
        current_app.logger.exception("pdf_in_program")
        return resp

def quick_ranges():
    """(العنوان، من_إلى) بأشهر كاملة تنتهي بالشهر الحالي."""
    t = date.today()
    end = t.replace(day=monthrange(t.year, t.month)[1])
    out = []
    for label, n in (("هذا الشهر", 1), ("3 أشهر", 3), ("6 أشهر", 6), ("سنة", 12)):
        y, m = divmod(t.year * 12 + t.month - n, 12)
        out.append((label, f"{date(y, m + 1, 1)}_{end}"))
    return out

def norm(x):
    """م.القمه = م. القمة = مختبر القمة"""
    x = re.sub("[أإآ]", "ا", short_lab((x or "").strip())).replace("ة", "ه").replace("ى", "ي")
    return re.sub(r"[\s.]", "", x)

def people(v):
    return {"exam": [f[0] for f in v["fees"]], "ref": [v["ref"]], "lab": [s[0] for s in v["sent"]]}

def build(p, kind="", name="", ui=False):
    """يرجّع (html, بصمة المحتوى)."""
    db = db_open()
    visits, general = load(db, p)
    lo, hi = span(p)
    leaves = {}
    for r in db.execute("SELECT * FROM acc_leave"):
        r = {**dict(r), "doctor": sd(r["doctor"])}
        y, m = map(int, r["month"].split("-"))
        if lo <= f'{r["month"]}-01' and hi >= f'{r["month"]}-{monthrange(y, m)[1]}':
            leaves[r["doctor"]] = leaves.get(r["doctor"], 0) + r["amount"]
    every = sorted({n for v in visits for group in people(v).values() for n in group if n})
    if name:
        # تلقائي: فاحص، ثم مرسِل، ثم مختبر أرسلنا له
        found = [(k, n) for k in ([kind] if kind else ["exam", "ref", "lab"])
                 for v in visits for n in people(v)[k] if n and norm(n) == norm(name)]
        if found:
            kind, name = found[0]
        else:
            kind = kind or "ref"
    il = request.values.get("il") != "0"
    if not il:
        leaves = {}
    o = "p" if request.values.get("o") == "p" else "l"
    c = dict(il=int(il), sd=int(request.values.get("sd") == "1"), sa=int(request.values.get("sa") == "1"), o=o, orient="portrait" if o == "p" else "landscape", W=720 if o == "p" else 1045, H=1035 if o == "p" else 700, p=p, kind=kind, name=name, ui=ui, kinds=KINDS, today=date.today().isoformat(),
             money=lambda x: f"{x:,.0f}", wd=lambda s: DAYS[date.fromisoformat(s).weekday()])
    try:
        import lis_rates
        alias = lis_rates.sent_names(db, short_lab, short_names(db))
    except Exception:
        alias = {}
    c["al"] = lambda lab, test: alias.get((lab, test), test)
    if kind:
        rows, names = [], set()
        for v in visits:
            if kind == "ref":
                items = [(v["ref"], v["tests"], v["paid"], v["n"], "paid")]
            else:
                src = [(f[0], f[1], f[2]) for f in v["fees"]] if kind == "exam" else v["sent"]
                items = [(who, test, amount, 1, f"{'fee' if kind == 'exam' else 'sent'}|{who}|{test}") for who, test, amount in src]
            for who, test, amount, n, key in items:
                names.add(who)
                if norm(who) == norm(name):
                    rows.append((v["day"], v["full_name"], v["age_t"], alias.get((who, test), test) if kind == "lab" else test, amount, v["id"], n, f'{v["id"]}|{key}'))
        parts = rows
        if kind == "exam":
            g = {}
            for r in rows:
                if r[5] in g:
                    o = g[r[5]]
                    g[r[5]] = o[:3] + (o[3] + "+" + r[3], o[4] + r[4], o[5], o[6] + 1, o[7])
                else:
                    g[r[5]] = r
            rows = [r[:3] + (r[3].replace(", ", "+"),) + r[4:] for r in g.values()]
        tc = {}
        if kind == "ref":
            mine = {r[5] for r in rows}
            tc = {n: (k, amt) for n, k, amt in test_table([v for v in visits if v["id"] in mine])[0]}
        else:
            for r in parts:
                k, amt = tc.get(r[3], (0, 0))
                tc[r[3]] = (k + 1, amt + r[4])
        c["ncount"] = sorted(((n, k, amt) for n, (k, amt) in tc.items()), key=lambda x: (-x[1], x[0]))
        c.update(rows=rows, names=every, total=sum(r[4] for r in rows),
                 leave=leaves.get(name, 0) if kind == "exam" else 0, title=f"كشف {name} — " + p.replace("_", " إلى "))
    else:
        days = []
        off = [r[0] for r in db.execute("SELECT day FROM acc_holiday WHERE day BETWEEN ? AND ? ORDER BY day", span(p))]
        c["off"] = off
        for day in sorted({v["day"] for v in visits} | {g["day"] for g in general} | (set(off) if len(p) != 10 else set())):
            vs = [v for v in visits if v["day"] == day]
            gs = [g for g in general if g["day"] == day]
            t = totals(vs, gs)
            t["labs"] = {}
            t["cen"] = {}
            for v in vs:
                if v["center"]:
                    t["cen"][v["cref"]] = t["cen"].get(v["cref"], 0) + v["paid"]
            for v in vs:
                for l, _, cost in v["sent"]:
                    t["labs"][l] = t["labs"].get(l, 0) + cost
            days.append((day, vs, gs, t))
        labs, ex, cen = {}, {n: [0, a] for n, a in leaves.items()}, {}
        for v in visits:
            if v["center"]:
                cen[v["cref"]] = cen.get(v["cref"], 0) + v["paid"]
        for v in visits:
            for l, _, cost in v["sent"]:
                labs[l] = labs.get(l, 0) + cost
            for doc, _, fee in v["fees"]:
                ex.setdefault(doc, [0, 0])[0] += fee
        senders = {}
        for v in visits:
            if v["center"]:
                s = senders.setdefault(norm(v["center"]), {"names": [], "n": 0, "sum": 0})
                s["names"].append(v["cref"])
                s["n"] += 1
                s["sum"] += v["paid"]
        c["senders"] = sorted(((max(set(s["names"]), key=s["names"].count), s["n"], s["sum"]) for s in senders.values()), key=lambda r: (-r[2], -r[1]))
        c.update(trows=[r for r in test_table(visits)[0] if not request.values.get('test','').strip() or request.values['test'].strip().lower() in r[0].lower()], tfilter=request.values.get('test','').strip(), days=days, month=totals(visits, general), labs=labs, cen=cen, examiners=ex, count=len(visits),
                 leave=sum(leaves.values()), names=every,
                 title=("الحسابات اليومية " if len(p) == 10 else "الحسابات الشهرية " if len(p) == 7 else "حسابات الفترة ") + p.replace("_", " إلى "))
    t = totals(visits, general)
    c.update(tiles=[("الوارد", t["paid"]), ("الصرفيات", t["vexp"] + t["gexp"]), ("المختبرات المرسل لها", t["sent"]),
                    ("أجور الفاحصين", t["fees"] + sum(leaves.values())),
                    ("الصافي", t["net"] - sum(leaves.values()))],
             doctors=[sd(r[0]) for r in db.execute("SELECT name FROM examining_doctors_list ORDER BY sort_order")])
    c["xkinds"] = sorted({"نقل", "مواد وكتات", "رواتب", "إيجار", "كهرباء", "صيانة", "أخرى"} | {r[0] for r in db.execute("SELECT kind FROM acc_expense") if r[0]})
    alerts, spell = [], {}
    for v in visits:
        who = f'{v["day"]} — {v["full_name"]}: '
        if not v["paid"]: alerts.append((v["id"], who + "المبلغ صفر"))
        if any(not x[2] for x in v["sent"]): alerts.append((v["id"], who + "تحليل مرسل بلا سعر"))
        if v["nofee"]: alerts.append((v["id"], who + "تحليل فحص بلا طبيب فاحص أو بلا أجر"))
        if v["ref"]:
            key = re.sub("[أإآ]", "ا", v["ref"]).replace("ة", "ه").replace("ى", "ي").replace(" ", "")
            spell.setdefault(key, set()).add(v["ref"])
    alerts += [(0, "اسم مكتوب بأكثر من شكل: " + " / ".join(sorted(x))) for x in spell.values() if len(x) > 1]
    due, pays, stamp = {}, [], ""
    if len(p) == 7:
        for v in visits:
            for l, _, cost in v["sent"]: due[("lab", l)] = due.get(("lab", l), 0) + cost
            for doc, _, fee in v["fees"]: due[("exam", doc)] = due.get(("exam", doc), 0) + fee
        for doc, amount in leaves.items(): due[("exam", doc)] = due.get(("exam", doc), 0) + amount
        done = {(r["kind"], sd(r["name"]) if r["kind"] == "exam" else r["name"]): r for r in db.execute("SELECT * FROM acc_paid WHERE month=?", (p,))}
        for (kd, nm), amount in sorted(due.items()):
            r = done.get((kd, nm))
            pays.append(dict(kind=kd, name=nm, due=amount, paid=r["amount"] if r else 0, on=r["paid_on"] if r else ""))
        r = done.get((kind, name))
        if r:
            rest = due.get((kind, name), 0) - r["amount"]
            stamp = f'✓ مسدَّد بتاريخ {r["paid_on"]}' + (f' — الباقي {rest:,.0f}' if rest > 0 else "")
        c["tiles"] = c["tiles"] + [("بعد بذمتك", sum(max(x["due"] - x["paid"], 0) for x in pays))]
    if ui:
        q = lambda sql: sorted({short_lab(r[0]) for r in db.execute(sql) if r[0]})
        rs = ref_shortener(db)
        c["parties"] = [("ref", "مختبرات ترسل لنا", sorted({rs(r[0], "") for r in db.execute("SELECT name FROM referral_centers") if r[0]})),
                        ("lab", "مختبرات نرسل لها", q("SELECT DISTINCT forwarded_lab_name FROM order_tests")),
                        ("exam", "الأطباء الفاحصون", sorted({sd(x) for x in c["doctors"]} | {f[0] for v in visits for f in v["fees"]}))]
    if ui and len(p) == 10:
        mv, mg = load(db, p[:7])
        lv = {sd(r["doctor"]): r["amount"] for r in db.execute("SELECT * FROM acc_leave WHERE month=?", (p[:7],))} if il else {}
        mt, owe = totals(mv, mg), {}
        for v in mv:
            for l, _, cost in v["sent"]: owe[("lab", l)] = owe.get(("lab", l), 0) + cost
            for doc, _, fee in v["fees"]: owe[("exam", doc)] = owe.get(("exam", doc), 0) + fee
        for doc, amount in lv.items(): owe[("exam", doc)] = owe.get(("exam", doc), 0) + amount
        got = {(r["kind"], sd(r["name"]) if r["kind"] == "exam" else r["name"]): r["amount"] for r in db.execute("SELECT * FROM acc_paid WHERE month=?", (p[:7],))}
        c["mtiles"] = [("الوارد", mt["paid"]), ("الصرفيات", mt["vexp"] + mt["gexp"]), ("المختبرات المرسل لها", mt["sent"]),
                       ("أجور الفاحصين", mt["fees"] + sum(lv.values())), ("الصافي", mt["net"] - sum(lv.values())),
                       ("بعد بذمتك", sum(max(a - got.get(k, 0), 0) for k, a in owe.items()))]
    c.setdefault("mtiles", [])
    have = {r.rule for r in current_app.url_map.iter_rules()}
    c["oldr"] = [(u, n) for u, n in (("/reports/quarterly", "ربع سنوي"), ("/reports/quarter", "ربع سنوي"), ("/reports/half-year", "نصف سنوي"), ("/reports/annual", "سنوي")) if u in have]
    c["local"] = bool(ui and lis("_v88_is_local_request") and lis("_v88_is_local_request")())
    c.setdefault("off", [])
    c.update(lastm=last_done_month(), years=sorted({r[0][:4] for r in db.execute("SELECT substr(created_at,1,10) FROM visits WHERE created_at IS NOT NULL")} | {str(date.today().year)}, reverse=True), quick=quick_ranges(), alerts=alerts, pays=pays, stamp=stamp)
    eov = dict(db.execute("SELECT k, val FROM acc_edit").fetchall())
    c["hide"] = [k[5:] for k, v in eov.items() if k.startswith("hide|") and v]
    c["tkey"] = f"title|{p}|{kind}|{name}"
    c["mkey"] = lo[:7] if lo[:7] == hi[:7] else p
    c["mc"] = {k: v for k, v in eov.items() if k.startswith(f"mc|{c['mkey']}|")}
    import lis_acc_plus
    xm = p[:7]
    c.update(xm=xm, xlist=[dict(x) for x in db.execute("SELECT * FROM acc_expense WHERE substr(day,1,7)=? ORDER BY day DESC, id DESC", (xm,))],
             exlist=sorted({f[0] for v in visits for f in v["fees"]} | set(leaves)))
    sp = shown(db, p)
    auto = default_title(p if len(p) == 7 else sp, kind, name, c["title"])
    if len(p) == 7 and sp != p and not kind:
        e = date.fromisoformat(sp.split("_")[1])
        auto = auto.replace(" لمختبر", f" لغاية {e.day:02d}/{e.month:02d}/{e.year} لمختبر")
    if kind:
        auto = auto.replace(p.replace("_", " إلى "), sp.replace("_", " إلى "))
    c["shown"] = sp if len(p) != 7 else p
    if kind == "exam":
        auto = lis_acc_plus.doctor_title(db, p if len(p) == 7 else sp, name, c.get("leave"))
    c["full_title"] = eov.get(c["tkey"]) or auto
    sig = hashlib.sha1(apply_th(render_template_string(PAGE, **{**c, "ui": False, "today": ""}), eov, False).encode()).hexdigest()
    c.update(folder=str(folder(db)), changed=False, fname=target(db, p, kind, name).name,
             hbg=d.get_setting(db, "acc_hdr_bg", "") or "#205072", hfg=d.get_setting(db, "acc_hdr_fg", "") or "#ffffff",
             hbtn=d.get_setting(db, "acc_btn_fg", "") or "#205072")
    if ui and not kind:
        f = target(db, p)
        c["changed"] = f.exists() and state(db).get(f.name, sig) != sig
    db.commit()
    out = apply_th(render_template_string(PAGE, **c), eov, ui)
    if ui:
        out += lis_acc_plus.UI + lis_acc_plus.JS.replace("{{P}}", p).replace("{{K}}", kind).replace("{{N}}", quote(name))
    return out, sig

def folder(db):
    return Path(d.get_setting(db, "accounts_folder", "") or Path.home() / "Documents" / "ملفات الحسابات")

def target(db, p, kind="", name=""):
    folder_month = p[:7]
    if len(p) != 7:
        p = shown(db, p)
    if len(p) == 10: when = "-".join(p.split("-")[::-1])
    elif len(p) == 7: when = f"{MONTHS[int(p[5:7]) - 1]} {p[:4]}"
    else: when = "من " + p.replace("_", " إلى ")
    what = {"exam": "كشف الفاحص", "ref": "كشف", "lab": "كشف مرسل إلى"}.get(kind)
    base = f"{what} {name} - {when}" if kind else f"حسابات {'يوم' if len(p) == 10 else 'شهر' if len(p) == 7 else 'فترة'} {when}"
    return folder(db) / folder_month / (re.sub(r'[\\/:*?"<>|]', "-", base) + ".pdf")

def state(db):
    f = folder(db) / ".state.json"
    return json.loads(f.read_text("utf-8")) if f.exists() else {}

def browser():
    paths = [os.environ.get("LIS_BROWSER"), shutil.which("msedge"), shutil.which("chrome"), shutil.which("chromium")]
    for root in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        for tail in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
            paths.append(os.path.join(os.environ.get(root, ""), tail))
    found = next((x for x in paths if x and os.path.isfile(x)), None)
    if not found:
        raise RuntimeError("لم أجد متصفح Edge أو Chrome لتوليد PDF")
    return found

def save_pdf(p, kind="", name="", copy=False):
    with LOCK:
        html, sig = build(p, kind, name)
        db = db_open()
        out = target(db, p, kind, name)
        if copy:
            out = out.with_name(f"{out.stem}_{time.strftime('%H%M%S')}.pdf")
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            src, pdf = Path(tmp, "a.html"), Path(tmp, "a.pdf")
            src.write_text(html, "utf-8")
            subprocess.run([browser(), "--headless", "--disable-gpu", "--no-sandbox", "--no-pdf-header-footer",
                            f"--user-data-dir={Path(tmp, 'u')}", f"--print-to-pdf={pdf}", src.as_uri()],
                           check=True, timeout=120, capture_output=True)
            shutil.move(str(pdf), out)
        mark(db, target(db, p, kind, name).name, sig)
        return out

def mark(db, key, sig):
    s = state(db)
    s[key] = sig
    (folder(db) / ".state.json").write_text(json.dumps(s, ensure_ascii=False), "utf-8")

def autosave(app):
    while True:
        try:
            with app.test_request_context():
                db, today = db_open(), date.today().isoformat()
                days = [r[0] for r in db.execute("SELECT DISTINCT substr(created_at,1,10) FROM visits WHERE created_at IS NOT NULL")]
                for p in sorted(set(days + [x[:7] for x in days])):
                    if p < today[:len(p)] and not target(db, p).exists():
                        save_pdf(p)
        except Exception as e:
            app.logger.warning("accounts autosave: %s", e)
        time.sleep(60)

@bp.before_request
def need_login():
    if not session:
        return redirect("/")

def last_done_month(today=None):
    """آخر شهر انتهى فعلاً (الشهر الحالي لا يُعتبر منتهياً قبل 12 ليلاً من آخر يوم فيه)."""
    t = today or date.today()
    y, m = (t.year, t.month - 1) if t.month > 1 else (t.year - 1, 12)
    return "%04d-%02d" % (y, m)

def args():
    p = request.values.get("p") or (last_done_month() if request.values.get("name") else date.today().isoformat())
    if request.values.get("from") and request.values.get("to"):
        p = request.values["from"] + "_" + request.values["to"]
    if not re.fullmatch(r"\d{4}-\d\d(-\d\d(_\d{4}-\d\d-\d\d)?)?", p):
        p = date.today().isoformat()
    if len(p) == 10 and p >= date.today().isoformat():
        p = last_work(db_open(), "0000-00-00", p) or p
    kind = request.values.get("kind", "")
    return p, kind if kind in KINDS else "", request.values.get("name", "")

# ---------------- v403: مقارنة الشهر بالسابق + فتح التفاصيل بالضغط ----------------
def month_stats(db, ym):
    visits, general = load(db, ym)
    t = totals(visits, general)
    leave = sum(r["amount"] for r in db.execute("SELECT amount FROM acc_leave WHERE month=?", (ym,)))
    s = dict(money={"الوارد": t["paid"], "الصرفيات": t["vexp"] + t["gexp"], "المختبرات المرسل لها": t["sent"],
                    "أجور الفاحصين": t["fees"] + leave, "الصافي (الربح)": t["net"] - leave,
                    "عدد المرضى": len(visits), "عدد التحاليل": t["n"]},
             tests={n: k for n, k, _ in test_table(visits)[0]}, docs={}, labs={}, exam={}, days={})
    for v in visits:
        s["days"][v["day"]] = s["days"].get(v["day"], 0) + v["paid"]
        key, who = ("labs", v["cref"]) if v["center"] else ("docs", v["ref"])
        if who:
            s[key][who] = s[key].get(who, 0) + 1
        for n in {f[0] for f in v["fees"]}:
            s["exam"][n] = s["exam"].get(n, 0) + 1
    return s


def compare_html(ym):
    from markupsafe import escape
    y, m = int(ym[:4]), int(ym[5:7])
    prev = f"{y - (m == 1)}-{(m - 2) % 12 + 1:02d}"
    db = db_open()
    try:
        a, b = month_stats(db, prev), month_stats(db, ym)
    finally:
        db.close()

    def table(title, head, x, y_, link=""):
        rows = ""
        keys = list(dict.fromkeys(list(y_) + list(x)))
        if link != "money":
            keys.sort(key=lambda k: (-y_.get(k, 0), -x.get(k, 0)))
        for k in keys:
            old, new = x.get(k, 0), y_.get(k, 0)
            d = new - old
            color = "#15803d" if d > 0 else "#b91c1c" if d < 0 else "#64748b"
            pct = f" ({d / old:+.0%})" if old else ""
            rows += (f"<tr data-cmp='{link}'><td>{escape(k)}</td><td>{old:,.0f}</td><td>{new:,.0f}</td>"
                     f"<td dir='ltr' style='color:{color}'>{d:+,.0f}{pct}</td></tr>")
        return (f"<div class='cmp'><h3>{title}</h3><table><thead><tr><th>{head}</th><th>{prev}</th><th>{ym}</th>"
                f"<th>الفرق</th></tr></thead><tbody>{rows or '<tr><td colspan=4>لا توجد بيانات</td></tr>'}</tbody></table></div>")

    ext = ""
    if b["days"]:
        for label, fn in (("أعلى يوم وارد", max), ("أقل يوم وارد", min)):
            day = fn(b["days"], key=b["days"].get)
            ext += (f"<tr data-cmp='day' data-day='{day}'><td>{label}</td><td>{day}</td>"
                    f"<td>{DAYS[date.fromisoformat(day).weekday()]}</td><td>{b['days'][day]:,.0f}</td></tr>")
        ext = f"<div class='cmp'><h3>أعلى وأقل يوم</h3><table><tbody>{ext}</tbody></table></div>"
    return ("<style>.cmpw{display:flex;flex-wrap:wrap;gap:14px;align-items:flex-start;max-width:1200px;margin:14px auto}"
            ".cmp{flex:1 1 340px}.cmp td:first-child{text-align:right}</style><div class='cmpw'>"
            + ext + table("الأرباح والأعداد", "البند", a["money"], b["money"], "money")
            + table("التحاليل حسب النوع", "التحليل", a["tests"], b["tests"])
            + table("المختبرات المرسلة لنا (عدد المرضى)", "المختبر", a["labs"], b["labs"], "ref")
            + table("الأطباء المرسلين (عدد المرضى)", "الطبيب", a["docs"], b["docs"], "ref")
            + table("الأطباء الفاحصين (عدد المرضى)", "الطبيب", a["exam"], b["exam"], "exam")
            + "</div>")


DRILL_JS = r"""<style>body:not(.editing) td{cursor:pointer}td:hover{box-shadow:inset 0 0 0 1px #2563eb55}</style>
<script>(function(){var P=%s;
function nz(t){return (t||'').replace(/[\u0623\u0625\u0622]/g,'\u0627').replace(/\u0629/g,'\u0647').replace(/\u0649/g,'\u064a').replace(/\s/g,'').toLowerCase()}
function go(p,k,n){location.href='/accounts?p='+p+(k?'&kind='+k+'&name='+encodeURIComponent(n):'')}
document.addEventListener('click',function(e){
 if(e.target.closest('a,button,input,select,label,form,[contenteditable=true]'))return;
 var td=e.target.closest('td');if(!td||td.classList.contains('pname'))return;var tr=td.closest('tr'),month=P.slice(0,7);
 if(tr.dataset.day)return go(tr.dataset.day);
 var links=[].slice.call(document.querySelectorAll('.qs a[data-k]'));
 function find(t,k){return links.filter(function(a){return nz(a.dataset.n)===nz(t)&&(!k||a.dataset.k===k)})[0]}
 var a=find(td.textContent,tr.dataset.cmp);
 if(a)return go(P,a.dataset.k,a.dataset.n);
 var d=tr.textContent.match(/\d{4}-\d\d-\d\d/);if(d)return go(d[0]);
 for(var i=0;i<tr.cells.length;i++){a=find(tr.cells[i].textContent,tr.dataset.cmp);if(a)return go(P,a.dataset.k,a.dataset.n)}
});})();</script>"""


@bp.route("/accounts")
def page():
    p, kind, name = args()[:3]
    html = build(*args(), ui=True)[0]
    extra = DRILL_JS % json.dumps(p)
    if len(p) == 7 and not kind and not name:
        try:
            extra = compare_html(p) + extra
        except Exception:
            current_app.logger.exception("v403 compare")
    i = html.rfind("</body>")
    return html + extra if i < 0 else html[:i] + extra + html[i:]

@bp.route("/accounts/summary")
def summary():
    p = args()[0][:7]
    return build(p, "", "", ui=False)[0]

@bp.route("/accounts/months")
def months():
    db = db_open()
    ms = sorted({r[0] for r in db.execute("SELECT substr(created_at,1,7) FROM visits")}
                | {r[0] for r in db.execute("SELECT substr(day,1,7) FROM acc_expense")}, reverse=True)
    db.close()
    return {"months": [m for m in ms if m and re.fullmatch(r"\d{4}-\d\d", m)]}

@bp.route("/accounts/pdf")
def pdf():
    return send_file(save_pdf(*args()), as_attachment=not request.args.get("view"))

@bp.route("/accounts/<action>", methods=["POST"])
def act(action):
    f, db = request.form, db_open()
    if action == "pay":
        key = (f["month"], f["kind"], f["name"])
        if f.get("undo"): db.execute("DELETE FROM acc_paid WHERE month=? AND kind=? AND name=?", key)
        else: db.execute("INSERT OR REPLACE INTO acc_paid VALUES(?,?,?,?,?)", (*key, float(f["amount"]), date.today().isoformat()))
    elif action == "edit":
        for k, val in (request.get_json(silent=True) or {}).items():
            parts = k.split("|")
            if len(parts) > 1 and (parts[-1] in ("paid", "exp") or parts[1] in ("sent", "fee")) and parts[0] != "x":
                continue  # v353: مبالغ المريض مقفلة — تتعدل من بيانات الزيارة فقط
            num = parts[-1] in ("paid", "exp", "amount") or parts[1] in ("sent", "fee")
            if num and val:
                val = val.replace(",", "")
                if not re.fullmatch(r"\d+(\.\d+)?", val): continue
            if parts[0] == "x":
                if val: db.execute(f"UPDATE acc_expense SET {'amount' if parts[2] == 'amount' else 'note'}=? WHERE id=?", (val, parts[1]))
            elif val: db.execute("INSERT OR REPLACE INTO acc_edit VALUES(?,?)", (k, val))
            else: db.execute("DELETE FROM acc_edit WHERE k=?", (k,))
        db.commit()
        return "ok"
    elif action == "holiday":
        date.fromisoformat(f["day"])
        db.execute("DELETE FROM acc_holiday WHERE day=?" if f.get("undo") else "INSERT OR IGNORE INTO acc_holiday VALUES(?)", (f["day"],))
    elif action == "expense":
        db.execute("INSERT INTO acc_expense(day,amount,note,kind) VALUES(?,?,?,?)", (f["day"], float(f["amount"]), f.get("note", ""), f.get("kind_x", "")))
    elif action == "leave":
        db.execute("INSERT OR REPLACE INTO acc_leave VALUES(?,?,?)", (f["month"], sd(f["doctor"]), float(f["amount"])))
        db.commit()
        who = sd(f["doctor"])
        try:
            save_pdf(f["month"], "exam", who)
        except Exception as e:
            current_app.logger.warning("leave pdf: %s", e)
        return redirect("/accounts?" + urlencode(dict(p=f["month"], kind="exam", name=who)))
    elif action == "colors":
        ok = lambda v: v if re.fullmatch(r"#[0-9a-fA-F]{6}", v or "") else ""
        reset = f.get("reset") == "1"
        for k, key in (("bg", "acc_hdr_bg"), ("fg", "acc_hdr_fg"), ("btn", "acc_btn_fg")):
            d.set_setting(db, key, "" if reset else ok(f.get(k)))
    elif action == "unhide":
        if f["k"].startswith("hide|"):
            db.execute("DELETE FROM acc_edit WHERE k=?", (f["k"],))
    elif action == "folder":
        d.set_setting(db, "accounts_folder", f["folder"].strip())
    elif action == "changed":
        p = args()[0]
        if f["mode"] == "keep":
            mark(db, target(db, p).name, build(p)[1])
        else:
            save_pdf(p, copy=f["mode"] == "copy")
    db.commit()
    return redirect(request.referrer or "/accounts")

FRAME = """{% extends "base.html" %}{% block content %}<iframe id="accf" src="/accounts" title="الحسابات" style="width:100%;height:calc(100vh - 110px);border:0;display:block;background:#fff"></iframe>{% endblock %}"""

def register_accounts(app):
    import lis_acc_plus  # v353
    app.register_blueprint(bp)
    app.after_request(pdf_in_program)
    old = app.view_functions.get("accounts_hub")
    if old:  # «الحسابات» بالقائمة الجانبية تعرض اللوحة نفسها، مع بقاء فحص الصلاحيات القديم
        def hub(*a, **k):
            r = old(*a, **k)
            return render_template_string(FRAME) if isinstance(r, str) else r
        app.view_functions["accounts_hub"] = hub
    threading.Thread(target=autosave, args=(app,), daemon=True).start()


# تعديلات تنحقن بصفحات البرنامج: صفحة "الحسابات" الموحدة + اسم المختبر + عمود Flag + عنوان التخثر
CENTER_JS = r"""<style>.lab1{display:block!important;white-space:nowrap!important;word-spacing:normal!important;letter-spacing:normal!important;text-align:center!important;text-align-last:center!important;text-justify:none!important;justify-content:center!important;gap:0!important;column-gap:0!important}
.lab1 *{display:inline!important;float:none!important;position:static!important;width:auto!important;min-width:0!important;margin:0!important;padding:0!important;text-indent:0!important;white-space:nowrap!important;word-spacing:normal!important;letter-spacing:normal!important;text-align:inherit!important}
.flag-off{display:none!important}#flag-btn{position:fixed;left:12px;bottom:12px;z-index:9999;padding:7px 12px;border-radius:8px;border:1px solid #1f5074;background:#fff;color:#1f5074;cursor:pointer}
@media print{#flag-btn{display:none!important}}</style>
<script>(function(){
const run=()=>{
const $=(q,r)=>[...(r||document).querySelectorAll(q)];
const text=e=>e.textContent.replace(/\s+/g," ").trim();
const clean=e=>text(e).replace(/^[^A-Za-z\u0621-\u064A]+/,"");

/* 1) صفحة الحسابات */
const subs=["Daily Report","التقرير اليومي","Monthly Report","التقرير الشهري","التقرير الربع سنوي","Quarterly Report",
"Semi-Annual Report","التقرير النصف سنوي","Annual Report","التقرير السنوي","بحث وتصدير الحسابات","مركز الحسابات"];
const links=$("a[href]"), main=links.find(a=>["كل الحسابات","All Accounts","الحسابات"].includes(clean(a)));
if(main){
  const box=main.closest("aside,nav,[class*=sidebar],[id*=sidebar]");
  if(box) $("a[href]",box).forEach(a=>{if(subs.includes(clean(a)))a.style.display="none"});
  const walk=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);let n;
  while((n=walk.nextNode())) if(n.nodeValue.includes("كل الحسابات")) n.nodeValue=n.nodeValue.replace(/كل الحسابات/g,"الحسابات");
  document.title=document.title.replace(/كل الحسابات/g,"الحسابات");
  const here=new URL(main.href).pathname===location.pathname;
  if(here){
    const card=$("a,[onclick],button").find(e=>text(e).includes("الحساب السنوي"));
    if(card&&!document.getElementById("acc-card")){
      const c=card.cloneNode(true);c.id="acc-card";c.removeAttribute("onclick");
      const w=document.createTreeWalker(c,NodeFilter.SHOW_TEXT);let t;
      while((t=w.nextNode())) t.nodeValue=t.nodeValue.replace("الحساب السنوي","لوحة الحسابات");
      if(c.tagName==="A")c.href="/accounts";else{c.style.cursor="pointer";c.onclick=()=>location.href="/accounts"}
      card.after(c);
    }
  }
}

/* اسم المختبر بالعربي بعنوان صفحات الحسابات */
const arLab=()=>{const w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);let t;const hit=[];
  while((t=w.nextNode())){const v=t.nodeValue,pe=t.parentElement;
    if(!/Specialized\s+Hematologist\s+Lab/i.test(v)||!pe||pe.closest("aside,nav,script,style,[class*=sidebar],[class*=brand]"))continue;
    const ctx=(pe.parentElement||pe).textContent;if(/حسابات|الحسابات/.test(ctx))hit.push(t)}
  hit.forEach(t=>t.nodeValue=t.nodeValue.replace(/Specialized\s+Hematologist\s+Lab/i,"مختبر أمراض الدم التخصصي"))};
arLab();
if(!window.__arLabObs){window.__arLabObs=1;let tm;new MutationObserver(()=>{clearTimeout(tm);tm=setTimeout(arLab,150)}).observe(document.body,{childList:true,subtree:true,characterData:true})}
/* 2) اسم المختبر بسطر واحد */
const isLab=s=>s.length<70&&(/^(ال)?مختبر.*الدم.*$/.test(s)||/^[A-Za-z .'-]*h(a?)emato[A-Za-z .'-]*lab[A-Za-z .'-]*$/i.test(s));
let labs=$("body *").filter(e=>!e.closest("aside,nav,script,style,[class*=sidebar]")&&isLab(text(e)));
labs=labs.filter(e=>!labs.some(o=>o!==e&&e.contains(o)&&text(o)===text(e)));
labs=labs.filter(e=>!labs.some(o=>o!==e&&o.contains(e)));
labs.forEach(e=>{
  $("br",e).forEach(b=>b.replaceWith(" "));
  const w=document.createTreeWalker(e,NodeFilter.SHOW_TEXT);let t;
  while((t=w.nextNode())) t.nodeValue=t.nodeValue.replace(/[\s\u00a0\u200b\u3000]+/g," ");
  /* كلمات داخل عناصر منفصلة: نحط بينها مسافة واحدة فقط */
  $("*",e).forEach(c=>{const pv=c.previousSibling;
    if(pv&&!/\s$/.test(pv.textContent)&&!/^\s/.test(c.textContent))c.before(" ")});
  e.classList.add("lab1");
  let size=parseFloat(getComputedStyle(e).fontSize);
  while(e.scrollWidth>e.clientWidth+1&&e.clientWidth&&size>11){e.style.fontSize=(--size)+"px"}
});

/* 3) إخفاء عمود Flag بالتقارير (مو بشاشات الإدخال) */
const hidden=[];
$("table").forEach(tb=>{
  if(tb.querySelector("input:not([type=hidden]),select,textarea"))return;
  const head=[...tb.rows].find(r=>[...r.cells].some(c=>/^flags?$/i.test(text(c))));
  if(!head)return;
  let col=0,at=-1;
  for(const c of head.cells){if(/^flags?$/i.test(text(c))){at=col;break}col+=c.colSpan}
  [...tb.rows].forEach(r=>{let k=0;for(const c of r.cells){if(k===at&&c.colSpan===1){c.classList.add("flag-off");hidden.push(c)}k+=c.colSpan}});
});
if(hidden.length&&!document.getElementById("flag-btn")){
  const b=document.createElement("button");b.id="flag-btn";b.type="button";b.textContent="إظهار Flag";
  b.onclick=()=>{let on;hidden.forEach(c=>on=c.classList.toggle("flag-off"));b.textContent=on?"إظهار Flag":"إخفاء Flag"};
  document.body.appendChild(b);
}

/* 4) إذا التقرير كله تخثر: العنوان Coagulation Test */
const coag=/^(p\.?t\b|a?\.?p\.?t\.?t\b|inr\b|control\b|prothrombin|activated partial|partial thromboplastin|thrombin time|tt\b|fibrinogen|d[- ]?dimer|bleeding time|clotting time|isi\b|mnpt\b)/i;
const tables=$("table").filter(tb=>!tb.querySelector("input:not([type=hidden]),select,textarea")&&
  [...tb.rows].some(r=>r.cells.length>1&&[...r.cells].some(c=>/^(results?|test( name)?|النتيجة|التحليل)$/i.test(text(c)))));
const names=[];
tables.forEach(tb=>[...tb.rows].forEach(r=>{
  if(r.cells.length<2||r.cells[0].tagName==="TH")return;
  const s=text(r.cells[0]);
  if(s&&!/^(test|test name|investigation|التحليل)$/i.test(s))names.push(s);
}));
if(names.length&&names.every(s=>coag.test(s))&&names.some(s=>/^(p\.?t|a?\.?p\.?t\.?t|inr|prothrombin|activated)/i.test(s))){
  const title=$("h1,h2,h3,h4,[class*=title]").find(e=>!e.closest("aside,nav")&&!e.querySelector("table")&&
    !isLab(text(e))&&/report|panel|combined|تقرير|coagulation/i.test(text(e))&&text(e).length<60);
  if(title)title.textContent="Coagulation Test";
  else{const h=document.createElement("h3");h.textContent="Coagulation Test";h.style.textAlign="center";tables[0].before(h)}
}

/* 5) صفحة التقرير الشهري: ملخص الشهر المرتب + قائمة الأشهر */
const mi=document.querySelector("input[type=month]");
const dt=$("table").find(t=>/عدد الزيارات/.test(text(t)));
if(mi&&dt&&/الحسابات الشهرية/.test(document.body.innerText)&&!document.getElementById("msum")){
  const AR=["كانون الثاني","شباط","آذار","نيسان","أيار","حزيران","تموز","آب","أيلول","تشرين الأول","تشرين الثاني","كانون الأول"];
  const il=()=>{try{return localStorage.accIl==="0"?0:1}catch(e){return 1}};
  const cur=()=>/^\d{4}-\d\d$/.test(mi.value)?mi.value:"";
  const box=document.createElement("div");box.id="msum";box.style.cssText="text-align:center;margin:10px 0";
  const bar=document.createElement("div");bar.style.cssText="display:flex;gap:10px;align-items:center;justify-content:flex-start;flex-wrap:wrap;margin-bottom:8px";
  const sel=document.createElement("select");sel.title="الأشهر التي فيها حسابات";sel.style.cssText="padding:6px 10px;border-radius:8px;border:1px solid #94a3b8;min-width:170px";
  const ck=document.createElement("label");ck.innerHTML='<input type="checkbox"> مع أجور الإجازة';ck.style.cursor="pointer";
  const cb=ck.firstChild;cb.checked=!!il();
  const fr=document.createElement("iframe");fr.style.cssText="width:100%;max-width:780px;border:1px solid #cbd5e1;border-radius:8px;background:#fff;height:600px";
  const load=()=>{if(cur())fr.src="/accounts/summary?p="+cur()+"&il="+il()};
  fr.onload=()=>{try{fr.style.height=(fr.contentDocument.body.offsetHeight+16)+"px"}catch(e){}};
  cb.onchange=()=>{try{localStorage.accIl=cb.checked?1:0}catch(e){};load()};
  bar.append(ck);box.append(bar,fr);dt.style.display="none";dt.after(box);
  mi.after(sel);
  fetch("/accounts/months").then(r=>r.json()).then(j=>{
    const ms=j.months.slice();if(cur()&&!ms.includes(cur()))ms.unshift(cur());
    sel.innerHTML='<option value="">— اختر شهراً —</option>'+ms.map(m=>`<option value="${m}"${m===cur()?" selected":""}>${AR[+m.slice(5)-1]} ${m.slice(0,4)}</option>`).join("");
  }).catch(()=>{});
  let leaving=false;addEventListener("beforeunload",()=>leaving=true);
  sel.onchange=()=>{if(!sel.value)return;mi.value=sel.value;
    mi.dispatchEvent(new Event("input",{bubbles:true}));mi.dispatchEvent(new Event("change",{bubbles:true}));
    setTimeout(()=>{if(!leaving&&mi.form)mi.form.requestSubmit()},500)};
  const pb=$("a,button").find(e=>/PDF/.test(text(e))&&!e.closest("aside,nav"));
  if(pb){const nb=pb.cloneNode(true);nb.removeAttribute("onclick");nb.removeAttribute("href");nb.type="button";
    nb.onclick=e=>{e.preventDefault();if(cur())window.open("/accounts/pdf?view=1&o=p&p="+cur()+"&il="+il())};pb.replaceWith(nb)}
  load();
}
};
if(document.readyState==="loading")addEventListener("DOMContentLoaded",run);else run();setTimeout(run,900);setTimeout(run,2600);
})();</script>"""


@bp.after_app_request
def add_accounts_center(resp):
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    if (request.method == "GET" and resp.status_code == 200 and resp.mimetype == "text/html"
            and not resp.direct_passthrough and not request.path.startswith("/accounts")):
        html = resp.get_data(as_text=True)
        i = html.rfind("</body>")
        if i >= 0:
            resp.set_data(html[:i] + CENTER_JS + html[i:])
    return resp
