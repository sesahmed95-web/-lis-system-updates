# -*- coding: utf-8 -*-
"""v323 — طباعة كشوفات حسابات المختبرات دفعة واحدة. ملف جديد، لا يعدّل أي جدول.
 (1) مختبرات ترسل لنا تحاليل (referral_centers)  — يستخدم نفس قالب الكشف الحالي لكل مختبر.
 (2) مختبرات نرسل لها تحاليل (partner_labs / order_tests.forwarded_*) — كشف: كلفة الشهر، المسدَّد، الرصيد السابق، المتبقي.
 الافتراضي: كل مختبر بصفحة (أو ملف) مستقلة وليس كلهم بورقة واحدة. الإخراج: PDF واحد (كل مختبر يبدأ بصفحة جديدة) أو ZIP (ملف لكل مختبر).
"""
import io
import re
import zipfile
from datetime import datetime

from flask import flash, redirect, render_template, request, send_file, url_for


def _merge_pdfs(paths, out_path):
    """يدمج ملفات PDF بالترتيب. يرجّع True عند النجاح، False لو ما توفرت مكتبة دمج."""
    for mod in ("pypdf", "PyPDF2"):
        try:
            m = __import__(mod)
            w = m.PdfWriter()
            for p in paths:
                for pg in m.PdfReader(p).pages:
                    w.add_page(pg)
            with open(out_path, "wb") as f:
                w.write(f)
            return True
        except ImportError:
            continue
    try:
        import fitz
        out = fitz.open()
        for p in paths:
            with fitz.open(p) as d:
                out.insert_pdf(d)
        out.save(out_path)
        return True
    except ImportError:
        return False


