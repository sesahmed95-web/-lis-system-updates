# -*- coding: utf-8 -*-
"""v353: إضافات لوحة الحسابات — خطاب الطبيب الفاحص، التقرير المجمع، Excel، الصرفيات، وتعديل الأطباء/المختبرات من الحسابات.
لا يغيّر مبلغ المريض ولا أسعار التحاليل ولا الفاتورة أبداً."""
import io, re
from datetime import date
from urllib.parse import urlencode
from flask import request, jsonify, send_file, redirect, current_app, url_for
import database as d
import accounts_daily as A

FEMALE = {"هدى", "هدي", "اسراء", "أسراء", "إسراء", "مريم", "زينب", "فاطمة", "فاطمه", "رشا", "نور", "سارة", "ساره", "آمنة", "امنه", "رنا", "شيماء", "دعاء", "هبة", "هبه", "رقية", "رقيه", "آلاء", "الاء", "أسماء", "اسماء", "زهراء", "ايمان", "إيمان", "سهى", "لمى"}


def full_doctor(db, short):
    """أطول اسم مسجَّل للطبيب (الثلاثي/الرباعي) احتراماً بالخطاب."""
    names = [A._TITLE.sub("", r[0].strip()).strip() for r in db.execute("SELECT name FROM examining_doctors_list") if A.sd(r[0]) == short]
    return max(names, key=len) if names else re.sub(r"^د\.", "", short).strip()


def is_female(db, short):
    v = d.get_setting(db, "acc_fem_" + short, "")
    if v:
        return v == "1"
    return (full_doctor(db, short).split() or [""])[0] in FEMALE


def doctor_title(db, p, name, leave):
    if len(p) == 7:
        when = f"شهر {A.MONTHS[int(p[5:7]) - 1]} لسنة {p[:4]}"
    elif len(p) == 10:
        when = "يوم " + "/".join(p.split("-")[::-1])
    else:
        a, b = ("/".join(x.split("-")[::-1]) for x in p.split("_"))
        when = f"الفترة من {a} إلى {b}"
    f = is_female(db, name)
    who = f"{'بالدكتورة' if f else 'بالدكتور'} {full_doctor(db, name)} {'المحترمة' if f else 'المحترم'}"
    return f"حسابات {when} الخاصة {who}" + (" مع أجور الإجازة" if leave else "")


def period_doctors(p):
    """أسماء الفاحصين الذين لهم أجور أو إجازة بالفترة."""
    db = A.db_open()
    visits, _ = A.load(db, p)
    names = {f[0] for v in visits for f in v["fees"]}
    if len(p) == 7:
        names |= {A.sd(r[0]) for r in db.execute("SELECT doctor FROM acc_leave WHERE month=? AND amount>0", (p,))}
    db.close()
    return sorted(n for n in names if n)


def combined_html(p):
    """ملف واحد: كشف كل طبيب يبدأ بورقة جديدة، ثم خلاصة الأطباء."""
    names = period_doctors(p)
    pages = [A.build(p, "exam", n)[0] for n in names]
    if not pages:
        return None
    scripts = re.findall(r"<script>.*?</script>", pages[0], re.S)
    bodies = [re.sub(r"<script>.*?</script>", "", x, flags=re.S) for x in pages]
    head = bodies[0][:bodies[0].index('<div dir="rtl" class="sheet')]
    sheets = [b[b.index('<div dir="rtl" class="sheet'):] for b in bodies]
    db = A.db_open()
    visits, _ = A.load(db, p)
    lv = {}
    if len(p) == 7 and request.values.get("il") != "0":
        lv = {A.sd(r[0]): r[1] for r in db.execute("SELECT doctor, amount FROM acc_leave WHERE month=?", (p,))}
    rows, tn, tf, tl = "", 0, 0, 0
    for i, n in enumerate(names, 1):
        fees = [f[2] for v in visits for f in v["fees"] if f[0] == n]
        leave = lv.get(n, 0)
        tn, tf, tl = tn + len(fees), tf + sum(fees), tl + leave
        rows += (f"<tr><td>{i}</td><td>{full_doctor(db, n)}</td><td>{len(fees)}</td><td>{sum(fees):,.0f}</td>"
                 f"<td>{leave:,.0f}</td><td>{sum(fees) + leave:,.0f}</td></tr>")
    db.close()
    summary = ('<div dir="rtl" class="sheet"><h2>خلاصة حسابات الأطباء الفاحصين</h2><table><thead><tr><th>ت</th><th>الطبيب</th><th>عدد الفحوصات</th>'
               f'<th>أجور التحاليل</th><th>أجور الإجازة</th><th>المجموع</th></tr></thead><tbody>{rows}</tbody>'
               f'<tfoot><tr><td colspan="2">المجموع الكلي</td><td>{tn}</td><td>{tf:,.0f}</td><td>{tl:,.0f}</td><td>{tf + tl:,.0f}</td></tr></tfoot></table></div>')
    js = "".join(scripts).replace("const HIDE=", "var HIDE=")
    js = js.replace("SH=document.querySelector('.sheet');", "ALL=document.querySelectorAll('.sheet');")
    js = js.replace("function fit(min){", "for(const SH of ALL){\nfunction fit(min){")
    js = js.replace("el.remove();used=u;\n}}", "el.remove();used=u;\n}}}")
    return head + "<style>.sheet+.sheet{break-before:page}</style>" + "".join(sheets) + summary + js


