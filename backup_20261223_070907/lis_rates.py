"""تبويب أسعار المختبرات بصفحة Rates + اسم التحليل مثل ما يكتبه كل مختبر."""
import io, os, re, sys, subprocess, tempfile
from datetime import date
from pathlib import Path
from html import escape
from flask import request, redirect, url_for, flash, send_file, current_app
from database import get_db


def init(db):
    db.execute("CREATE TABLE IF NOT EXISTS lab_test_names(kind TEXT, lab_id INTEGER, test_id INTEGER, name TEXT, PRIMARY KEY(kind,lab_id,test_id))")
    db.execute("CREATE TABLE IF NOT EXISTS partner_labs (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, is_active INTEGER DEFAULT 1)")
    db.execute("CREATE TABLE IF NOT EXISTS partner_lab_prices (id INTEGER PRIMARY KEY AUTOINCREMENT, lab_id INTEGER NOT NULL, "
               "test_definition_id INTEGER NOT NULL, cost REAL NOT NULL DEFAULT 0, UNIQUE(lab_id, test_definition_id))")


# kind: (جدول المختبرات، جدول الأسعار، عمود المختبر، عمود السعر)
KINDS = {"partner": ("partner_labs", "partner_lab_prices", "lab_id", "cost"),
         "center": ("referral_centers", "center_test_prices", "center_id", "price")}


def set_name(db, kind, lab_id, test_id, name):
    name = (name or "").strip()[:120]
    if name:
        db.execute("INSERT OR REPLACE INTO lab_test_names VALUES(?,?,?,?)", (kind, lab_id, test_id, name))
    else:
        db.execute("DELETE FROM lab_test_names WHERE kind=? AND lab_id=? AND test_id=?", (kind, lab_id, test_id))


def _num(x):
    try:
        return max(float((x or "").replace(",", "")), 0.0)
    except ValueError:
        return None


def compare(db, kind):
    """كل تحليل إله سعر عند أي مختبر، جنب سعرنا. loss = كلفة الإرسال أعلى من سعرنا."""
    labs_t, price_t, lc, pc = KINDS[kind]
    labs = [(r[0], r[1]) for r in db.execute(f"SELECT id, name FROM {labs_t} WHERE name<>'Walk-in' ORDER BY name")]
    got = {(r[0], r[1]): r[2] for r in db.execute(f"SELECT {lc}, test_definition_id, {pc} FROM {price_t}")}
    labs = [l for l in labs if any(k[0] == l[0] for k in got)]  # المختبر الفارغ ما ندرجه
    rows = []
    for t, name, our in db.execute("SELECT id, name, CAST(COALESCE(price,0) AS REAL) FROM test_definitions "
                                   "WHERE COALESCE(is_active,1)=1 ORDER BY name"):
        p = [got.get((l, t)) for l, _ in labs]
        have = [x for x in p if x is not None]
        if not have:
            continue
        low = min(have) if kind == "partner" and len(have) > 1 and min(have) < max(have) else None
        loss = kind == "partner" and our > 0 and max(have) > our
        rows.append(dict(name=name, our=our, prices=p, low=low, loss=loss, missing=len(have) < len(p)))
    return dict(labs=[n for _, n in labs], rows=rows)


