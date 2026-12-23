# -*- coding: utf-8 -*-
"""v322 — ملف جديد، لا يعدّل أي جدول قديم.
(1) استيراد قائمة أسعار من ملف Word / PDF / Excel / نص ملصوق:
      - مختبر مُرسِل (يرسل لنا تحاليل)  -> جدول center_test_prices (سعر التحليل عليه)
      - مختبر نُرسل له تحاليل            -> جدول partner_lab_prices (كلفة التحليل علينا)
    الخطوات: رفع الملف -> معاينة (مطابقة أسماء التحاليل مع الكتالوج + تعديل يدوي) -> تطبيق. لا شيء يُحفظ قبل ضغط «تطبيق».
(2) حسابات المختبرات المُرسَل إليها: كلفة التحاليل المرسلة (من order_tests.forwarded_cost) مقابل المبالغ المسدّدة لهم،
    مع تسجيل التسديد المباشر وكشف حساب شهري قابل للطباعة. لا يغيّر أي رقم بالتقارير اليومية/الشهرية (الكلفة تنخصم فيها تلقائيًا كالسابق).
"""
import difflib
import io
import json
import re
from datetime import datetime

from flask import flash, redirect, render_template, request, url_for

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬،", "01234567890123456789.,,")
_PRICE_TAIL = re.compile(r"(?P<name>.*?\S)\s*[:\-–—=|\t ]*\s*(?P<price>\d[\d,\.]*)\s*(?:IQD|ID|IQ|د\.?ع\.?|دينار|الف|ألف)?\s*$", re.I)
_HEAD_WORDS = {"test", "tests", "price", "prices", "name", "التحليل", "السعر", "الاسم", "اسم", "التحاليل", "الأسعار", "الاسعار",
               "no", "ت", "#", "الرمز", "code", "cost", "الكلفة", "التكلفة", "سعر"}


# ----------------------------------------------------------------------------- أدوات نصية
def norm(s):
    s = str(s or "").translate(_AR_DIGITS).lower()
    s = re.sub(r"[أإآ]", "ا", s).replace("ة", "ه").replace("ى", "ي")
    return re.sub(r"[^a-z0-9\u0621-\u064A]+", "", s)


def tok(s):
    """مفتاح مرتّب الكلمات: «Ferritin Serum» = «Serum Ferritin»."""
    s = re.sub(r"\(.*?\)", " ", str(s or "").translate(_AR_DIGITS).lower())
    w = sorted(re.findall(r"[a-z0-9\u0621-\u064A]+", s))
    return ("T:" + " ".join(w)) if len(w) > 1 else ""


def parse_price(tok_):
    """'10,000' / '10.000' / '١٥٠٠٠' / '12500.5' -> float أو None."""
    t = str(tok_ or "").translate(_AR_DIGITS).strip().replace(" ", "")
    t = re.sub(r"[^\d,\.]", "", t)
    if not t or not re.search(r"\d", t):
        return None
    if re.fullmatch(r"\d{1,3}([,\.]\d{3})+", t):          # فواصل آلاف
        t = re.sub(r"[,\.]", "", t)
    else:
        t = t.replace(",", "")
    try:
        v = float(t)
    except ValueError:
        return None
    return v if v > 0 else None


def _row_from_cells(cells):
    cells = [re.sub(r"\s+", " ", str(c or "")).strip() for c in cells]
    cells = [c for c in cells if c]
    if len(cells) < 2:
        return None
    price, pi = None, None
    for i in range(len(cells) - 1, -1, -1):          # أول خلية رقمية من اليمين/النهاية = السعر
        if re.fullmatch(r"[\d,\.\s٠-٩٫٬،]+(?:IQD|ID|د\.?ع\.?|دينار)?", cells[i].translate(_AR_DIGITS), re.I):
            price, pi = parse_price(cells[i]), i
            if price:
                break
    if not price:
        return None
    names = [c for j, c in enumerate(cells) if j != pi and not re.fullmatch(r"[\d\.\)\-\s]+", c)]
    if not names:
        return None
    name = max(names, key=lambda c: len(re.findall(r"[A-Za-z\u0621-\u064A]", c)))   # أكثر خلية فيها حروف
    return name, price


