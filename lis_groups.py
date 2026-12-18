"""v300 (Coag كاملة + Bone Marrow + Blood Banking) / v299 (مختصرات + Coagulation ضمن Hematology) / v298: قوائم التحاليل تابعة لأقسامها (Biochemistry / Immunology ...) + قسم خاص للتحاليل الشاملة.
تُحفظ بإعداد test_groups_json. كل قائمة: name, tests, aliases, price, section (اسم القسم), section_id, hide.
section فاضي = قائمة شاملة/عامة (تظهر بقسم «التحاليل الشاملة»)."""
import json, re
from flask import request, jsonify

VER = 7

# v300: تحاليل التخثر الموجودة أصلًا بقسم Hematology تنضم لقائمة Coag (تُضاف للقائمة المحفوظة أيضًا عند الترقية)
COAG_V4 = ["ADAMTS13 Activity|ADAMTS13ACTI|ADAMTS13", "AT III|ATIII|Antithrombin III Activity|Antithrombin III|AT3", "CT|Clotting Time", "LA|Lupus Anticoagulant", "PT,INR|PTINR", "von Willebrand Factor Activity (RCo)|vWF Activity|vWF:RCo|VONWILLEBRAN", "vWF:Ag|von Willebrand Factor Antigen|VWFAG"]
SEED_BB_ONE = ["ABO/Rh|ABO Rh|ABO|Blood Group|ABO Blood Group"]
NEW_V4 = {"bonemarrow", "bloodbanking"}   # قوائم v300 الجديدة (تُضاف للمخزون القديم بدون إرجاع قوائم حذفها العميل)

