# -*- coding: utf-8 -*-
"""مثبّت باتش LIS: يطلب مسار مجلد البرنامج (نسخة المطوّر)، يأخذ نسخة احتياطية للملفات التي ستُستبدل، ثم ينسخ ملفات الباتش."""
import os, sys, shutil, datetime

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
SKIP_NAMES = {"install_LIS.py", "install_LIS.bat"}


def patch_files():
    out = []
    for root, dirs, files in os.walk(HERE):
        dirs[:] = [d for d in dirs if d != "__pycache__" and not d.startswith("LIS_backup_")]
        for f in files:
            if f in SKIP_NAMES and os.path.abspath(root) == HERE:
                continue
            full = os.path.join(root, f)
            out.append((full, os.path.relpath(full, HERE)))
    return sorted(out, key=lambda x: x[1])


def main():
    files = patch_files()
    if not files:
        print("لم أجد ملفات الباتش بجانب هذا الملف.")
        print("فك الزيب أولاً (Extract All) ثم شغّل install_LIS.bat من المجلد المفكوك، مو من داخل الزيب.")
        return 1

    print("=" * 60)
    print(" تثبيت باتش LIS")
    print("=" * 60)
    print("الملفات اللي راح تنسخ:")
    for _, rel in files:
        print("   -", rel)
    print()
    print("الصق مسار مجلد البرنامج (المجلد اللي بيه app.py عندك) واضغط Enter:")

    target = ""
    while True:
        try:
            raw = input("> ")
        except (EOFError, KeyboardInterrupt):
            print("\nتم الإلغاء. ما تغيّر شي.")
            return 1
        target = os.path.expandvars(os.path.expanduser(raw.strip().strip('"').strip("'").strip()))
        if not target:
            print("ما كتبت مسار. جرّب مرة ثانية:")
            continue
        if not os.path.isdir(target):
            print("هذا المجلد غير موجود. تأكد من المسار وجرّب مرة ثانية:")
            continue
        if not os.path.isfile(os.path.join(target, "app.py")):
            print("هذا المجلد ما بيه app.py، يعني غالباً مو مجلد البرنامج.")
            ans = input("تريد تكمل بنفس المجلد؟ اكتب y للمتابعة، أو Enter لتغيير المسار: ").strip().lower()
            if ans != "y":
                print("الصق المسار الصحيح:")
                continue
        break

    target = os.path.abspath(target)
    if target == HERE:
        print("المسار نفس مجلد الباتش. لازم تلصق مجلد البرنامج، مو مجلد الباتش. ما تغيّر شي.")
        return 1

    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = None
    for base in (os.path.dirname(target), HERE):
        for n in range(1, 50):
            cand = os.path.join(base, "LIS_backup_before_patch_" + stamp + ("" if n == 1 else "_%d" % n))
            if os.path.exists(cand):
                continue
            try:
                os.makedirs(cand)
                backup = cand
                break
            except Exception:
                break
        if backup:
            break
    if not backup:
        print("ما قدرت أسوي مجلد نسخة احتياطية، فما نسخت شي.")
        return 1

    print()
    print("المجلد:", target)
    print("النسخة الاحتياطية:", backup)
    print()
    done, backed, new, failed = 0, 0, 0, []
    for src, rel in files:
        dst = os.path.join(target, rel)
        try:
            if os.path.isfile(dst):
                b = os.path.join(backup, rel)
                os.makedirs(os.path.dirname(b), exist_ok=True)
                shutil.copy2(dst, b)
                backed += 1
            else:
                new += 1
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            done += 1
            print("  OK  ", rel)
        except Exception as e:
            failed.append((rel, str(e)))
            print("  فشل ", rel, "-", e)

    print()
    print("-" * 60)
    print("انتهى: نُسخ %d ملف (استُبدل %d وأُضيف %d جديد)." % (done, backed, new))
    if failed:
        print("ملفات فشل نسخها (تأكد أن البرنامج مسدود وحاول مرة ثانية):")
        for rel, err in failed:
            print("   -", rel, ":", err)
        return 1
    print("لو صار أي خلل ارجع الملفات من:", backup)
    print("الخطوة الجاية: شغّل البرنامج من هذا المجلد وجرّب، وبعدها انشر التحديث.")
    return 0


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    except Exception as e:
        print("خطأ غير متوقع:", e)
    sys.exit(code)
