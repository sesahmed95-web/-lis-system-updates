# -*- coding: utf-8 -*-
"""نسخة احتياطية يومية خارج الحاسبة.

الإعداد: ملف backup_outside.txt بجانب lis.db، سطره الأول مسار مجلد موجود
(فلاش، قرص خارجي، أو مجلد مشترك على حاسبة ثانية). بدون الملف ما يصير شي.
النتيجة تنكتب بملف backup_outside_status.txt بنفس المكان.
"""
import os
import sqlite3
import threading
import time

KEEP = 30
PREFIX = "lis_outside_"


def copy_db(src_path, dst_path):
    """نسخ قاعدة sqlite بأمان (يشمل بيانات WAL)."""
    src = sqlite3.connect(src_path, timeout=30)
    try:
        dst = sqlite3.connect(dst_path, timeout=30)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def _check(path):
    """يفتح النسخة ويتأكد أنها سليمة، ويرجع عدد الزيارات بيها."""
    c = sqlite3.connect(path)
    try:
        if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("النسخة تالفة")
        return c.execute("SELECT COUNT(*) FROM visits").fetchone()[0]
    finally:
        c.close()


def _mine(folder):
    return sorted(f for f in os.listdir(folder) if f.startswith(PREFIX) and f.endswith(".db"))


def run_once(db_path, min_interval_h=24):
    """ترجع مسار النسخة الجديدة، أو None إذا ما مطلوبة أو فشلت."""
    base = os.path.dirname(os.path.abspath(db_path))
    cfg = os.path.join(base, "backup_outside.txt")
    if not os.path.isfile(cfg):
        return None

    def status(text):
        with open(os.path.join(base, "backup_outside_status.txt"), "w", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M ") + text + "\n")

    part = None
    try:
        with open(cfg, encoding="utf-8-sig") as f:
            folder = f.readline().strip().strip('"')
        if not os.path.isdir(folder):
            status("فشل: المجلد غير موجود (الفلاش مفصول؟): " + folder)
            return None
        old = _mine(folder)
        if old and time.time() - os.path.getmtime(os.path.join(folder, old[-1])) < min_interval_h * 3600:
            return None
        dst = os.path.join(folder, PREFIX + time.strftime("%Y%m%d_%H%M%S") + ".db")
        part = dst + ".part"
        copy_db(db_path, part)
        visits = _check(part)          # تجربة استرجاع: تنفتح وسليمة
        os.replace(part, dst)
        for name in _mine(folder)[:-KEEP]:
            os.remove(os.path.join(folder, name))
        status("نجحت: %s (عدد الزيارات %d)" % (dst, visits))
        return dst
    except Exception as exc:
        if part and os.path.exists(part):
            os.remove(part)
        status("فشل: %s" % exc)
        return None


def start(db_path):
    def loop():
        time.sleep(60)
        while True:
            run_once(db_path)
            time.sleep(3600)

    threading.Thread(target=loop, daemon=True).start()
