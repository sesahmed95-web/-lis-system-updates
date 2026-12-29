# -*- coding: utf-8 -*-
"""يجمع كود البرنامج فقط في LIS_code_only.zip. ما يغير ولا يمسح أي شي بالبرنامج.
ضعه بمجلد البرنامج (جنب app.py) وشغّله:  python pack_code.py"""
import os, re, sys, zipfile

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "LIS_code_only.zip")
CODE = (".py", ".html", ".css", ".js", ".bat", ".ps1", ".spec", ".sql", ".md")
SKIP_DIRS = {"venv", ".venv", "env", "python", "node_modules", "__pycache__", ".git", "build", "dist",
             "uploads", "backups", "backup", "logs", "instance"}
SECRET_NAME = re.compile(r"secret|token|api_?key|credential", re.I)
SECRET_TEXT = re.compile(r"sk-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{30,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}")

count, skipped = 0, []
with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    for folder, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith("LIS_backup")]
        for name in files:
            low = name.lower()
            if not (low.endswith(CODE) or low == "requirements.txt") or low.endswith(".min.js"):
                continue
            path = os.path.join(folder, name)
            rel = os.path.relpath(path, ROOT)
            with open(path, "rb") as f:
                data = f.read()
            if SECRET_NAME.search(name) or SECRET_TEXT.search(data.decode("utf-8", "ignore")):
                skipped.append(rel)
                continue
            z.writestr(rel.replace(os.sep, "/"), data)
            count += 1

print("تم: %d ملف، الحجم %.1f MB" % (count, os.path.getsize(OUT) / 1048576))
print(OUT)
if skipped:
    print("ما انضافت هذي الملفات لأن ممكن بيها مفتاح سري:")
    for rel in skipped:
        print("  -", rel)
