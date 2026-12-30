# -*- coding: utf-8 -*-
"""ينقل مجلدات _bak* و backup_* إلى مجلد خارج البرنامج. ما يمسح أي شي.
ما يلمس مجلد backups (نسخ قاعدة البيانات) ولا أي ملف منفرد."""
import os, re, shutil, sys, time

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

OLD = re.compile(r"^(_bak|backup_)", re.I)


def find(root):
    return sorted(d for d in os.listdir(root) if OLD.match(d) and os.path.isdir(os.path.join(root, d)))


def move(root):
    dest = os.path.join(os.path.dirname(root), os.path.basename(root) + "_old_copies", time.strftime("%Y%m%d_%H%M%S"))
    moved, failed = [], []
    for name in find(root):
        try:
            os.makedirs(dest, exist_ok=True)
            shutil.move(os.path.join(root, name), os.path.join(dest, name))
            moved.append(name)
        except OSError as e:
            failed.append("%s: %s" % (name, e))
    return dest, moved, failed


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    names = find(here)
    if not names:
        print("ماكو مجلدات قديمة.")
    else:
        print("\n".join(names))
        if input("\nانقل %d مجلد خارج البرنامج؟ اكتب y: " % len(names)).strip().lower() == "y":
            dest, moved, failed = move(here)
            print("انتقل %d إلى: %s" % (len(moved), dest))
            for f in failed:
                print("ما انتقل:", f)