def _row_from_line(line):
    line = re.sub(r"\s+", " ", str(line or "").translate(_AR_DIGITS)).strip()
    if not line:
        return None
    if "\t" in str(line) or ";" in line or "|" in line:
        parts = [p for p in re.split(r"[\t;|]", line) if p.strip()]
        r = _row_from_cells(parts)
        if r:
            return r
    m = _PRICE_TAIL.match(line)
    if not m:
        return None
    name = re.sub(r"^\s*\d+\s*[\.\)\-]\s*", "", m.group("name")).strip(" .:-–—=|")
    price = parse_price(m.group("price"))
    if not price or not re.search(r"[A-Za-z\u0621-\u064A]", name):
        return None
    return name, price


def _clean_rows(rows):
    out, seen = [], set()
    for name, price in rows:
        name = re.sub(r"\s+", " ", name).strip(" .:-–—|")
        if not name or norm(name) in _HEAD_WORDS or len(norm(name)) < 2:
            continue
        key = (norm(name), price)
        if key in seen:
            continue
        seen.add(key)
        out.append((name, price))
    return out


# ----------------------------------------------------------------------------- قراءة الملفات
def rows_from_text(text):
    return _clean_rows([r for r in (_row_from_line(l) for l in str(text or "").splitlines()) if r])


def rows_from_docx(data):
    import docx  # python-docx (موجود بمتطلبات البرنامج)
    d = docx.Document(io.BytesIO(data))
    rows = []
    for t in d.tables:
        for tr in t.rows:
            seen, cells = set(), []
            for c in tr.cells:                       # الخلايا المدمجة تتكرر — نتجاهل التكرار المتتالي
                if id(c._tc) in seen:
                    continue
                seen.add(id(c._tc))
                cells.append(c.text)
            r = _row_from_cells(cells)
            if r:
                rows.append(r)
    for p in d.paragraphs:
        r = _row_from_line(p.text)
        if r:
            rows.append(r)
    return _clean_rows(rows)


def rows_from_pdf(data):
    errs = []
    try:
        import pdfplumber
        rows = []
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for pg in pdf.pages:
                got = False
                for tb in pg.extract_tables() or []:
                    for tr in tb:
                        r = _row_from_cells(tr)
                        if r:
                            rows.append(r)
                            got = True
                if not got:
                    for l in (pg.extract_text() or "").splitlines():
                        r = _row_from_line(l)
                        if r:
                            rows.append(r)
        if rows:
            return _clean_rows(rows)
    except ImportError:
        errs.append("pdfplumber")
    except Exception as e:      # noqa: BLE001
        errs.append("pdfplumber: %s" % e)
    for mod in ("fitz", "pypdf", "PyPDF2"):
        try:
            if mod == "fitz":
                import fitz
                doc = fitz.open(stream=data, filetype="pdf")
                txt = "\n".join(p.get_text() for p in doc)
            else:
                m = __import__(mod)
                rd = m.PdfReader(io.BytesIO(data))
                txt = "\n".join((p.extract_text() or "") for p in rd.pages)
            rows = rows_from_text(txt)
            if rows:
                return rows
        except ImportError:
            continue
        except Exception as e:  # noqa: BLE001
            errs.append("%s: %s" % (mod, e))
    if errs and all(e == "pdfplumber" or ":" not in e for e in errs):
        raise RuntimeError("قراءة PDF تحتاج مكتبة pdfplumber: شغّل  pip install pdfplumber  ثم أعد تشغيل البرنامج، "
                           "أو انسخ الجدول من الـPDF والصقه بخانة «نص ملصوق».")
    raise RuntimeError("ما قدرت أستخرج أسعاراً من هذا الـPDF (ممكن يكون صورة ممسوحة). جرّب لصق النص يدوياً، أو ملف Word.")


def rows_from_xlsx(data):
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    rows = []
    for ws in wb.worksheets:
        for tr in ws.iter_rows(values_only=True):
            r = _row_from_cells(["" if c is None else c for c in tr])
            if r:
                rows.append(r)
    return _clean_rows(rows)


def parse_upload(filename, data):
    fn = (filename or "").lower()
    if fn.endswith(".docx"):
        return rows_from_docx(data)
    if fn.endswith(".doc"):
        raise RuntimeError("صيغة .doc القديمة غير مدعومة — افتح الملف بالوورد واحفظه باسم .docx (أو انسخ الجدول والصقه بخانة النص).")
    if fn.endswith(".pdf"):
        return rows_from_pdf(data)
    if fn.endswith((".xlsx", ".xlsm")):
        try:
            return rows_from_xlsx(data)
        except ImportError:
            raise RuntimeError("قراءة Excel تحتاج openpyxl (pip install openpyxl) — أو انسخ الجدول والصقه بخانة النص.")
    for enc in ("utf-8-sig", "cp1256", "latin-1"):
        try:
            return rows_from_text(data.decode(enc))
        except UnicodeDecodeError:
            continue
    return []


