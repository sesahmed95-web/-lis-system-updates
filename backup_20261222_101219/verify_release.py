# -*- coding: utf-8 -*-
"""v314: فحص اكتمال التحديث قبل الرفع/التوقيع.
   python verify_release.py          -> يفحص المجلد الحالي ويطبع OK أو قائمة المشاكل (exit code 1 عند وجود مشكلة)
   python verify_release.py --write  -> يعيد توليد release_manifest.py (بصمات كل الملفات) — شغّله بعد آخر تعديل وقبل بناء الحزمة
يفحص: BOM بالملفات .py، ترجمة كل .py، قراءة كل القوالب، وجود كل قالب يستدعيه render_template/include/extends،
       مطابقة البصمات لـrelease_manifest.py، ومحاكاة فحص lab_updater (مسارات الحزمة المسموحة + compile + jinja)."""
import hashlib, os, re, sys, tempfile, zipfile, shutil

HERE = os.path.dirname(os.path.abspath(__file__))
TEXT = (".py", ".html", ".js", ".css", ".txt", ".json", ".md")


def _skip(rel):
    return ("__pycache__" in rel or not rel.isascii() or rel.endswith((".pyc", ".db", ".db-wal", ".db-shm")) or rel.startswith(("PDF_Archive", "update_packages")))


def _imported_modules():
    names = set()
    for fn in os.listdir(HERE):
        if fn.endswith(".py") and not _skip(fn):
            try:
                src = open(os.path.join(HERE, fn), encoding="utf-8").read()
            except Exception:
                continue
            names.update(re.findall(r"^\s*(?:import|from)\s+([A-Za-z_][\w]*)", src, re.M))
            names.update(re.findall(r"import_module\(\s*[\"']([\w]+)[\"']", src))
    return names


# ملفات فيها إعدادات/مفاتيح خاصة بالمصمم أو العميل — لا تدخل بالبصمات حتى ما تعطي إنذار كاذب ولا نلمسها
CONFIG_FILES = {"lab_updater.py", "update_publisher.py", "auto_updater.py", "license_manager.py", "lis_client_config.py", "client_builder.py", "client_provision.py", "cloud_sync.py", "ledger_sync.py", "lis_cloud_bridge.py"}


def tracked():
    out = []
    mods = _imported_modules() | {"app", "launcher", "lab_updater", "update_publisher", "verify_release"}
    for fn in sorted(os.listdir(HERE)):
        # فقط وحدات البرنامج الفعلية (المستورَدة) — أدوات الصيانة القديمة (apply_*/fix_*...) لا تدخل بالبصمات
        if fn.endswith(".py") and fn not in ("release_manifest.py",) and not _skip(fn) and fn[:-3] in mods and fn not in CONFIG_FILES:
            out.append(fn)
    for base in ("templates", os.path.join("static", "js")):
        for dp, _dn, fns in os.walk(os.path.join(HERE, base)):
            for fn in sorted(fns):
                rel = os.path.relpath(os.path.join(dp, fn), HERE).replace("\\", "/")
                if not _skip(rel):
                    out.append(rel)
    return out


def digest(path, rel):
    with open(path, "rb") as f:
        d = f.read()
    if rel.endswith(TEXT):
        d = d.replace(b"\r\n", b"\n")
    return hashlib.sha256(d).hexdigest()


def version_label():
    m = re.search(r'jsonify\(version="(v\d+)"', open(os.path.join(HERE, "app.py"), encoding="utf-8").read())
    return m.group(1) if m else "?"


def write_manifest():
    files = {rel: digest(os.path.join(HERE, rel), rel) for rel in tracked()}
    with open(os.path.join(HERE, "release_manifest.py"), "w", encoding="utf-8", newline="\n") as f:
        f.write("# -*- coding: utf-8 -*-\n# يُولَّد تلقائياً بـ verify_release.py --write — لا تعدّله يدوياً\nRELEASE = {\n    \"version\": %r,\n    \"files\": {\n" % version_label())
        for k, v in files.items():
            f.write("        %r: %r,\n" % (k, v))
        f.write("    },\n}\n")
    print("تم توليد release_manifest.py (%d ملف) — نسخة %s" % (len(files), version_label()))


