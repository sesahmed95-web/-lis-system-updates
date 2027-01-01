# -*- coding: utf-8 -*-
"""يجمع ملفات برنامج LIS للمراجعة بزيب واحد. يقرأ فقط: ما يغيّر ولا يمسح أي شي.
ما ياخذ بيانات المرضى ولا الإعدادات ولا كلمات المرور."""
import os, sys, sqlite3, zipfile, tempfile, datetime

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

CODE = (".py", ".html", ".js", ".css", ".bat", ".spec")
SKIP = ("__pycache__", "node_modules", "venv", "backup", "archive", "upload", "media", "python", "dist", "build", ".git")
CATALOG = ("test_definitions", "test_parameters", "reference_ranges")  # تعريفات التحاليل فقط


def ask(text):
    return input(text + "\n> ").strip().strip('"').strip("'")


def code_files(root):
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not any(s in d.lower() for s in SKIP)]
        for name in files:
            if name.lower().endswith(CODE) and name != "collect_LIS.py":
                yield os.path.join(folder, name)


def find_db(root):
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if "backup" not in d.lower()]
        found += [os.path.join(folder, f) for f in files if f.lower().endswith((".db", ".sqlite", ".sqlite3"))]
    return max(found, key=os.path.getsize) if found else ""


def empty_copy(source, target):
    """نسخة من بنية القاعدة: كل الجداول فارغة إلا تعريفات التحاليل."""
    src = sqlite3.connect("file:%s?mode=ro" % source.replace("\\", "/").replace("?", "%3f").replace("#", "%23"), uri=True)
    dst = sqlite3.connect(target)
    items = src.execute("SELECT type, name, sql FROM sqlite_master WHERE sql IS NOT NULL "
                        "AND name NOT LIKE 'sqlite_%'").fetchall()
    for kind, name, sql in items:
        if kind == "table":
            dst.execute(sql)
    for name in CATALOG:
        if any(k == "table" and n == name for k, n, _s in items):
            rows = src.execute('SELECT * FROM "%s"' % name).fetchall()
            if rows:
                dst.executemany('INSERT INTO "%s" VALUES (%s)' % (name, ",".join("?" * len(rows[0]))), rows)
    dst.commit()
    dst.close()
    src.close()


def main():
    root = ask("الصق مسار مجلد البرنامج (اللي بيه app.py) واضغط Enter:")
    if not os.path.isfile(os.path.join(root, "app.py")):
        print("هذا المجلد ما بيه app.py. ما انسوّى شي.")
        return
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "LIS_review_%s.zip" % datetime.datetime.now().strftime("%Y%m%d_%H%M"))
    count = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path in code_files(root):
            z.write(path, os.path.relpath(path, root))
            count += 1
        db = find_db(root) or ask("ما لكيت قاعدة البيانات. الصق مسار ملفها، أو Enter للتخطي:")
        if db and os.path.isfile(db):
            with tempfile.TemporaryDirectory() as tmp:
                clean = os.path.join(tmp, "schema_only.db")
                try:
                    empty_copy(db, clean)
                    z.write(clean, "schema_only.db")
                    print("انضافت بنية القاعدة (بدون مرضى).")
                except Exception as e:
                    print("ما قدرت أقرأ القاعدة:", e)
        else:
            print("ما انضافت قاعدة البيانات.")
    print("تم: %d ملف\nالزيب: %s" % (count, out))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("خطأ:", e)
    input("اضغط Enter للإغلاق")