def data():
    db = get_db()
    init(db)
    db.commit()
    kind = request.args.get("kind") if request.args.get("kind") in KINDS else "partner"
    labs_t, price_t, lc, pc = KINDS[kind]
    labs = [dict(r) for r in db.execute(f"SELECT id, name FROM {labs_t} WHERE name<>'Walk-in' ORDER BY name")]
    lab = request.args.get("lab", type=int) or (labs[0]["id"] if labs else 0)
    rows = [dict(r) for r in db.execute(
        f"""SELECT t.id, t.name, p.{pc} AS price, n.name AS alias FROM {price_t} p
            JOIN test_definitions t ON t.id=p.test_definition_id
            LEFT JOIN lab_test_names n ON n.kind=? AND n.lab_id=p.{lc} AND n.test_id=t.id
            WHERE p.{lc}=? ORDER BY t.name""", (kind, lab))]
    tests = [dict(r) for r in db.execute("SELECT id, name FROM test_definitions WHERE COALESCE(is_active,1)=1 ORDER BY name")]
    if kind == "center" and lab:  # التحاليل الأساسية تظهر دائماً حتى قبل ما ينحط سعرها
        ensure_defaults(db)
        shown = {r["id"] for r in rows}
        rows += [dict(id=r[0], name=r[1], price=None, alias=None) for r in db.execute(
            "SELECT t.id, t.name FROM default_tests d JOIN test_definitions t ON t.id=d.test_id "
            "WHERE COALESCE(t.is_active,1)=1 ORDER BY d.rowid") if r[0] not in shown]
    return dict(kind=kind, labs=labs, lab=lab, rows=rows, tests=tests, cmp=compare(db, kind))


def walkin_discount():
    """نسبة الخصم العام للمريض المباشر؛ تنطبق على الزيارات الجديدة فقط."""
    db = get_db()
    db.execute("CREATE TABLE IF NOT EXISTS walkin_discount(id INTEGER PRIMARY KEY, pct REAL NOT NULL)")
    r = db.execute("SELECT pct FROM walkin_discount WHERE id=1").fetchone()
    return float(r[0]) if r else 0.0


def reprice_on_change():
    """هل تغيير الطبيب/المختبر بزيارة مسجلة يعيد تسعيرها؟ الافتراضي: لا."""
    db = get_db()
    db.execute("CREATE TABLE IF NOT EXISTS reprice_setting(id INTEGER PRIMARY KEY, on_change INTEGER NOT NULL)")
    r = db.execute("SELECT on_change FROM reprice_setting WHERE id=1").fetchone()
    return bool(r and r[0])


def names_import(db, items):
    """يضيف الناقص فقط (حسب المختصر أو الاسم) بدون سعر؛ الموجود عند العميل ما ينلمس."""
    codes, names = set(), set()
    for c, n in db.execute("SELECT code, name FROM test_definitions"):
        codes.add(str(c).strip().lower())
        names.add(str(n).strip().lower())
    added = 0
    for it in items:
        code, name = str(it.get("code") or "").strip(), str(it.get("name") or "").strip()
        if not code or not name or code.lower() in codes or name.lower() in names:
            continue
        db.execute("INSERT INTO test_definitions(code, name, department, price) VALUES(?,?,?,0)",
                   (code, name, str(it.get("department") or "").strip()))
        codes.add(code.lower())
        names.add(name.lower())
        added += 1
    db.commit()
    return added


_locked = None


def locked_codes():
    """مختصرات مكتوبة داخل كود البرنامج (CBC و GUE...)؛ تغييرها يخرب شاشاتها أو يكررها."""
    global _locked
    if _locked is None:
        import glob, os, re
        here = os.path.dirname(os.path.abspath(__file__))
        files = glob.glob(os.path.join(here, "*.py")) + glob.glob(os.path.join(here, "templates", "**", "*.html"), recursive=True)
        _locked = set()
        for p in files:
            with open(p, encoding="utf-8", errors="ignore") as fh:
                _locked.update(re.findall(r"""['"]([A-Z0-9_\-]{2,20})['"]""", fh.read()))
    return _locked