def save_combined(p):
    import subprocess, tempfile, shutil
    from pathlib import Path
    with A.LOCK:
        html = combined_html(p)
        if html is None:
            return None
        db = A.db_open()
        out = A.target(db, p)
        out = out.with_name(out.stem.replace("حسابات", "حسابات الأطباء الفاحصين", 1) + ".pdf")
        db.close()
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            src, pdf = Path(tmp, "a.html"), Path(tmp, "a.pdf")
            src.write_text(html, "utf-8")
            subprocess.run([A.browser(), "--headless", "--disable-gpu", "--no-sandbox", "--no-pdf-header-footer",
                            f"--user-data-dir={Path(tmp, 'u')}", f"--print-to-pdf={pdf}", src.as_uri()],
                           check=True, timeout=120, capture_output=True)
            shutil.move(str(pdf), out)
        return out


@A.bp.route("/accounts/doctors-pdf")
def doctors_pdf():
    out = save_combined(A.args()[0])
    if out is None:
        return "<meta charset=utf-8><p dir=rtl>ماكو أجور فاحصين بهذه الفترة."
    return send_file(out, as_attachment=not request.args.get("view"))


@A.bp.route("/accounts/doctor-files", methods=["POST"])
def doctor_files():
    """ملف PDF لكل طبيب + الملف المجمع بمجلد الحسابات."""
    p = A.args()[0]
    try:
        names = period_doctors(p)
        for n in names:
            A.save_pdf(p, "exam", n)
        if names:
            save_combined(p)
        db = A.db_open()
        folder = str(A.folder(db) / p[:7])
        db.close()
        return jsonify(ok=True, count=len(names), folder=folder)
    except Exception as e:
        current_app.logger.exception("doctor files")
        return jsonify(ok=False, error=str(e))


@A.bp.route("/accounts/people")
def people_list():
    p = A.args()[0]
    db = A.db_open()
    visits, _ = A.load(db, p)
    db.close()
    return jsonify({k: sorted({n for v in visits for n in A.people(v)[k] if n}) for k in ("exam", "ref", "lab")})


