# -*- coding: utf-8 -*-
"""يجمع ملفات الكود والواجهات فقط بملف LIS_files.zip (بدون قاعدة بيانات ولا ملفات مرضى). ما يغيّر أي شي."""
import os, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "LIS_files.zip")
FOLDERS = {"templates": (".html",), "portal_templates": (".html",), "static": (".css", ".js", ".svg")}
SKIP = ("upload", "backup", "archive", "cache", "patient", "__pycache__")


def files():
    for f in os.listdir(HERE):
        if f.lower().endswith(".py"):
            yield f
    for top, exts in FOLDERS.items():
        for root, dirs, names in os.walk(os.path.join(HERE, top)):
            dirs[:] = [d for d in dirs if not any(s in d.lower() for s in SKIP)]
            for n in names:
                if n.lower().endswith(exts):
                    yield os.path.relpath(os.path.join(root, n), HERE)


if not os.path.isfile(os.path.join(HERE, "app.py")):
    print("خلي هذا الملف يم app.py بمجلد البرنامج وشغّله من هناك.")
else:
    count = 0
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in files():
            z.write(os.path.join(HERE, rel), rel)
            count += 1
    print("تم. عدد الملفات:", count)
    print(OUT)