def register(app, get_db, roles_required, to_pdf, safe_name, note_get, get_setting, center_data, log_action):
    ROLES = ("admin", "accountant", "supervisor")

    def ensure(db):
        db.execute("CREATE TABLE IF NOT EXISTS partner_labs (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, is_active INTEGER DEFAULT 1)")
        db.execute("CREATE TABLE IF NOT EXISTS partner_lab_payments (id INTEGER PRIMARY KEY AUTOINCREMENT, lab_name TEXT NOT NULL, "
                   "amount REAL NOT NULL, paid_at TEXT NOT NULL, note TEXT, created_at TEXT)")

    def month_arg():
        m = request.values.get("month") or datetime.now().strftime("%Y-%m")
        return m if re.fullmatch(r"\d{4}-\d{2}", m) else datetime.now().strftime("%Y-%m")

    # ---------- بيانات المختبرات التي نرسل لها ----------
    def partner_names(db):
        ensure(db)
        names = {r[0] for r in db.execute("SELECT name FROM partner_labs").fetchall()}
        names |= {r[0] for r in db.execute("SELECT DISTINCT forwarded_lab_name FROM order_tests WHERE COALESCE(forwarded_lab_name,'')<>''").fetchall()}
        names |= {r[0] for r in db.execute("SELECT DISTINCT lab_name FROM partner_lab_payments").fetchall()}
        return sorted(n for n in names if n)

    def partner_data(db, month, name):
        cost_all = db.execute("SELECT COALESCE(SUM(ot.forwarded_cost),0) FROM order_tests ot JOIN orders o ON o.id=ot.order_id JOIN visits v ON v.id=o.visit_id "
                              "WHERE ot.forwarded_lab_name=? AND substr(v.created_at,1,7)<=?", (name, month)).fetchone()[0]
        det = db.execute("SELECT substr(v.created_at,1,10) AS d, p.full_name AS patient, td.name AS test, ot.forwarded_cost AS cost "
                         "FROM order_tests ot JOIN orders o ON o.id=ot.order_id JOIN visits v ON v.id=o.visit_id JOIN patients p ON p.id=v.patient_id "
                         "JOIN test_definitions td ON td.id=ot.test_definition_id WHERE ot.forwarded_lab_name=? AND COALESCE(ot.forwarded_cost,0)>0 "
                         "AND substr(v.created_at,1,7)=? ORDER BY v.created_at", (name, month)).fetchall()
        pays = db.execute("SELECT paid_at, amount, note FROM partner_lab_payments WHERE lab_name=? AND substr(paid_at,1,7)=? ORDER BY paid_at", (name, month)).fetchall()
        paid_all = db.execute("SELECT COALESCE(SUM(amount),0) FROM partner_lab_payments WHERE lab_name=? AND substr(paid_at,1,7)<=?", (name, month)).fetchone()[0]
        cost_m = sum(float(r["cost"] or 0) for r in det)
        paid_m = sum(float(r["amount"] or 0) for r in pays)
        return {"name": name, "rows": [dict(r) for r in det], "pays": [dict(r) for r in pays], "cost_month": cost_m, "paid_month": paid_m,
                "prev_balance": (cost_all - cost_m) - (paid_all - paid_m), "balance": cost_all - paid_all, "count": len(det)}

    def header_ctx(db):
        lp = get_setting(db, "logo_path", "")
        return {"lab_title": get_setting(db, "app_name_ar", "") or get_setting(db, "app_name", ""),
                "logo_url": url_for("static", filename=lp) if lp else None}

    # ---------- الصفحة الرئيسية ----------
    @app.route("/management/lab-statements", endpoint="v323_lab_statements")
    @roles_required(*ROLES)
    def hub():
        db = get_db()
        month = month_arg()
        centers = []
        for c in db.execute("SELECT id, name FROM referral_centers WHERE name != 'Walk-in' ORDER BY name").fetchall():
            lab, rows, by_day, by_test, total = center_data(db, c["id"], month)
            if rows:
                centers.append({"id": c["id"], "name": c["name"], "count": len(rows), "total": total})
        partners = [d for d in (partner_data(db, month, n) for n in partner_names(db)) if d["count"] or d["paid_month"] or d["balance"]]
        return render_template("management/lab_statements.html", month=month, centers=centers, partners=partners)

    # ---------- الطباعة / التصدير ----------
    @app.route("/management/lab-statements/print", methods=["POST"], endpoint="v323_lab_statements_print")
    @roles_required(*ROLES)
    def print_all():
        import pdf_export
        db = get_db()
        month = month_arg()
        kind = request.form.get("kind", "center")
        fmt = request.form.get("fmt", "pdf")
        sel = request.form.getlist("sel")
        if not sel:
            flash("اختر مختبراً واحداً على الأقل.")
            return redirect(url_for("v323_lab_statements", month=month))
        jobs = []                                   # (اسم الملف, html)
        if kind == "partner":
            hc = header_ctx(db)
            datas = [partner_data(db, month, n) for n in sel]
            if fmt == "zip":
                jobs = [(d["name"], render_template("management/partner_statement_print.html", labs=[d], month=month, **hc)) for d in datas]
            else:
                jobs = [("partner_labs_%s" % month, render_template("management/partner_statement_print.html", labs=datas, month=month, **hc))]
        else:
            for cid in sel:
                if not str(cid).isdigit():
                    continue
                lab, rows, by_day, by_test, total = center_data(db, int(cid), month)
                if not lab:
                    continue
                jobs.append((lab["name"], render_template("management/print_referral_lab_statement.html", lab=lab, acct_note=note_get(db, "lab", int(cid), month),
                                                          by_day=by_day, by_test=by_test, total=total, month=month)))
        if not jobs:
            flash("لا توجد بيانات للطباعة.")
            return redirect(url_for("v323_lab_statements", month=month))
        files = []
        try:
            for i, (nm, html) in enumerate(jobs):
                pth = pdf_export.make_temp_pdf_path("%s_%s_%d" % (safe_name(nm), month, i))
                to_pdf(html, request.url_root, pth)
                files.append((nm, pth))
        except Exception as exc:  # noqa: BLE001
            flash("❌ تعذّر توليد PDF: %s" % exc)
            return redirect(url_for("v323_lab_statements", month=month))
        try:
            log_action("PDF", "lab_statements", 0, "%s %s n=%d %s" % (kind, month, len(files), fmt))
        except Exception:
            pass
        if len(files) == 1:
            return send_file(files[0][1], as_attachment=True, download_name="%s_%s.pdf" % (safe_name(files[0][0]), month), mimetype="application/pdf")
        if fmt != "zip":                              # PDF واحد: كل مختبر يبدأ بصفحة جديدة
            out = pdf_export.make_temp_pdf_path("lab_statements_%s_%s" % (kind, month))
            if _merge_pdfs([p for _, p in files], out):
                return send_file(out, as_attachment=True, download_name="lab_statements_%s_%s.pdf" % (kind, month), mimetype="application/pdf")
            flash("لدمج الملفات بملف واحد ثبّت:  pip install pypdf  — أرسلتُ لك ملفاً مضغوطاً (ZIP) لكل مختبر ملفه بدلاً من ذلك.")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            used = set()
            for nm, p in files:
                base = "%s_%s" % (safe_name(nm), month)
                while base in used:
                    base += "_"
                used.add(base)
                z.write(p, base + ".pdf")
        buf.seek(0)
        return send_file(buf, as_attachment=True, download_name="lab_statements_%s_%s.zip" % (kind, month), mimetype="application/zip")