# ----------------------------------------------------------------------------- مطابقة التحاليل
def load_tests(db):
    rows = db.execute("SELECT id, code, name, COALESCE(name_ar,'') AS name_ar, COALESCE(short_name,'') AS short_name, "
                      "COALESCE(aliases,'') AS aliases, COALESCE(price,0) AS price FROM test_definitions WHERE is_active=1 ORDER BY name").fetchall()
    tests, index = [], {}
    for r in rows:
        t = {"id": r["id"], "code": r["code"] or "", "name": r["name"] or "", "price": r["price"]}
        tests.append(t)
        keys = [r["code"], r["name"], r["name_ar"], r["short_name"]] + re.split(r"[,;،]", r["aliases"])
        keys += [re.sub(r"\(.*?\)", "", r["name"] or "")] + re.findall(r"\(([^)]{1,20})\)", r["name"] or "")   # الاسم بدون الأقواس + الاختصار داخلها
        for k in keys:
            n = norm(k)
            if n and n not in index:
                index[n] = r["id"]
            tk = tok(k)
            if tk and tk not in index:
                index[tk] = r["id"]
    return tests, index


def match_rows(rows, tests, index):
    by_id = {t["id"]: t for t in tests}
    names = [k for k in index.keys() if not k.startswith("T:")]
    out = []
    for name, price in rows:
        n = norm(name)
        tid, how = index.get(n), "exact"
        if not tid and tok(name):
            tid = index.get(tok(name))
        if not tid:        # اسم الملف بدون الأقواس، أو الاختصار الذي بين القوسين: "Complete Blood Count (CBC)" ≈ CBC
            for v in [re.sub(r"\(.*?\)", "", name)] + re.findall(r"\(([^)]{1,20})\)", name):
                if norm(v) and index.get(norm(v)):
                    tid = index[norm(v)]
                    break
        if not tid and n:
            near = difflib.get_close_matches(n, names, n=1, cutoff=0.84)
            if near:
                tid, how = index[near[0]], "fuzzy"
        out.append({"name": name, "price": price, "tid": tid or 0, "how": how if tid else "none",
                    "tname": by_id[tid]["name"] if tid else ""})
    return out