# التحاليل الأساسية للمختبرات المُرسِلة: المختصر ; الاسم ; كيف نعرفه إذا موجود باسم ثاني
DEFAULTS = r"""
CBC;Complete Blood Count;complete blood (count|picture)
BF;Blood Film;^blood film$
RETIC;Retic Count;^retic(ulocyte)?s?( count)?$
COAG;Coagulation Tests;^coagulation (tests?|profile)$
BMA;BMA;bone marrow aspirat
BMBIOPSY;BM Biopsy;bone marrow biopsy|^bmb$
HBELECTRO;Hb Electrophoresis;(hb|h(a)?emoglobin) electrophoresis
HBPREP;Hb Preparation;(hb h|hbh|hb) prep
FLUIDEXAM;Fluid examination;^fluid (exam|analysis)
DDIMER;D-Dimer;\bd[ .-]*dimer
DCT;Direct Coombs Test;\bdirect (coombs|antiglobulin)
ICT;Indirect Coombs Test;\bindirect (coombs|antiglobulin)
RHAB;Rh Antibody Titer;rh.*antibod.*tit
COLDAB;Cold Antibody Titer;cold (antibod|agglutin)
SICKLE;Sickling Test;sickl
DUWEAK;Du (Weak D) Test;weak d\b|\bdu\b
MALARIA;Malaria Film (Thick and Thin);malaria.*(film|smear|thick)|(film|smear).*malaria
"""


def ensure_defaults(db):
    """مرة واحدة: يضيف الناقص من التحاليل الأساسية بدون سعر. بعدها العميل حر يعدّل أو يحذف."""
    import re
    db.execute("CREATE TABLE IF NOT EXISTS default_tests(test_id INTEGER PRIMARY KEY)")
    if db.execute("SELECT 1 FROM default_tests").fetchone():
        return
    have = db.execute("SELECT id, code, name FROM test_definitions ORDER BY COALESCE(is_active,1) DESC, id").fetchall()
    for line in DEFAULTS.strip().splitlines():
        code, name, pattern = line.split(";")
        found = next((r[0] for r in have if str(r[1]).upper() == code), None) or \
            next((r[0] for r in have if re.search(pattern, str(r[2]).strip(), re.I)), None)
        if not found:
            found = db.execute("INSERT INTO test_definitions(code, name, department, price) VALUES(?,?,?,0)",
                               (code, name, "Hematology")).lastrowid
            db.execute("INSERT INTO test_parameters(test_definition_id, name, result_type) VALUES(?,?,'Text')",
                       (found, "Result"))
        db.execute("INSERT OR IGNORE INTO default_tests VALUES(?)", (found,))
    db.commit()


