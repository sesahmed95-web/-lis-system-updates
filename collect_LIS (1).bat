@python -x "%~f0" & pause & exit /b
# -*- coding: utf-8 -*-
"""يجمع كود البرنامج فقط بملف مضغوط صغير. يقرأ فقط، ما يغيّر ولا يمسح أي شي."""
import os, sys, zipfile

try:
    os.system("chcp 65001 >nul")
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

OUT_NAME = "LIS_for_claude.zip"
CODE = {".py", ".html", ".htm", ".js", ".css", ".bat", ".spec"}
ASSET = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".woff", ".woff2", ".ttf", ".json"}
MAX_CODE, MAX_ASSET = 8 * 1024 * 1024, 300 * 1024
SKIP_ALWAYS = {"__pycache__", ".git", "node_modules", "venv", ".venv", "env", "build", "dist", "site-packages", "python"}
SKIP_DATA = {"uploads", "upload", "instance", "data", "logs", "archive", "archives", "attachments", "results",
             "reports", "pdf", "pdfs", "patients", "backups", "backup", "exports"}
SECRET = ("secret", "credential", "token", "password", "private", ".env", "apikey", "api_key")


def wanted(rel, size):
    parts = rel.lower().split("/")
    name, ext = parts[-1], os.path.splitext(parts[-1])[1]
    if any(s in name for s in SECRET):
        return False
    if name.startswith("requirements") and ext == ".txt":
        return True
    if ext in CODE:
        return size <= MAX_CODE
    if ext in ASSET and parts[0] in ("static", "templates"):
        return size <= MAX_ASSET
    return False


def collect(root, out):
    files, skipped = [], []
    for base, dirs, names in os.walk(root):
        rel_base = os.path.relpath(base, root).replace("\\", "/")
        in_templates = rel_base.split("/")[0] == "templates"
        keep = []
        for d in dirs:
            low = d.lower()
            if (low in SKIP_ALWAYS or low.startswith(("lis_backup", "backup_", "_bak")) or low == "whatsapp_profile" or (low in SKIP_DATA and not in_templates)
                    or os.path.isfile(os.path.join(base, d, "pyvenv.cfg"))):
                skipped.append(os.path.relpath(os.path.join(base, d), root).replace("\\", "/") + "/")
            else:
                keep.append(d)
        dirs[:] = keep
        for n in names:
            full = os.path.join(base, n)
            rel = os.path.relpath(full, root).replace("\\", "/")
            if os.path.abspath(full) == out or n == "collect_LIS.bat":
                continue
            try:
                size = os.path.getsize(full)
            except OSError:
                continue
            if wanted(rel, size):
                files.append((full, rel))
            elif os.path.splitext(n)[1].lower() in CODE | {".json"}:
                skipped.append(rel)
    return files, skipped


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    print("الصق مسار مجلد البرنامج (الي بيه app.py) واضغط Enter:")
    raw = input("> ").strip().strip('"').strip()
    root = os.path.abspath(raw or here)
    if not os.path.isfile(os.path.join(root, "app.py")):
        print("هذا المجلد ما بيه app.py. تأكد من المسار وشغّل الملف مرة ثانية.")
        return
    out = os.path.join(here, OUT_NAME)
    files, skipped = collect(root, out)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for full, rel in files:
            z.write(full, rel)
        z.writestr("_skipped.txt", "\n".join(sorted(skipped)))
    print("تم: %d ملف، الحجم %.1f MB" % (len(files), os.path.getsize(out) / 1048576))
    print("ارفع هذا الملف:", out)


main()