# اسم العرض | أسماء بديلة (للمطابقة مع الموجود حتى ما يتكرر) | اختصارات تكتبها بحقل التحاليل | القسم
SEED = [
 ("Renal Function Test", ["Blood Urea|Urea", "S. Creatinine|Serum Creatinine|Creatinine|Creat", "Uric Acid|Serum Uric Acid|UA", "S. Calcium|Total Serum Calcium|Calcium|Ca", "Corrected S. Calcium|Corrected Calcium", "S. Albumin|Serum Albumin|Albumin|Alb", "S. Protein|Total Serum Protein|Total Protein", "ACR (Albumin/Creatinine Ratio)|Urine Albumin / Creatinine Ratio|ACR", "PCR (Protein/Creatinine Ratio)|Urine Protein / Creatinine Ratio|PCR Ratio"], ["RFT", "Renal Function Tests", "KFT"], "Biochemistry"),
 ("Diabetic Profile", ["FBS|Fasting Blood Glucose|Fasting Blood Sugar", "RBS|Random Blood Glucose|Random Blood Sugar", "HbA1c|Glycated Hemoglobin", "Insulin|Serum Insulin|Fasting Insulin", "HOMA-IR|HOMO IR", "GTT (Glucose Tolerance Test)|Glucose Tolerance Test|GTT"], [], "Biochemistry"),
 ("Lipid Profile", ["Triglycerides|TG|S. Triglycerides", "Cholesterol|Total Cholesterol|Chol", "HDL|HDL Cholesterol", "LDL|LDL Cholesterol", "VLDL|S. VLDL|VLDL Cholesterol"], ["Lipid", "Lipid Panel"], "Biochemistry"),
 ("Liver Function Test", ["ALT|Alanine Aminotransferase|SGPT", "AST|Aspartate Aminotransferase|SGOT", "ALP|Alkaline Phosphatase", "TSB|Total Serum Bilirubin|Total Bilirubin", "Direct TSB|Direct Serum Bilirubin|Direct Bilirubin", "Indirect TSB|Indirect Serum Bilirubin|Indirect Bilirubin", "GGT|Gamma-Glutamyl Transferase"], ["LFT", "Liver Function Tests"], "Biochemistry"),
 ("Iron Study", ["S. Iron|Serum Iron|Iron", "TIBC|Total Iron Binding Capacity", "S. Ferritin|Ferritin|Serum Ferritin", "S. Ferritin Saturation|Transferrin Saturation|TSAT"], ["S.Iron Study", "Iron Studies", "Iron Profile"], "Biochemistry"),
 # v298: قوائم جديدة تابعة للكيمياء
 ("TFT", ["TSH|Thyroid Stimulating Hormone|Thyroid Stimulating Hormone (TSH)", "T3|Total T3|Triiodothyronine", "T4|Total T4|Thyroxine", "FT3|Free T3|Free Triiodothyronine", "FT4|Free T4|Free Thyroxine", "Tg|Thyroglobulin", "ATG|Anti-TG|Anti TG|Anti-Thyroglobulin|Anti Thyroglobulin", "Anti-TPO|AntiTPO|Anti TPO|Anti Thyroid Peroxidase"], ["Thyroid Function Test", "Thyroid Function Tests", "Thyroid Profile"], "Biochemistry"),
 ("Vitamins", ["Vit D3|Vitamin D3|Vitamin D (25-Hydroxy)|Vit D|Vitamin D|25-OH Vitamin D", "B12|Vit B12|Vitamin B12|Cyanocobalamin"], [], "Biochemistry"),
 ("Fertility", ["FSH|Follicle Stimulating Hormone", "E2|Estradiol|Estrogen", "Progesterone|PROG", "LH|Luteinizing Hormone", "PRL|Prolactin", "AMH|Anti-Mullerian Hormone|Anti Mullerian Hormone", "TSH|Thyroid Stimulating Hormone|Thyroid Stimulating Hormone (TSH)"], ["Fertility Test", "Fertility Profile"], "Biochemistry"),
 # v299: التخثر ضمن أمراض الدم (FVII/FVIII/FXI كما فُهمت من الكتابة)
 ("Coag", ["PT|Prothrombin Time|Prothrombin Time (PT)", "aPTT|APTT|PTT|Activated Partial Thromboplastin Time", "INR|International Normalized Ratio|International Normalized Ratio (INR)", "Fib|Fibrinogen", "D-Dimer|D Dimer|DDimer", "BT|Bleeding Time", "FII|F II|Factor II", "FV|F V|Factor V", "F VII|FVII|Factor VII", "F VIII|FVIII|Factor VIII|Factor VIII Assay", "F IX|FIX|Factor IX|Factor IX Assay", "F X|FX|Factor X", "F XI|FXI|Factor XI", "F XII|FXII|Factor XII", "F XIII|FXIII|Factor XIII", "TT|Thrombin Time", "Protein C|Protein C Activity", "Protein S|Protein S Activity", "PFT|Platelet Function Test|Platelet Function|Platelet Function (Coagulometer)"] + COAG_V4, ["Coagulation", "Coagulation Test", "Coag Profile"], "Hematology"),
 # v300: نخاع العظم + مصرف الدم ضمن أمراض الدم
 ("Bone Marrow", ["BMA|Bone Marrow Aspirate|Bone Marrow Aspiration", "BMB|Bone Marrow Biopsy"], ["Bone Marrow Panel"], "Hematology"),
 ("Blood Banking", ["ABO/Rh|ABO Rh|ABO|Blood Group|ABO Blood Group", "Du (Weak positive)|Du|Weak D|Weak Positive D", "Rh Anti-body titer|Rh Antibody titer|Rh Antibody Titre|Anti-D titer", "Cold Anti body titer|Cold Antibody titer|Cold Agglutinin titer", "DCT|Direct Coombs Test|Direct Coombs", "ICT|Indirect Coombs Test|Indirect Coombs"], ["Blood Bank", "Blood Bank Panel"], "Hematology"),
 # v298: قوائم جديدة تابعة للمناعة
 ("Celiac", ["tTG IgA|Anti-tTG IgA|Anti tissue IgA|Anti-tissue transglutaminase IgA", "tTG IgG|Anti-tTG IgG|Anti tissue IgG|Anti-tissue transglutaminase IgG", "AGA IgA|Gliadin IgA|Anti-Gliadin IgA", "AGA IgG|Gliadin IgG|Anti-Gliadin IgG", "EMA|Endomysial Antibody|Anti-Endomysial|Endomisal"], ["Celiac Screen", "Coeliac Screen"], "Immunology"),
 ("SLE", ["ANA|Antinuclear Antibody (ANA)|Antinuclear Antibody", "dsDNA|Anti-dsDNA|Anti dsDNA|Anti ds-DNA|Anti dDNA", "SS-A|Anti SS-A|Anti-SSA|Anti-Ro", "SS-B|Anti SS-B|Anti-SSB|Anti-La", "Anti-Jo-1|Anti-JO1|Anti-GO1|Anti Jo-1", "aPL IgM|Antiphospholipid IgM|Anti-phospholipid IgM|Antiphosph IgM", "aPL IgG|Antiphospholipid IgG|Anti-phospholipid IgG|Antiphosph IgG", "aCL IgG|Anticardiolipin IgG", "aCL IgM|Anticardiolipin IgM"], ["SLE Profile"], "Immunology"),
]
COMPREHENSIVE = ["التحليل الشامل الذهبي", "التحليل الشامل الفضي", "التحليل الشامل البسيط"]