def register(app, roles_required):
    ready = []

    @app.before_request
    def default_tests_once():
        if not ready:
            try:
                ensure_defaults(get_db())
                ready.append(1)
            except Exception as e:
                get_db().rollback()
                print("default tests:", e)

    @app.route("/billing/lab-add", methods=["POST"])
    @roles_required("admin", "accountant")
    def lab_add():
        db, kind = get_db(), request.form.get("kind")
        name = request.form.get("name", "").strip()
        if kind not in KINDS or not name:
            flash("اكتب اسم المختبر.")
            return redirect(url_for("rates", tab="labs"))
        table = KINDS[kind][0]
        row = db.execute(f"SELECT id FROM {table} WHERE lower(name)=lower(?)", (name,)).fetchone()
        if row:
            lab = row[0]
            flash("المختبر موجود أصلاً.")
        else:
            lab = db.execute(f"INSERT INTO {table}(name) VALUES(?)", (name,)).lastrowid
            db.commit()
            flash(f"انضاف {name}.")
        return redirect(url_for("rates", tab="labs", kind=kind, lab=lab))

    @app.context_processor
    def locked_ctx():
        return dict(locked_codes=locked_codes)
    @app.route("/billing/test-names-export")
    @roles_required("admin", "accountant")
    def test_names_export():
        import json
        rows = get_db().execute("SELECT code, name, department FROM test_definitions "
                                "WHERE COALESCE(is_active,1)=1 ORDER BY name").fetchall()
        data = json.dumps([dict(code=r[0], name=r[1], department=r[2]) for r in rows], ensure_ascii=False, indent=1)
        return send_file(io.BytesIO(data.encode("utf-8")), as_attachment=True,
                         download_name="test-names.json", mimetype="application/json")

    @app.route("/billing/test-names-import", methods=["POST"])
    @roles_required("admin", "accountant")
    def test_names_import():
        import json
        try:
            items = json.loads(request.files["file"].read().decode("utf-8-sig"))
            n = names_import(get_db(), items)
            flash(f"انضاف {n} تحليل جديد بدون سعر. الموجود عندك ما تغير.")
        except Exception:
            get_db().rollback()
            flash("الملف مو ملف أسماء تحاليل صحيح؛ ما انضاف شي.")
        return redirect(url_for("rates", tab="add"))

    from flask import got_request_exception

    def log_error(sender, exception, **extra):
        # نحفظ سبب خطأ 500 بملف حتى ينعرف بالضبط
        import os, traceback
        try:
            with open(os.path.join(app.root_path, "lis_error.txt"), "a", encoding="utf-8") as fh:
                fh.write(f"\n--- {date.today()} {request.path}\n")
                fh.write("".join(traceback.format_exception(exception)))
        except Exception:
            pass

    got_request_exception.connect(log_error, app, weak=False)

    @app.context_processor
    def reprice_ctx():
        return dict(reprice_on_change=reprice_on_change)

    @app.route("/billing/reprice-setting", methods=["POST"])
    @roles_required("admin", "accountant")
    def reprice_save():
        reprice_on_change()
        db = get_db()
        db.execute("INSERT OR REPLACE INTO reprice_setting VALUES(1,?)", (1 if request.form.get("on") else 0,))
        db.commit()
        flash("انحفظ الإعداد.")
        return redirect(url_for("rates", tab="catalog"))

    @app.context_processor
    def endpoints_ctx():
        # حتى الصفحة ما تنهار إذا صفحة اختيارية ما محمّلة
        app.config['RATES_ENDPOINTS'] = set(app.view_functions)
        return {}

    @app.context_processor
    def discount_ctx():
        return dict(walkin_discount=walkin_discount)

    @app.route("/billing/walkin-discount", methods=["POST"])
    @roles_required("admin", "accountant")
    def walkin_discount_save():
        pct = min(_num(request.form.get("pct")) or 0.0, 100.0)
        walkin_discount()
        db = get_db()
        db.execute("INSERT OR REPLACE INTO walkin_discount VALUES(1,?)", (pct,))
        db.commit()
        flash(f"الخصم العام صار {pct:g}% للزيارات الجديدة.")
        return redirect(url_for("rates", tab="catalog"))

    @app.context_processor
    def ctx():
        return dict(lab_price_data=data)

    @app.route("/billing/lab-price-list", methods=["POST"])
    @roles_required("admin", "accountant")
    def lab_price_save():
        db, f = get_db(), request.form
        init(db)
        kind, lab = f.get("kind"), f.get("lab", type=int)
        if kind not in KINDS or not lab:
            flash("اختر المختبر أولاً.")
            return redirect(url_for("rates", tab="labs"))
        _, price_t, lc, pc = KINDS[kind]
        ids = f.getlist("tid") + ([f["new_tid"]] if f.get("new_tid") else [])
        for tid in ids:
            new = tid == f.get("new_tid") and f"price_{tid}" not in f
            price = _num(f.get("new_price" if new else f"price_{tid}"))
            if price is None:  # سعر فارغ = حذف من قائمة هذا المختبر
                if new:
                    continue
                db.execute(f"DELETE FROM {price_t} WHERE {lc}=? AND test_definition_id=?", (lab, tid))
                set_name(db, kind, lab, tid, "")
                continue
            db.execute(f"INSERT INTO {price_t} ({lc}, test_definition_id, {pc}) VALUES (?,?,?) "
                       f"ON CONFLICT({lc}, test_definition_id) DO UPDATE SET {pc}=excluded.{pc}", (lab, tid, price))
            set_name(db, kind, lab, tid, f.get("new_alias" if new else f"alias_{tid}"))
        db.commit()
        flash("انحفظت قائمة المختبر.")
        return redirect(url_for("rates", tab="labs", kind=kind, lab=lab))

    @app.route("/billing/catalog-save", methods=["POST"])
    @roles_required("admin", "accountant")
    def catalog_save():
        db, f = get_db(), request.form
        saved, bad = 0, []
        for t in db.execute("SELECT id, code, name, department, price, short_name FROM test_definitions").fetchall():
            i = str(t["id"])
            if "short_" + i in f:      # اختصار العرض (يعمل حتى للرموز المقفلة)
                sn = f["short_" + i].strip()[:30]
                if sn != (t["short_name"] or ""):
                    db.execute("UPDATE test_definitions SET short_name=? WHERE id=?", (sn, t["id"]))
                    saved += 1
            if "name_" + i not in f:
                continue
            name, dep = f["name_" + i].strip() or t["name"], f.get("dep_" + i, "").strip()
            price = _num(f.get("price_" + i))
            price = 0.0 if price is None else price
            code = f.get("code_" + i, "").strip() or t["code"]
            if code != t["code"]:
                taken = db.execute("SELECT 1 FROM test_definitions WHERE lower(code)=lower(?) AND id<>?", (code, t["id"])).fetchone()
                if taken or t["code"] in locked_codes() or code.upper() in locked_codes():
                    bad.append(f"{code} (المختصر مستعمل أو مقفل)")
                    code = t["code"]
            if (code, name, dep, price) == (t["code"], t["name"], t["department"] or "", float(t["price"] or 0)):
                continue
            try:
                db.execute("UPDATE test_definitions SET code=?, name=?, department=?, price=? WHERE id=?", (code, name, dep, price, t["id"]))
                saved += 1
            except Exception:
                bad.append(name)
        db.commit()
        flash(f"انحفظ {saved} تحليل." + (f" تعذّر: {'، '.join(bad)} (الاسم مستعمل؟)" if bad else ""))
        return redirect(url_for("rates", tab="catalog"))

    @app.route("/billing/lab-price-copy", methods=["POST"])
    @roles_required("admin", "accountant")
    def lab_price_copy():
        db, kind, lab = get_db(), request.form.get("kind"), request.form.get("lab", type=int)
        if kind == "center" and lab:  # يضيف الناقص فقط، ولا يغيّر سعراً موجوداً
            db.execute("INSERT OR IGNORE INTO center_test_prices (center_id, test_definition_id, price) "
                       "SELECT ?, id, price FROM test_definitions WHERE COALESCE(is_active,1)=1 AND COALESCE(price,0)>0", (lab,))
            db.commit()
            flash("انضافت أسعارنا للتحاليل الناقصة. عدّل اللي يختلف واحفظ.")
        return redirect(url_for("rates", tab="labs", kind=kind, lab=lab))

    @app.route("/billing/lab-price-compare-export")
    @roles_required("admin", "accountant")
    def lab_price_compare_export():
        import openpyxl
        from openpyxl.styles import Font, PatternFill
        kind = request.args.get("kind")
        kind = kind if kind in KINDS else "partner"
        db = get_db()
        init(db)
        c = compare(db, kind)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.sheet_view.rightToLeft = True
        ws.append(["التحليل", "سعرنا"] + c["labs"])
        for x in ws[1]:
            x.font = Font(bold=True)
            x.data_type = "s"
        for r in c["rows"]:
            ws.append([r["name"], r["our"]] + r["prices"])
            ws.cell(ws.max_row, 1).data_type = "s"
            for col, p in enumerate(r["prices"], 3):
                cell = ws.cell(ws.max_row, col)
                cell.number_format = "#,##0"
                color = None
                if p is not None and kind == "partner" and r["our"] > 0 and p > r["our"]:
                    color = "FECACA"
                elif p is not None and p == r["low"]:
                    color = "BBF7D0"
                if color:
                    cell.fill = PatternFill("solid", fgColor=color)
        ws.column_dimensions["A"].width = 45
        for i in range(2, len(c["labs"]) + 3):
            ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = 18
        ws.freeze_panes = "B2"
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name=f"price-compare-{date.today().isoformat()}.xlsx")

    @app.route("/billing/lab-price-export")
    @roles_required("admin", "accountant")
    def lab_price_export():
        kind, fmt = request.args.get("kind"), request.args.get("fmt")
        kind = kind if kind in KINDS else "partner"
        lab = request.args.get("lab", 0, type=int)
        if fmt not in ("xlsx", "docx", "pdf"):
            fmt = "xlsx"
        db = get_db()
        init(db)
        title, rows = price_list(db, kind, lab)
        if not rows:
            flash("ماكو أسعار بهذي القائمة حتى تتصدّر.")
            return redirect(url_for("rates", tab="labs", kind=kind, lab=lab))
        stem = re.sub(r'[\\/:*?"<>|]', "-", f"{title} {date.today().isoformat()}")
        try:
            raw = build_file(fmt, title, rows)
        except Exception as e:
            current_app.logger.exception("price export")
            flash(f"تعذّر التصدير: {e}")
            return redirect(url_for("rates", tab="labs", kind=kind, lab=lab))
        main = sys.modules.get(current_app.import_name)
        local = getattr(main, "_v88_is_local_request", None)
        if os.name == "nt" and local and local():  # على جهاز المختبر: نحفظ بالمستندات ونفتحه
            out = Path.home() / "Documents" / "ملفات الأسعار" / f"{stem}.{fmt}"
            out.parent.mkdir(parents=True, exist_ok=True)
            try:
                out.write_bytes(raw)
            except PermissionError:
                out = out.with_name(f"{stem} (2).{fmt}")
                out.write_bytes(raw)
            try:
                os.startfile(str(out))
            except OSError:
                pass
            flash(f"انحفظ الملف: {out}")
            return redirect(url_for("rates", tab="labs", kind=kind, lab=lab))
        return send_file(io.BytesIO(raw), as_attachment=True, download_name=f"{stem}.{fmt}")

    @app.after_request
    def keep_imported_names(resp):
        """بعد تطبيق ملف Word/PDF: نحفظ اسم كل تحليل مثل ما مكتوب بملف المختبر."""
        if request.endpoint != "v322_price_import_apply" or request.method != "POST" or resp.status_code >= 400:
            return resp
        try:
            db, f = get_db(), request.form
            init(db)
            kind = "partner" if f.get("kind") == "partner" else "center"
            new = (f.get("new_name") or "").strip()
            row = db.execute(f"SELECT id FROM {KINDS[kind][0]} WHERE name=?", (new,)).fetchone() if new else None
            lab = row[0] if row else f.get("lab_id", type=int)
            if lab:
                for key in f:
                    i = key[4:]
                    if key.startswith("use_") and f.get("tid_" + i, "0") != "0" and f.get("name_" + i):
                        set_name(db, kind, lab, int(f["tid_" + i]), f["name_" + i])
                db.commit()
        except Exception:
            app.logger.exception("keep_imported_names")
        return resp


