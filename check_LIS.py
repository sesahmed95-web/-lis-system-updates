# -*- coding: utf-8 -*-
"""فحص ما قبل التحديث: يقرأ ملفات البرنامج فقط. ما يشغّل البرنامج ولا يفتح قاعدة البيانات."""
import ast, io, json, os, re, sqlite3, sys, glob

ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__)))
OUT = []
BAD = [0]

def say(t):
    OUT.append(t)

def check(title, fn):
    try:
        problems = fn() or []
    except Exception as e:
        problems = ["ما گدر يكمل الفحص: %s: %s" % (type(e).__name__, e)]
    if problems:
        BAD[0] += 1
        say("✘ خلل   | " + title)
        for p in problems:
            say("          - " + p)
    else:
        say("✔ سليم  | " + title)

def read(*p):
    return io.open(os.path.join(ROOT, *p), encoding="utf-8-sig").read()

def py_syntax():
    bad = []
    for f in glob.glob(os.path.join(ROOT, "*.py")):
        try:
            compile(io.open(f, "rb").read(), f, "exec")
        except SyntaxError as e:
            bad.append("%s سطر %s: %s" % (os.path.basename(f), e.lineno, e.msg))
    return bad

def local_modules():
    bad = []
    for f in ("app.py", "accounts_daily.py"):
        tree = ast.parse(read(f))
        nodes = list(tree.body)
        for fn in tree.body:
            if getattr(fn, "name", "") == "register_accounts":
                nodes += fn.body
        for n in nodes:
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module] if isinstance(n, ast.ImportFrom) and n.module else []
            for m in names:
                top = m.split(".")[0]
                if re.match(r"(lab_|lis_|acc|database)", top) and not (os.path.isfile(os.path.join(ROOT, top + ".py")) or os.path.isdir(os.path.join(ROOT, top))):
                    bad.append("%s يحتاج %s.py وهو ما موجود بالمجلد" % (f, top))
    return sorted(set(bad))

def templates():
    import jinja2
    env = jinja2.Environment(extensions=["jinja2.ext.do", "jinja2.ext.loopcontrols"])
    bad = []
    base = os.path.join(ROOT, "templates")
    if not os.path.isdir(base):
        return ["مجلد templates ما موجود"]
    for d, _, files in os.walk(base):
        for f in files:
            if f.endswith(".html"):
                path = os.path.join(d, f)
                try:
                    env.parse(io.open(path, encoding="utf-8-sig").read())
                except jinja2.TemplateSyntaxError as e:
                    bad.append("%s سطر %s: %s" % (os.path.relpath(path, ROOT), e.lineno, e.message))
    return bad

def fluid_nil():
    import jinja2
    s = read("templates", "reports", "fluid_exam_v2.html")
    frag = s[s.index("{% set u_wbc ="):s.index("{% set u_rbc")]
    t = jinja2.Environment().from_string(frag + "[{{ V.wbc }}|{{ u_wbc }}]")
    bad = []
    for value, want in [("Nil", "[Nil|]"), ("Nil. /cmm", "[Nil.|]"), ("NIL /CMM", "[NIL|]"), ("5", "[5|/cmm]")]:
        got = t.render(V={"wbc": value}, U={"wbc": ""}).strip()
        if got != want:
            bad.append("القيمة «%s» طلعت %s والمطلوب %s" % (value, got, want))
    return bad

def report_names():
    want = {"_short_test_name", "_v458_pref", "_v483_field_label", "_v458_report_name", "_td_short_name",
            "_v281_clean_label", "_v281_global_map", "_COMMON_TEST_ABBR", "_SHORT_NAME_SKIP", "_V281_KEY"}
    nodes = [n for n in ast.parse(read("app.py")).body if getattr(n, "name", None) in want
             or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in want)]
    settings = {}
    G = {"re": re, "json": json, "get_setting": lambda db, k, d="": settings.get(k, d),
         "_full_print_names": lambda: set(), "_names_mode": lambda s: "short"}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "app", "exec"), G)
    db = sqlite3.connect(":memory:")   # قاعدة مؤقتة بالذاكرة، مو قاعدتك
    db.row_factory = sqlite3.Row
    db.executescript("""create table test_definitions(id,code,name,short_name);create table test_parameters(test_definition_id,name);
    create table orders(id,visit_id);create table order_tests(id,order_id,test_definition_id);create table lis_rich(order_test_id,key,html);
    insert into test_definitions values(1,'TB','Total Serum Bilirubin','T.Bil');insert into test_parameters values(1,'Total Serum Bilirubin');
    insert into orders values(1,10);insert into order_tests values(5,1,1);""")
    name = lambda visit: G["_v458_report_name"](db, visit, 1, "Total Serum Bilirubin")
    bad = []
    def expect(label, got, w):
        if got != w:
            bad.append("%s: طلع «%s» والمطلوب «%s»" % (label, got, w))
    expect("الافتراضي", name(10), "T.Bil")
    db.execute("insert into lis_rich values(5,'lbl-Total_Serum_Bilirubin','Total Serum Bilirubin:')")
    expect("الاسم الكامل لهذا المريض", name(10), "Total Serum Bilirubin")
    db.execute("delete from lis_rich")
    settings["param_labels"] = json.dumps({"TB": {"Total Serum Bilirubin": "Total Serum Bilirubin"}})
    expect("الاسم الكامل لكل المرضى", name(11), "Total Serum Bilirubin")
    return bad

def rename_dialog():
    s = read("templates", "front_desk", "visit_results_entry.html")
    return [] if "(build() || orig)" in s else ["مربع تعديل اسم الحقل ممكن يحفظ فراغ"]

say("فحص البرنامج في: " + ROOT)
say("")
if not os.path.isfile(os.path.join(ROOT, "app.py")):
    say("✘ هذا المجلد ما بيه app.py. خلي ملفي الفحص بمجلد البرنامج وشغّل من جديد.")
    BAD[0] = 1
else:
    check("ملفات Python بلا أخطاء كتابة", py_syntax)
    check("الملفات المساعدة كلها موجودة", local_modules)
    check("قوالب الصفحات والتقارير بلا أخطاء كتابة", templates)
    check("تقرير الفلود: Nil بلا وحدة", fluid_nil)
    check("اسم التحليل بالتقرير (مختصر وكامل)", report_names)
    check("مربع تعديل اسم الحقل", rename_dialog)
say("")
say("النتيجة: كل الفحوصات سليمة." if not BAD[0] else "النتيجة: أكو %d خلل. لا ترسل التحديث للعميل." % BAD[0])
text = "\n".join(OUT)
try:
    io.open(os.path.join(ROOT, "check_result.txt"), "w", encoding="utf-8-sig").write(text)
except OSError:
    pass
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass
print(text)
sys.exit(1 if BAD[0] else 0)