def _n(s):
    return re.sub(r"[^a-z0-9\u0600-\u06ff]", "", (s or "").lower())


def install(app, d):
    get_db, login_required = d["get_db"], d["login_required"]

    def _sections(db):
        by_name = {}
        for r in db.execute("SELECT id, name, dept_name FROM sections"):
            for k in (r["name"], r["dept_name"]):
                if k:
                    by_name.setdefault(_n(k), r["id"])
        return by_name

    def _make_group(db, index, title, members, comp, section):
        ids = []
        dept = section or "Biochemistry"
        for m in members:
            alts = m.split("|")
            tid = next((index[_n(a)] for a in alts if _n(a) in index), None)
            if tid is None:
                code = "G_" + _n(alts[0]).upper()[:20]
                row = db.execute("SELECT id FROM test_definitions WHERE code=?", (code,)).fetchone()
                if row:
                    tid = row["id"]
                    db.execute("UPDATE test_definitions SET is_active=1 WHERE id=?", (tid,))
                else:
                    tid = db.execute("INSERT INTO test_definitions (code, name, short_name, department, report_group, sample_type, price, is_active, is_examining_test) VALUES (?,?,?,?,?,?,0,1,0)",
                                     (code, alts[0], alts[0], dept, dept + " Tests", "Blood" if dept == "Hematology" else "Serum")).lastrowid
                index.setdefault(_n(alts[0]), tid)
            if title == "Iron Study":
                db.execute("UPDATE test_definitions SET department='Biochemistry', report_group='Biochemistry Tests' WHERE id=?", (tid,))
            if tid not in ids:
                ids.append(tid)
        return {"name": title, "tests": ids, "aliases": comp, "price": None, "section": section or "", "hide": True}

    def _index(db):
        index = {}
        for r in db.execute("SELECT id, code, name, short_name FROM test_definitions WHERE is_active=1"):
            for k in (r["name"], r["short_name"], r["code"]):
                index.setdefault(_n(k), r["id"])
        return index

    def _resolve_ids(db, groups):
        """يربط كل قائمة بـ section_id الحالي (حتى لو انغيّر اسم القسم لاحقًا يبقى الربط)."""
        by_name = _sections(db)
        for g in groups:
            g["section_id"] = by_name.get(_n(g.get("section"))) if g.get("section") else None
        return groups

    def seed(db):
        index = _index(db)
        _move_coag(db)
        groups = [_make_group(db, index, t, m, c, s) for t, m, c, s in SEED]
        groups += [{"name": n, "tests": [], "aliases": [], "price": None, "section": "", "hide": True} for n in COMPREHENSIVE]
        try:
            from database import sync_test_sections
            sync_test_sections(db)
        except Exception:
            pass
        return _resolve_ids(db, groups)

    RENAMES = {"Thyroid Function Test (TFT)": "TFT", "Fertility Test": "Fertility", "Celiac Screen": "Celiac", "SLE Profile": "SLE"}

    def _move_coag(db):
        """كل تحاليل قسم Coagulation تنتقل لقسم Hematology (يُنشأ إن لم يوجد). لا يُحذف أي شيء."""
        try:
            secs = db.execute("SELECT id, name, dept_name FROM sections").fetchall()
            hem = next((r for r in secs if _n(r["name"]) == "hematology" or _n(r["dept_name"]) == "hematology"), None)
            coag = [r["id"] for r in secs if _n(r["name"]) in ("coagulation", "coag") or _n(r["dept_name"]) in ("coagulation", "coag")]
            if hem is None:
                if not coag:
                    return
                nxt = db.execute("SELECT COALESCE(MAX(sort_order),0)+1 AS n FROM sections").fetchone()["n"]
                hid = db.execute("INSERT INTO sections (name, parent_id, dept_name, sort_order) VALUES ('Hematology', NULL, 'Hematology', ?)", (nxt,)).lastrowid
                dept = "Hematology"
            else:
                hid, dept = hem["id"], (hem["dept_name"] or hem["name"])
            if coag:
                db.execute("UPDATE test_definitions SET section_id=?, department=? WHERE section_id IN (%s)" % ",".join("?" * len(coag)), [hid, dept] + coag)
            db.execute("UPDATE test_definitions SET section_id=?, department=? WHERE section_id IS NULL AND LOWER(TRIM(COALESCE(department,''))) IN ('coagulation','coag')", (hid, dept))
        except Exception as e:
            print("coag move skipped:", e)

    def migrate(db, groups, from_ver=1):
        """للمخزون القديم (v295): يضيف حقل القسم لكل قائمة (بالاستنتاج من أعضائها) ويضيف القوائم الجديدة الناقصة."""
        by_name = _sections(db)
        names = {}
        for r in db.execute("SELECT id, name FROM sections"):
            names[r["id"]] = r["name"]
        legacy = {_n(t): s for t, _m, _c, s in SEED}
        for g in groups:
            if "section" in g:
                continue
            if g.get("name") in COMPREHENSIVE or not g.get("tests"):
                g["section"], g["section_id"] = "", None
            elif _n(g["name"]) in legacy:
                g["section"] = legacy[_n(g["name"])]
            else:
                cnt = {}
                for r in db.execute("SELECT section_id FROM test_definitions WHERE id IN (%s)" % ",".join("?" * len(g["tests"])), g["tests"]):
                    if r["section_id"]:
                        cnt[r["section_id"]] = cnt.get(r["section_id"], 0) + 1
                top = max(cnt.items(), key=lambda kv: kv[1]) if cnt else None
                if top and top[1] * 2 >= len(g["tests"]):
                    g["section"], g["section_id"] = names.get(top[0], ""), top[0]
                else:
                    g["section"], g["section_id"] = "", None
            g.setdefault("hide", True)
        for g in groups:                       # مختصرات أسماء القوائم الجديدة
            nn = RENAMES.get(g.get("name"))
            if nn and _n(nn) not in {_n(x.get("name")) for x in groups}:
                g["name"] = nn
        db.execute("UPDATE test_definitions SET name='Anti-Jo-1', short_name='Anti-Jo-1' WHERE code='G_ANTIGO1'")
        _move_coag(db)
        have = {_n(g.get("name")) for g in groups}
        for g in groups:
            have.update(_n(a) for a in (g.get("aliases") or []))
        index = None
        # v300: تحاليل التخثر الموجودة تنضم لقائمة Coag المحفوظة (يُضاف الناقص فقط)
        cg = next((x for x in groups if _n(x.get("name")) in ("coag", "coagulation")), None)
        if cg is not None and from_ver < 4:
            index = index or _index(db)
            fresh = _make_group(db, index, "Coag", COAG_V4, [], "Hematology")
            for tid in fresh["tests"]:
                if tid not in cg["tests"]:
                    cg["tests"].append(tid)
        # v301: ABO/Rh تحليل واحد (بسعر واحد وبنفس الاسم بالطباعة) — يصحّح أي نسخة فيها ABO و Rh منفصلين
        bb = next((x for x in groups if _n(x.get("name")) == "bloodbanking"), None)
        if bb is not None and from_ver in (4, 5):
            index = index or _index(db)
            one = _make_group(db, index, "Blood Banking", SEED_BB_ONE, [], "Hematology")["tests"]
            split = [r["id"] for r in db.execute("SELECT id FROM test_definitions WHERE code IN ('G_ABO','G_RH')")]
            bb["tests"] = one + [i for i in bb["tests"] if i not in one and i not in split]
            for sid in split:
                db.execute("UPDATE test_definitions SET is_active=0 WHERE id=?", (sid,))
        # v302: تحليل «Blood Bank» المنفرد ينضم لقائمة Blood Banking (ما يطلع بعد خارجها)
        bb2 = next((x for x in groups if _n(x.get("name")) == "bloodbanking"), None)
        if bb2 is not None and from_ver < 7:
            al = bb2.setdefault("aliases", [])
            if "bloodbank" not in {_n(a) for a in al}:
                al.append("Blood Bank")
        for t, m, c, s in SEED:
            if _n(t) in have:
                continue
            if from_ver >= 3 and _n(t) not in NEW_V4:
                continue                       # مخزون v298/v299: لا نرجع قوائم حذفها العميل
            index = index or _index(db)
            groups.append(_make_group(db, index, t, m, c, s))
        try:
            from database import sync_test_sections
            sync_test_sections(db)
        except Exception:
            pass
        for g in groups:
            if g.get("section") and not g.get("section_id"):
                g["section_id"] = by_name.get(_n(g["section"])) or _sections(db).get(_n(g["section"]))
        return groups

    def _cols(db):
        return {r["name"] for r in db.execute("PRAGMA table_info(test_definitions)")}

    @app.route("/api/tests/removed")
    @login_required
    def api_tests_removed():
        """v302: التحاليل المخفية/المحذوفة من قائمة الطلبات (للاسترجاع)."""
        db = get_db()
        cols = _cols(db)
        cond = ["COALESCE(is_active,1)=0"]
        for c in ("is_hidden", "hidden"):
            if c in cols:
                cond.append("COALESCE(%s,0)=1" % c)
        rows = db.execute("SELECT id, code, name, short_name, department FROM test_definitions WHERE " + " OR ".join(cond) + " ORDER BY department, name").fetchall()
        return jsonify(ok=True, tests=[{"id": r["id"], "code": r["code"], "name": r["name"], "short": r["short_name"], "dept": r["department"]} for r in rows])

    @app.route("/api/tests/<int:tid>/restore", methods=["POST"])
    @login_required
    def api_test_restore(tid):
        db = get_db()
        cols = _cols(db)
        sets = ["is_active=1"] + ["%s=0" % c for c in ("is_hidden", "hidden") if c in cols]
        db.execute("UPDATE test_definitions SET " + ", ".join(sets) + " WHERE id=?", (tid,))
        db.commit()
        return jsonify(ok=True)

    @app.route("/api/test-groups", methods=["GET", "POST"])
    @login_required
    def api_test_groups():
        db = get_db()
        if request.method == "POST":
            groups = (request.get_json(silent=True) or {}).get("groups")
            if not isinstance(groups, list):
                return jsonify(ok=False), 400
            d["set_setting"](db, "test_groups_ver", str(VER))
        else:
            raw = d["get_setting"](db, "test_groups_json", "")
            if raw:
                groups = json.loads(raw)
                if str(d["get_setting"](db, "test_groups_ver", "1")) == str(VER):
                    return jsonify(ok=True, groups=groups)
                try:
                    fv = int(d["get_setting"](db, "test_groups_ver", "1") or 1)
                except Exception:
                    fv = 1
                groups = migrate(db, groups, fv)
                d["set_setting"](db, "test_groups_ver", str(VER))
                d["set_setting"](db, "test_groups_json", json.dumps(groups, ensure_ascii=False))
                db.commit()
                return jsonify(ok=True, groups=groups, created=True)
            groups = seed(db)
            d["set_setting"](db, "test_groups_ver", str(VER))
        d["set_setting"](db, "test_groups_json", json.dumps(groups, ensure_ascii=False))
        db.commit()
        return jsonify(ok=True, groups=groups, created=request.method == "GET")