def check():
    errs = []
    files = tracked()
    for rel in files:
        p = os.path.join(HERE, rel)
        if rel.endswith(".py"):
            raw = open(p, "rb").read()
            if raw.startswith(b"\xef\xbb\xbf"):
                errs.append("BOM بأول الملف (يرفض فحص العميل الحزمة كلها): " + rel)
            try:
                compile(raw.decode("utf-8-sig") if False else raw.decode("utf-8"), p, "exec")
            except SyntaxError as e:
                errs.append("خطأ ترجمة %s: %s" % (rel, e))
            except UnicodeDecodeError:
                errs.append("ملف ليس UTF-8: " + rel)
    try:
        import jinja2
        env = jinja2.Environment()
        for rel in files:
            if rel.startswith("templates/") and rel.endswith(".html"):
                try:
                    env.parse(open(os.path.join(HERE, rel), encoding="utf-8").read())
                except Exception as e:
                    errs.append("قالب فيه خطأ %s: %s" % (rel, e))
    except ImportError:
        errs.append("jinja2 غير متوفر لفحص القوالب")
    app_src = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
    for n in sorted(set(re.findall(r"render_template\(\s*[\"']([^\"']+\.html)[\"']", app_src))):
        if not os.path.exists(os.path.join(HERE, "templates", n)):
            errs.append("قالب مفقود يستدعيه app.py: templates/" + n)
    for rel in files:
        if rel.startswith("templates/") and rel.endswith(".html"):
            t = open(os.path.join(HERE, rel), encoding="utf-8").read()
            for m in re.findall(r"{%\s*(?:include|extends|import|from)\s+[\"']([^\"']+)[\"']", t):
                if not os.path.exists(os.path.join(HERE, "templates", m)):
                    errs.append("%s يستدعي قالب مفقود: %s" % (rel, m))
    # البصمات
    try:
        sys.path.insert(0, HERE)
        import importlib
        rm = importlib.import_module("release_manifest")
        man = rm.RELEASE["files"]
        for rel in files:
            if rel not in man:
                errs.append("ملف غير مسجّل بالبصمات (أعد --write): " + rel)
            elif digest(os.path.join(HERE, rel), rel) != man[rel]:
                errs.append("الملف تغيّر بعد توليد البصمات (أعد --write): " + rel)
        for rel in man:
            if not os.path.exists(os.path.join(HERE, rel)):
                errs.append("ملف مسجّل بالبصمات وغير موجود: " + rel)
    except Exception as e:
        errs.append("release_manifest.py غير موجود/تالف: %s (شغّل --write)" % e)
    # محاكاة فحص lab_updater على حزمة (py بالجذر + templates + VERSION)
    try:
        import importlib
        lu = importlib.import_module("lab_updater")
        tmp = tempfile.mkdtemp()
        zp = os.path.join(tmp, "t.zip")
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
            for rel in files:
                if rel.endswith(".py") and "/" not in rel or rel.startswith("templates/"):
                    z.write(os.path.join(HERE, rel), rel)
            z.writestr("VERSION", "1")
        dest = os.path.join(tmp, "x")
        os.makedirs(dest)
        try:
            lu._safe_extract(zp, dest)
            lu._validate_tree(dest)
        except Exception as e:
            errs.append("فحص lab_updater يرفض الحزمة: %s" % e)
        shutil.rmtree(tmp, ignore_errors=True)
    except Exception as e:
        errs.append("تعذّر تحميل lab_updater للمحاكاة: %s" % e)
    return errs


if __name__ == "__main__":
    if "--write" in sys.argv:
        write_manifest()
    errs = check()
    if errs:
        print("✗ فيه %d مشكلة:" % len(errs))
        for e in errs:
            print("  -", e)
        sys.exit(1)
    print("✓ OK — الحزمة جاهزة للرفع (BOM / ترجمة / قوالب / ملفات مفقودة / بصمات / فحص lab_updater)")