@A.bp.route("/accounts/xlsx")
def xlsx():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    p, kind, name = A.args()
    db = A.db_open()
    visits, general = A.load(db, p)
    wb = Workbook()

    def sheet(ws, title, head, rows, total=None):
        ws.sheet_view.rightToLeft = True
        ws.append([title])
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(head))
        ws.append(head)
        for r in rows:
            ws.append(r)
        if total:
            ws.append(total)
        side = Side(style="thin", color="94A3B8")
        for row in ws.iter_rows(min_row=1, max_row=ws.max_row, max_col=len(head)):
            for c in row:
                c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                c.border = Border(side, side, side, side)
                if isinstance(c.value, str) and c.value.startswith("="):
                    c.data_type = "s"
                if isinstance(c.value, float):
                    c.number_format = "#,##0"
        for c in ws[1]:
            c.font = Font(bold=True, size=13)
        for c in ws[2]:
            c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="205072")
        if total:
            for c in ws[ws.max_row]:
                c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="E2E8F0")
        for i, h in enumerate(head):
            letter = chr(65 + i)
            w = max([len(str(h))] + [len(str(r[i])) for r in rows])
            ws.column_dimensions[letter].width = min(max(w + 3, 8), 45)
        ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True

    ws = wb.active
    if kind and name:
        rows = []
        for v in visits:
            if kind == "ref":
                items = [(v["ref"], v["tests"], v["paid"])]
            else:
                items = [(a, b, c) for a, b, c in (v["fees"] if kind == "exam" else v["sent"])]
            mine = [(t, float(m)) for who, t, m in items if A.norm(who) == A.norm(name)]
            if kind == "exam" and mine:
                mine = [("+".join(t for t, _ in mine).replace(", ", "+"), sum(m for _, m in mine))]
            rows += [[v["day"], v["full_name"], v["age_t"], t, m] for t, m in mine]
        total = sum(r[4] for r in rows)
        leave = 0
        if kind == "exam" and len(p) == 7 and request.values.get("il") != "0":
            r = [x[1] for x in db.execute("SELECT doctor, amount FROM acc_leave WHERE month=?", (p,)) if A.sd(x[0]) == name]
            leave = sum(r)
        if leave:
            rows.append(["", "أجور الإجازة", "", "", float(leave)])
        sp = A.shown(db, p)
        title = doctor_title(db, sp if len(p) != 7 else p, name, leave) if kind == "exam" else f"كشف {name} — {sp.replace('_', ' إلى ')}"
        ws.title = "الكشف"
        sheet(ws, title, ["التاريخ", "اسم المريض", "العمر", "التحاليل", "المبلغ"], rows, ["", "المجموع", "", "", float(total + leave)])
    else:
        ws.title = "المرضى"
        rows = [[v["day"], v["full_name"], v["sex"], v["age_t"], v["ref_s"], v["tests"], float(v["paid"]),
                 v["sent_t"], v["ex_s"],
                 float(v["exp"]), v["notes"] or ""] for v in visits]
        t = A.totals(visits, general)
        sheet(ws, A.default_title(A.shown(db, p) if len(p) != 7 else p, "", "", "الحسابات"), ["التاريخ", "اسم المريض", "الجنس", "العمر", "المرسل", "التحاليل", "الوارد", "التحاليل المرسلة", "الطبيب الفاحص", "صرفيات المريض", "الملاحظات"],
              rows, ["", "المجموع", "", "", "", "", float(t["paid"]), float(t["sent"]), float(t["fees"]), float(t["vexp"]), ""])
        sheet(wb.create_sheet("الصرفيات"), "الصرفيات العامة", ["التاريخ", "النوع", "المبلغ", "البيان"],
              [[g["day"], g["kind"], float(g["amount"]), g["note"]] for g in general], ["", "المجموع", float(t["gexp"]), ""])
    stem = A.target(db, p, kind, name).stem
    db.close()
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    if request.args.get("save"):
        db = A.db_open()
        out = A.target(db, p, kind, name).with_suffix(".xlsx")
        db.close()
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            out.write_bytes(buf.getvalue())
        except PermissionError:
            return jsonify(ok=False, error="الملف مفتوح بالإكسل — أغلقه ثم أعد المحاولة")
        opened = False
        local, launch = A.lis("_v88_is_local_request"), A.lis("_v208_open_pdf")
        if local and launch and local():
            try:
                launch(str(out))
                opened = True
            except Exception:
                pass
        return jsonify(ok=True, path=str(out), opened=opened)
    return send_file(buf, as_attachment=True, download_name=stem + ".xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@A.bp.route("/accounts/expense-edit", methods=["POST"])
def expense_edit():
    f, db = request.form, A.db_open()
    if f.get("delete"):
        db.execute("DELETE FROM acc_expense WHERE id=?", (f["id"],))
    else:
        date.fromisoformat(f["day"])
        db.execute("UPDATE acc_expense SET day=?, kind=?, amount=?, note=? WHERE id=?",
                   (f["day"], f.get("kind_x", ""), float(f["amount"]), f.get("note", ""), f["id"]))
    db.commit()
    db.close()
    return redirect(request.referrer or "/accounts")


def _tests(db, vid):
    sn = A.short_names(db)
    return [dict(id=r["id"], name=sn.get(r["name"], r["name"]), lab=r["forwarded_lab_name"] or "", cost=r["forwarded_cost"] or 0, tid=r["tid"])
            for r in db.execute("SELECT ot.id, td.id AS tid, td.name, ot.forwarded_lab_name, ot.forwarded_cost FROM order_tests ot "
                                "JOIN orders o ON o.id=ot.order_id JOIN test_definitions td ON td.id=ot.test_definition_id WHERE o.visit_id=?", (vid,))]


@A.bp.route("/accounts/visit/<int:vid>", methods=["GET", "POST"])
def visit_people(vid):
    db = A.db_open()
    v = db.execute("SELECT v.*, p.full_name, rc.name AS center FROM visits v JOIN patients p ON p.id=v.patient_id "
                   "LEFT JOIN referral_centers rc ON rc.id=v.referral_center_id WHERE v.id=?", (vid,)).fetchone()
    if not v:
        db.close()
        return jsonify(ok=False, error="الزيارة غير موجودة (ربما انمسحت)"), 404
    exam_now = (v["examining_doctor"] or "").strip()
    if request.method == "GET":
        need = {r["id"] for r in d.get_examining_tests(db)}
        out = dict(ok=True, need=[t["name"] for t in _tests(db, vid) if t["tid"] in need], card=url_for("patient_card", visit_id=vid), name=v["full_name"], age=db.execute("SELECT age FROM patients WHERE id=?", (v["patient_id"],)).fetchone()[0] or "",
                   ref=(db.execute("SELECT full_name FROM doctors WHERE id=?", (v["doctor_id"],)).fetchone() or [""])[0],
                   expected=v["expected_ready_text"] or "",
                   doctors=[r[0] for r in db.execute("SELECT full_name FROM doctors ORDER BY full_name")], center=v["center"] or "", examiner=exam_now, tests=_tests(db, vid),
                   examiners=[r[0] for r in db.execute("SELECT name FROM examining_doctors_list ORDER BY sort_order")],
                   centers=[r[0] for r in db.execute("SELECT name FROM referral_centers ORDER BY name")],
                   labs=sorted({r[0] for r in db.execute("SELECT DISTINCT forwarded_lab_name FROM order_tests") if r[0]}))
        db.close()
        return jsonify(out)
    j = request.get_json(silent=True) or {}
    try:
        for key, col in (("name", "full_name"), ("age", "age")):
            val = str(j.get(key) or "").strip()
            if val:
                db.execute(f"UPDATE patients SET {col}=? WHERE id=?", (val, v["patient_id"]))
        ref = str(j.get("ref") or "").strip()
        if ref:   # الأسعار ما تتغير
            row = db.execute("SELECT id FROM doctors WHERE full_name=?", (ref,)).fetchone()
            did = row[0] if row else db.execute("INSERT INTO doctors(full_name) VALUES(?)", (ref,)).lastrowid
            db.execute("UPDATE visits SET doctor_id=? WHERE id=?", (did, vid))
            db.execute("UPDATE order_tests SET doctor_id=? WHERE order_id IN (SELECT id FROM orders WHERE visit_id=?)", (did, vid))
        exp = str(j.get("expected") or "").strip()[:60]
        if exp != (v["expected_ready_text"] or ""):
            when = A.lis("parse_expected_text")(exp) if exp else None
            db.execute("UPDATE visits SET expected_ready_text=?, expected_ready_at=? WHERE id=?",
                       (exp or None, when.strftime("%Y-%m-%dT%H:%M") if when else None, vid))
        exam = (j.get("examiner") or "").strip()
        if exam and (exam != exam_now or not d.examining_fee_breakdown(db, vid)):
            db.execute("UPDATE visits SET examining_doctor=? WHERE id=?", (exam, vid))
            db.execute("UPDATE order_tests SET examining_doctor=? WHERE order_id IN (SELECT id FROM orders WHERE visit_id=?)", (exam, vid))
            d.recompute_examining_doctor_fee(db, vid)
            db.execute("DELETE FROM acc_edit WHERE k LIKE ?", (f"{vid}|fee|%",))
        center = (j.get("center") or "").strip()
        if center and center != (v["center"] or ""):
            cid = A.lis("find_or_create_referral_center")(db, center)
            db.execute("UPDATE visits SET referral_center_id=? WHERE id=?", (cid, vid))   # السعر لا يتغير
            db.execute("DELETE FROM acc_edit WHERE k=?", (f"{vid}|ref",))
        lab, chosen = (j.get("lab") or "").strip(), {int(x) for x in j.get("lab_tests") or []}
        if chosen:   # اسم المختبر فقط — الكلفة مقفلة ولا تتغير
            picked = [t for t in _tests(db, vid) if t["id"] in chosen]
            if not lab or any(not t["lab"] for t in picked):
                raise ValueError("إضافة أو إلغاء الإرسال يغير المبالغ — يتعدل من بيانات المريض")
            for t in picked:
                db.execute("UPDATE order_tests SET forwarded_lab_name=? WHERE id=?", (lab, t["id"]))
                head = f"{vid}|sent|{A.short_lab(t['lab'])}|{t['name']}"
                r = db.execute("SELECT val FROM acc_edit WHERE k=?", (head,)).fetchone()
                if r:   # مبلغ معدّل سابقاً ينتقل مع الاسم الجديد
                    db.execute("DELETE FROM acc_edit WHERE k=?", (head,))
                    db.execute("INSERT OR REPLACE INTO acc_edit VALUES(?,?)", (f"{vid}|sent|{A.short_lab(lab)}|{t['name']}", r[0]))
        db.commit()
        try:
            import cloud_sync
            cloud_sync.trigger()   # حتى يتحدث وقت النتيجة بصفحة المريض
        except Exception:
            pass
    except Exception as e:
        current_app.logger.exception("accounts visit edit")
        db.close()
        return jsonify(ok=False, error=str(e)), 500
    db.close()
    log = A.lis("log_action")
    if log:
        try:
            log("Update", "visit", vid, "accounts: examiner/center/lab")
        except Exception:
            pass
    return jsonify(ok=True)


UI = """
<style>
.ui{padding-bottom:70px}
.ui .act{position:fixed;bottom:0;left:0;right:0;z-index:50;background:#fff;border-top:2px solid #205072;padding:8px 14px;display:flex;gap:8px;flex-wrap:wrap;margin:0;box-shadow:0 -3px 10px #0002}
body.tab-exp .ui>:not(.bar):not(.act):not(script):not(style):not(dialog){display:none!important}
body.tab-exp .ui .act, body.tab-exp .ui .tiles, body.tab-exp .ui .cap, body.tab-exp .ui .qs, body.tab-exp .ui .al, body.tab-exp .ui .warn{display:none!important}
.xt{width:100%;margin-top:8px}.xt input{width:100%;box-sizing:border-box}.xt form{display:contents}
.pname{color:#1d4ed8;text-decoration:underline;cursor:pointer}
.vx{padding:0 6px!important;margin-inline-start:4px;font-size:12px}
dialog#vd{border:2px solid #205072;border-radius:12px;width:min(520px,92vw);direction:rtl}
#vd label{display:flex;flex-direction:column;gap:3px;margin:8px 0}#vd .ck{flex-direction:row;display:inline-flex;margin:2px 0 2px 12px}
</style>
"""

JS = """
<dialog id="vd"><h3 id="vdn"></h3>
<button type="button" id="vdfull">💰 تعديل السعر والواصل والتحاليل (بطاقة المريض)</button>
<div id="vdneed" style="color:#b45309;margin-top:6px"></div>
<label>اسم المريض<input id="vdpn"></label><label>العمر<input id="vdage"></label>
<label>الطبيب المرسل<input id="vdref" list="vdrefl"></label><datalist id="vdrefl"></datalist>
<label>وقت النتيجة المتوقع (مثلاً: 3 أيام)<input id="vdexp"></label>
<label>المختبر / الجهة المرسِلة لنا<input id="vdc" list="vdcl"></label><datalist id="vdcl"></datalist>
<label>الطبيب الفاحص<select id="vde"></select></label>
<fieldset id="vdf"><legend>تغيير اسم المختبر الذي أرسلنا له (أشّر التحليل)</legend><div id="vdt"></div>
<label>اسم المختبر الصحيح<input id="vdl" list="vdll"></label><datalist id="vdll"></datalist>
</fieldset>

<button type="button" class="ok" id="vdsave">حفظ</button> <button type="button" class="alt" onclick="document.getElementById('vd').close()">إلغاء</button>
<div style="border-top:1px solid #ddd;margin-top:12px;padding-top:8px"><label>حذف هذه الزيارة نهائياً (مع تحاليلها ونتائجها وفاتورتها) — كلمة مرور الحذف<input type="password" id="vddp" autocomplete="new-password"></label><button type="button" id="vddel" style="background:#b91c1c;color:#fff">حذف الزيارة</button></div></dialog>
<dialog id="pc" style="width:97vw;max-width:97vw;height:94vh;padding:0;border:2px solid #205072;border-radius:10px"><div style="display:flex;justify-content:space-between;align-items:center;padding:4px 10px;direction:rtl"><b id="pcn"></b><button type="button" onclick="document.getElementById('pc').close()">✕ إغلاق والرجوع للحسابات</button></div><iframe id="pcf" style="width:100%;height:calc(94vh - 46px);border:0"></iframe></dialog>
<dialog id="cx_xd" style="border:2px solid #205072;border-radius:12px;width:min(460px,92vw);direction:rtl"><h3>تصدير مخصص</h3>
<label style="display:block;margin:6px 0">من <input type="date" id="cx_xf"></label><label style="display:block;margin:6px 0">إلى <input type="date" id="cx_xt"></label>
<label style="display:block;margin:6px 0">نوع الكشف <select id="cx_xk"><option value="">كل الحسابات</option><option value="exam">طبيب فاحص</option><option value="ref">مختبر / جهة مرسلة لنا</option><option value="lab">مختبر أرسلنا له</option></select></label>
<label style="display:block;margin:6px 0">الاسم <select id="cx_xn" disabled></select></label>
<button type="button" onclick="xgo('view')">عرض</button> <button type="button" onclick="xgo('pdf')">PDF</button> <button type="button" onclick="xgo('xlsx')">Excel</button> <button type="button" class="alt" onclick="document.getElementById('cx_xd').close()">إغلاق</button></dialog>
<script>
var VID=0;
function $v(i){return document.getElementById(i)}
function opts(l,a){l.innerHTML='';a.forEach(x=>l.append(new Option(x,x)))}
async function vd(id){
 if(typeof editing!=='undefined'&&editing)return alert('احفظ التعديلات أولاً');
 const j=await (await fetch('/accounts/visit/'+id)).json(); if(!j.ok)return alert(j.error);
 VID=id;$v('vdn').textContent=j.name;$v('vdc').value=j.center;$v('vdpn').value=j.name;$v('vdage').value=j.age;$v('vdref').value=j.ref;$v('vdexp').value=j.expected;opts($v('vdrefl'),j.doctors);opts($v('vdcl'),j.centers);opts($v('vdll'),j.labs);
 const s=$v('vde');s.innerHTML='';s.add(new Option('— بدون تغيير —',''));j.examiners.forEach(x=>s.add(new Option(x,x)));s.value=j.examiners.includes(j.examiner)?j.examiner:'';
 $v('vdt').innerHTML='';j.tests.filter(t=>t.lab).forEach(t=>{const l=document.createElement('label');l.className='ck';const c=document.createElement('input');c.type='checkbox';c.value=t.id;l.append(c,' '+t.name+(t.lab?' ← '+t.lab:''));$v('vdt').append(l)});
 $v('vddp').value='';$v('vdl').value='';$v('vdf').hidden=!j.tests.some(t=>t.lab);$v('vdneed').textContent=j.need.length?'يحتاج طبيب فاحص: '+j.need.join(' ، '):'';$v('vdfull').onclick=()=>card(j.card,j.name);$v('vd').showModal()}
$v('vdsave').onclick=async()=>{
 const body={name:$v('vdpn').value,age:$v('vdage').value,ref:$v('vdref').value,expected:$v('vdexp').value,center:$v('vdc').value,examiner:$v('vde').value,lab:$v('vdl').value,lab_tests:[...document.querySelectorAll('#vdt input:checked')].map(x=>+x.value)};
 const j=await (await fetch('/accounts/visit/'+VID,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})).json().catch(()=>({ok:false,error:'تعذّر الحفظ'}));
 if(!j.ok)return alert(j.error);location.reload()};
$v('vddel').onclick=async()=>{if(!confirm('حذف الزيارة نهائياً؟ '+$v('vdn').textContent))return;
 const r=await (await fetch('/api/delete/visit/'+VID,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password:$v('vddp').value})})).json().catch(()=>({ok:false,error:'تعذّر الحذف'}));
 if(!r.ok)return alert(r.error);location.reload()};
function card(u,n){$v('vd').close();$v('pcn').textContent=n;$v('pcf').src=u;$v('pc').showModal()}
$v('pc').addEventListener('close',()=>location.reload());
document.querySelectorAll('td[data-k$="|name"]').forEach(c=>{const id=+c.dataset.k.split('|')[0];if(!id)return;c.classList.add('pname');c.title='اضغط لتعديل بيانات المريض وحساباته';
 c.addEventListener('click',()=>{if(!c.isContentEditable)vd(id)})});
function xp(){let a=$v('cx_xf').value,b=$v('cx_xt').value||a;if(!a)return '';if(b<a)[a,b]=[b,a];return a===b?a:a+'_'+b}
async function xnames(){const k=$v('cx_xk').value,s=$v('cx_xn');s.innerHTML='';s.disabled=!k;if(!k||!xp())return;
 const j=await (await fetch('/accounts/people?p='+xp())).json();j[k].forEach(n=>s.add(new Option(n,n)));if(!j[k].length)s.add(new Option('ماكو أسماء بهذه الفترة',''))}
function xopen(){const x='{{P}}';if(!$v('cx_xf').value){const d=x.split('_');$v('cx_xf').value=x.length===7?x+'-01':d[0];$v('cx_xt').value=x.length===7?x+'-'+String(new Date(+x.slice(0,4),+x.slice(5),0).getDate()).padStart(2,'0'):(d[1]||d[0])}xnames();$v('cx_xd').showModal()}
['cx_xf','cx_xt','cx_xk'].forEach(i=>$v(i).onchange=xnames);
function xgo(t){const p=xp(),k=$v('cx_xk').value,n=$v('cx_xn').value;if(!p)return alert('حدد التاريخ');if(k&&!n)return alert('اختر الاسم');
 const u='p='+p+'&kind='+k+'&name='+encodeURIComponent(n)+'&il='+($v('il').checked?1:0)+'&o='+$v('o').value;
 if(t==='view')location.href='/accounts?'+u;else if(t==='pdf')window.open('/accounts/pdf?view=1&'+u);
 else fetch('/accounts/xlsx?save=1&'+u).then(r=>r.json()).then(j=>{if(!j.ok)alert(j.error);else if(!j.opened)alert('انحفظ الملف:\\n'+j.path)}).catch(()=>alert('تعذّر إنشاء الملف'))}
function q(){return 'p={{P}}&kind={{K}}&name={{N}}&il='+($v('il').checked?1:0)+'&o='+$v('o').value}
async function xl(){const j=await (await fetch('/accounts/xlsx?save=1&'+q())).json().catch(()=>({ok:false,error:'تعذّر إنشاء الملف'}));
 if(!j.ok)return alert(j.error);if(!j.opened)alert('انحفظ الملف:\\n'+j.path)}
function allPdf(){window.open('/accounts/doctors-pdf?view=1&'+q())}
async function allFiles(){const j=await (await fetch('/accounts/doctor-files?'+q(),{method:'POST'})).json();alert(j.ok?(j.count?'انحفظت ملفات '+j.count+' أطباء + الملف المجمع في:\\n'+j.folder:'ماكو أجور فاحصين بهذه الفترة'):j.error)}
</script>
"""