def sent_names(db, short_lab, short):
    """{(المختبر، الاسم المختصر): اسم التحليل عند ذاك المختبر} لورقة الحسابات."""
    init(db)
    return {(short_lab(r[0]), short.get(r[1], r[1])): r[2] for r in db.execute(
        "SELECT l.name, t.name, n.name FROM lab_test_names n JOIN partner_labs l ON l.id=n.lab_id "
        "JOIN test_definitions t ON t.id=n.test_id WHERE n.kind='partner'")}


def price_list(db, kind, lab):
    """lab=0 → قائمة أسعارنا العامة. يرجّع (العنوان، [(الاسم، السعر)])."""
    if not lab:
        return "قائمة أسعار مختبرنا", [(r[0], r[1]) for r in db.execute(
            "SELECT name, price FROM test_definitions WHERE COALESCE(is_active,1)=1 AND COALESCE(price,0)>0 ORDER BY department, name")]
    labs_t, price_t, lc, pc = KINDS[kind]
    r = db.execute(f"SELECT name FROM {labs_t} WHERE id=?", (lab,)).fetchone()
    rows = db.execute(
        f"""SELECT COALESCE(n.name, t.name), p.{pc} FROM {price_t} p JOIN test_definitions t ON t.id=p.test_definition_id
            LEFT JOIN lab_test_names n ON n.kind=? AND n.lab_id=p.{lc} AND n.test_id=t.id
            WHERE p.{lc}=? ORDER BY t.department, t.name""", (kind, lab)).fetchall()
    what = "أسعار التحاليل المرسلة إلى" if kind == "partner" else "أسعار التحاليل الخاصة بـ"
    return f"{what} {r[0] if r else ''}", [(x[0], x[1]) for x in rows]