# ----------------------------------------------------------------------------- تسجيل المسارات
def register(app, get_db, login_required, roles_required, log_action):
    def ensure(db):
        db.execute("CREATE TABLE IF NOT EXISTS partner_labs (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, is_active INTEGER DEFAULT 1)")
        db.execute("CREATE TABLE IF NOT EXISTS partner_lab_prices (id INTEGER PRIMARY KEY AUTOINCREMENT, lab_id INTEGER NOT NULL, "
                   "test_definition_id INTEGER NOT NULL, cost REAL NOT NULL DEFAULT 0, UNIQUE(lab_id, test_definition_id))")
        db.execute("CREATE TABLE IF NOT EXISTS center_test_prices (id INTEGER PRIMARY KEY AUTOINCREMENT, center_id INTEGER NOT NULL, "
                   "test_definition_id INTEGER NOT NULL, price REAL NOT NULL, UNIQUE(center_id, test_definition_id))")
        db.execute("CREATE TABLE IF NOT EXISTS partner_lab_payments (id INTEGER PRIMARY KEY AUTOINCREMENT, lab_name TEXT NOT NULL, "
                   "amount REAL NOT NULL, paid_at TEXT NOT NULL, note TEXT, created_at TEXT)")

    def labs_context(db):
        ensure(db)
        centers = db.execute("SELECT id, name FROM referral_centers WHERE name != 'Walk-in' ORDER BY name").fetchall()
        partners = db.execute("SELECT id, name FROM partner_labs ORDER BY name").fetchall()
        return centers, partners

    # ---------------- 1) استيراد قائمة الأسعار ----------------
    @app.route("/management/price-import", methods=["GET", "POST"], endpoint="v322_price_import")
    @roles_required("supervisor")
    def price_import():
        db = get_db()
        centers, partners = labs_context(db)
        ctx = dict(centers=centers, partners=partners, rows=None, error=None, kind=request.values.get("kind", "center"),
                   lab_id=request.values.get("lab_id", ""), new_name=(request.values.get("new_name") or "").strip(), tests_json="[]")
        if request.method == "POST" and request.form.get("act") == "parse":
            try:
                rows = []
                f = request.files.get("file")
                if f and f.filename:
                    rows = parse_upload(f.filename, f.read())
                pasted = (request.form.get("pasted") or "").strip()
                if pasted:
                    rows = _clean_rows(rows + rows_from_text(pasted))
                if not rows:
                    ctx["error"] = "ما لقيت أسماء وأسعار بالملف. تأكد أن كل تحليل بسطر/صف وبجانبه رقم السعر، أو الصق النص بالخانة."
                else:
                    tests, index = load_tests(db)
                    ctx["rows"] = match_rows(rows, tests, index)
                    ctx["tests_json"] = json.dumps(tests, ensure_ascii=False).replace("</", "<\\/")
            except RuntimeError as e:
                ctx["error"] = str(e)
            except Exception as e:      # noqa: BLE001
                ctx["error"] = "تعذّر قراءة الملف: %s" % e
        return render_template("master/price_import.html", **ctx)

    @app.route("/management/price-import/apply", methods=["POST"], endpoint="v322_price_import_apply")
    @roles_required("supervisor")
    def price_import_apply():
        db = get_db()
        ensure(db)
        kind = request.form.get("kind", "center")
        lab_id = (request.form.get("lab_id") or "").strip()
        new_name = (request.form.get("new_name") or "").strip()
        replace_all = request.form.get("mode") == "replace"
        if kind == "partner":
            if lab_id.isdigit():
                lab = db.execute("SELECT id, name FROM partner_labs WHERE id=?", (int(lab_id),)).fetchone()
            elif new_name:
                db.execute("INSERT OR IGNORE INTO partner_labs (name) VALUES (?)", (new_name,))
                lab = db.execute("SELECT id, name FROM partner_labs WHERE name=?", (new_name,)).fetchone()
            else:
                lab = None
        else:
            if lab_id.isdigit():
                lab = db.execute("SELECT id, name FROM referral_centers WHERE id=?", (int(lab_id),)).fetchone()
            elif new_name:
                lab = db.execute("SELECT id, name FROM referral_centers WHERE LOWER(name)=LOWER(?)", (new_name,)).fetchone()
                if not lab:
                    db.execute("INSERT INTO referral_centers (name, type) VALUES (?, 'Lab')", (new_name,))
                    lab = db.execute("SELECT id, name FROM referral_centers WHERE name=?", (new_name,)).fetchone()
            else:
                lab = None
        if not lab:
            flash("اختر المختبر أو اكتب اسم مختبر جديد.")
            return redirect(url_for("v322_price_import"))
        picked = {}
        for key, val in request.form.items():
            m = re.fullmatch(r"use_(\d+)", key)
            if not m or val != "1":
                continue
            i = m.group(1)
            tid = (request.form.get("tid_" + i) or "").strip()
            price = parse_price(request.form.get("price_" + i))
            if tid.isdigit() and int(tid) > 0 and price:
                picked[int(tid)] = price                  # آخر سطر لنفس التحليل يغلب
        if not picked:
            flash("ما انحفظ شي: لا يوجد سطر مفعّل بتحليل مطابق وسعر.")
            return redirect(url_for("v322_price_import", kind=kind, lab_id=lab["id"]))
        if replace_all:
            db.execute("DELETE FROM %s WHERE %s=?" % (("partner_lab_prices", "lab_id") if kind == "partner" else ("center_test_prices", "center_id")), (lab["id"],))
        for tid, price in picked.items():
            if kind == "partner":
                db.execute("INSERT INTO partner_lab_prices (lab_id, test_definition_id, cost) VALUES (?,?,?) "
                           "ON CONFLICT(lab_id, test_definition_id) DO UPDATE SET cost=excluded.cost", (lab["id"], tid, price))
            else:
                db.execute("INSERT INTO center_test_prices (center_id, test_definition_id, price) VALUES (?,?,?) "
                           "ON CONFLICT(center_id, test_definition_id) DO UPDATE SET price=excluded.price", (lab["id"], tid, price))
        db.commit()
        try:
            log_action("PriceImport", "partner_lab" if kind == "partner" else "referral_center", lab["id"], "%d prices" % len(picked))
        except Exception:
            pass
        flash("تم استيراد %d سعر للمختبر «%s». تقدر تعدّلها بعد ذلك من صفحة الأسعار." % (len(picked), lab["name"]))
        return redirect(url_for("partner_labs_page") if kind == "partner" else url_for("lab_prices", center_id=lab["id"]))

    # ---------------- 2) حسابات المختبرات المُرسَل إليها ----------------
    def lab_names(db):
        ensure(db)
        names = {r["name"] for r in db.execute("SELECT name FROM partner_labs").fetchall()}
        names |= {r[0] for r in db.execute("SELECT DISTINCT forwarded_lab_name FROM order_tests WHERE COALESCE(forwarded_lab_name,'')<>''").fetchall()}
        names |= {r[0] for r in db.execute("SELECT DISTINCT lab_name FROM partner_lab_payments").fetchall()}
        return sorted(n for n in names if n)

    @app.route("/management/partner-accounts", methods=["GET", "POST"], endpoint="v322_partner_accounts")
    @roles_required("supervisor")
    def partner_accounts():
        db = get_db()
        ensure(db)
        month = request.values.get("month") or datetime.now().strftime("%Y-%m")
        if not re.fullmatch(r"\d{4}-\d{2}", month):
            month = datetime.now().strftime("%Y-%m")
        if request.method == "POST":
            act = request.form.get("act")
            if act == "add":
                lab = (request.form.get("lab") or "").strip()
                amount = parse_price(request.form.get("amount"))
                paid_at = (request.form.get("paid_at") or datetime.now().strftime("%Y-%m-%d"))[:10]
                if lab and amount:
                    db.execute("INSERT INTO partner_lab_payments (lab_name, amount, paid_at, note, created_at) VALUES (?,?,?,?,?)",
                               (lab, amount, paid_at, (request.form.get("note") or "").strip()[:200], datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
                    db.commit()
                    try:
                        log_action("PartnerPayment", "partner_lab", 0, "%s %s" % (lab, amount))
                    except Exception:
                        pass
                    flash("تم تسجيل التسديد.")
                else:
                    flash("اكتب اسم المختبر ومبلغاً صحيحاً.")
            elif act == "delete":
                db.execute("DELETE FROM partner_lab_payments WHERE id=?", (request.form.get("id"),))
                db.commit()
                flash("تم حذف التسديد.")
            return redirect(url_for("v322_partner_accounts", month=month))
        summary = []
        for name in lab_names(db):
            cost_all = db.execute("SELECT COALESCE(SUM(ot.forwarded_cost),0) FROM order_tests ot JOIN orders o ON o.id=ot.order_id "
                                  "JOIN visits v ON v.id=o.visit_id WHERE ot.forwarded_lab_name=? AND substr(v.created_at,1,7)<=?", (name, month)).fetchone()[0]
            cost_m = db.execute("SELECT COALESCE(SUM(ot.forwarded_cost),0), COUNT(*) FROM order_tests ot JOIN orders o ON o.id=ot.order_id "
                                "JOIN visits v ON v.id=o.visit_id WHERE ot.forwarded_lab_name=? AND substr(v.created_at,1,7)=? AND COALESCE(ot.forwarded_cost,0)>0",
                                (name, month)).fetchone()
            paid_all = db.execute("SELECT COALESCE(SUM(amount),0) FROM partner_lab_payments WHERE lab_name=? AND substr(paid_at,1,7)<=?", (name, month)).fetchone()[0]
            paid_m = db.execute("SELECT COALESCE(SUM(amount),0) FROM partner_lab_payments WHERE lab_name=? AND substr(paid_at,1,7)=?", (name, month)).fetchone()[0]
            if not (cost_all or paid_all):
                continue
            summary.append({"name": name, "cost_month": cost_m[0], "count": cost_m[1], "paid_month": paid_m,
                            "prev_balance": (cost_all - cost_m[0]) - (paid_all - paid_m), "balance": cost_all - paid_all})
        details = db.execute(
            "SELECT ot.forwarded_lab_name AS lab, substr(v.created_at,1,10) AS d, p.full_name AS patient, td.name AS test, ot.forwarded_cost AS cost "
            "FROM order_tests ot JOIN orders o ON o.id=ot.order_id JOIN visits v ON v.id=o.visit_id JOIN patients p ON p.id=v.patient_id "
            "JOIN test_definitions td ON td.id=ot.test_definition_id WHERE COALESCE(ot.forwarded_lab_name,'')<>'' AND COALESCE(ot.forwarded_cost,0)>0 "
            "AND substr(v.created_at,1,7)=? ORDER BY ot.forwarded_lab_name, v.created_at", (month,)).fetchall()
        payments = db.execute("SELECT id, lab_name, amount, paid_at, note FROM partner_lab_payments WHERE substr(paid_at,1,7)=? ORDER BY paid_at DESC, id DESC", (month,)).fetchall()
        return render_template("management/partner_accounts.html", month=month, summary=summary, details=details, payments=payments,
                               lab_choices=lab_names(db), today=datetime.now().strftime("%Y-%m-%d"))