def build_file(fmt, title, rows):
    head = ("ت", "التحليل", "السعر")
    body = [(i, n, f"{p:,.0f}") for i, (n, p) in enumerate(rows, 1)]
    buf = io.BytesIO()
    if fmt == "xlsx":
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.sheet_view.rightToLeft = True
        ws.append([title])
        ws.append(list(head))
        for i, (n, p) in enumerate(rows, 1):
            ws.append([i, n, p])
            ws.cell(ws.max_row, 2).data_type = "s"  # اسم يبدأ بـ = يبقى نصاً
            ws.cell(ws.max_row, 3).number_format = "#,##0"
        ws.column_dimensions["B"].width = 50
        ws.column_dimensions["C"].width = 16
        wb.save(buf)
    elif fmt == "docx":
        import docx
        from docx.oxml.ns import qn
        from docx.oxml import OxmlElement
        doc = docx.Document()
        doc.add_heading(title, 1)
        tb = doc.add_table(rows=1, cols=3, style="Table Grid")
        tb._tbl.tblPr.append(OxmlElement("w:bidiVisual"))
        for cell, text in zip(tb.rows[0].cells, head):
            cell.text = text
        for row in body:
            for cell, text in zip(tb.add_row().cells, row):
                cell.text = str(text)
        for p in doc.paragraphs:
            p._p.get_or_add_pPr().append(OxmlElement("w:bidi"))
        doc.save(buf)
    else:
        from accounts_daily import browser
        tr = "".join(f"<tr><td>{i}</td><td dir=auto>{escape(n)}</td><td>{p}</td></tr>" for i, n, p in body)
        html = (f'<meta charset="utf-8"><style>body{{font-family:Tahoma,Arial}}table{{width:100%;border-collapse:collapse}}'
                f'th,td{{border:1px solid #94a3b8;padding:5px;text-align:center}}th{{background:#205072;color:#fff;-webkit-print-color-adjust:exact}}'
                f'tr{{break-inside:avoid}}</style><div dir="rtl"><h2 style="text-align:center">{escape(title)}</h2>'
                f'<table><thead><tr><th>ت</th><th>التحليل</th><th>السعر</th></tr></thead><tbody>{tr}</tbody></table></div>')
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            src, pdf = Path(tmp, "a.html"), Path(tmp, "a.pdf")
            src.write_text(html, "utf-8")
            subprocess.run([browser(), "--headless", "--disable-gpu", "--no-sandbox", "--no-pdf-header-footer",
                            f"--user-data-dir={Path(tmp, 'u')}", f"--print-to-pdf={pdf}", src.as_uri()],
                           check=True, timeout=120, capture_output=True)
            return pdf.read_bytes()
    return buf.getvalue()
