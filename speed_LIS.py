# -*- coding: utf-8 -*-
"""قياس سرعة فتح صفحة إدخال النتائج. يشتغل على نسخة مؤقتة من القاعدة، بلا إنترنت وبلا مهام خلفية."""
import cProfile, io, os, pathlib, pstats, re, shutil, socket, sqlite3, sys, tempfile, threading, time, collections

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = []
def say(t=""):
    OUT.append(t); 
def finish():
    text = "\n".join(OUT)
    p = os.path.join(ROOT, "speed_report.txt")
    io.open(p, "w", encoding="utf-8-sig").write(text)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    print(text)
    if os.name == "nt":
        os.system('start notepad "%s"' % p)

def main(tmp):
    os.chdir(ROOT); sys.path.insert(0, ROOT)
    import database
    real = database.DB_PATH
    if not os.path.isfile(real):
        say("ما لگيت lis.db بمجلد البرنامج. شغّل الأداة من المجلد الي بيه قاعدتك."); return
    copy = os.path.join(tmp, "lis.db")
    src = sqlite3.connect(pathlib.Path(real).as_uri() + "?mode=ro", uri=True)
    dst = sqlite3.connect(copy); src.backup(dst); src.close()
    say("حجم قاعدة البيانات: %.1f MB" % (os.path.getsize(real) / 1048576.0))
    for t in ("patients", "visits", "order_tests", "results"):
        try:
            say("  %s: %d" % (t, dst.execute("select count(*) from " + t).fetchone()[0]))
        except sqlite3.Error:
            pass
    row = dst.execute("""select o.visit_id, count(*) n from order_tests ot join orders o on o.id=ot.order_id
        group by o.visit_id order by (o.visit_id > (select max(id)-50 from visits)) desc, n desc limit 1""").fetchone()
    dst.close()
    if not row:
        say("ما أكو زيارة بيها تحاليل."); return
    database.DB_PATH = copy

    # منع الإنترنت والمهام الخلفية أثناء القياس
    def no_net(*a, **k):
        raise OSError("network off during measurement")
    socket.socket.connect = no_net; socket.socket.connect_ex = no_net; socket.create_connection = no_net
    threading.Thread.start = lambda self: None

    stat = collections.Counter(); sql = collections.defaultdict(lambda: [0, 0.0])
    class Timed(sqlite3.Connection):
        def execute(self, q, *a):
            t = time.perf_counter()
            try:
                return super().execute(q, *a)
            finally:
                d = time.perf_counter() - t
                key = re.sub(r"'[^']*'|\"[^\"]*\"|\b\d+\b", "?", " ".join(str(q).split()))[:130]
                stat["q"] += 1; stat["qt"] += d; sql[key][0] += 1; sql[key][1] += d
        def close(self):
            t = time.perf_counter(); super().close(); stat["ct"] += time.perf_counter() - t
    real_connect = sqlite3.connect
    def connect(*a, **k):
        k.setdefault("factory", Timed)
        t = time.perf_counter(); c = real_connect(*a, **k); stat["n"] += 1; stat["nt"] += time.perf_counter() - t
        return c
    sqlite3.connect = connect

    t = time.perf_counter()
    import app as A
    say("وقت تشغيل البرنامج (مرة وحدة): %.1f ث" % (time.perf_counter() - t))
    cl = A.app.test_client()
    # جلسة مختبر على النسخة المؤقتة مباشرة (بدون كلمة مرور الواجهة)
    u = sqlite3.connect(copy).execute("select id, branch_id from users order by username='__interface_lab__' desc limit 1").fetchone()
    with cl.session_transaction() as ses:
        ses["interface"] = "lab"; ses["role"] = "admin"; ses["full_name"] = "speed test"
        if u:
            ses["user_id"], ses["branch_id"] = u
    url = "/front-desk/visits/%d/results" % row[0]
    say("عدد التحاليل بالزيارة المقاسة: %d" % row[1]); say("")
    for i in range(5):
        stat.clear(); sql.clear()
        t = time.perf_counter(); r = cl.get(url); d = time.perf_counter() - t
        if r.status_code != 200:
            say("الصفحة ما انفتحت (رمز %s -> %s). صوّر هاي الرسالة ودزها." % (r.status_code, r.headers.get("Location", ""))); return
        say("فتحة %d: %.2f ث | فتح القاعدة %d مرة (%.2f ث) | استعلامات %d (%.2f ث) | إغلاق %.2f ث | حجم الصفحة %d KB"
            % (i + 1, d, stat["n"], stat["nt"], stat["q"], stat["qt"], stat["ct"], len(r.data) // 1024))
    say(""); say("أبطأ الاستعلامات (عدد المرات، مجموع الوقت):")
    for k, (n, s) in sorted(sql.items(), key=lambda x: -x[1][1])[:10]:
        say("  %4d  %.3f  %s" % (n, s, k))
    pr = cProfile.Profile(); pr.enable(); cl.get(url); pr.disable()
    for order, title in (("tottime", "وين يروح الوقت (الدالة نفسها):"), ("cumulative", "وين يروح الوقت (مع الي تستدعيه):")):
        s = io.StringIO(); pstats.Stats(pr, stream=s).strip_dirs().sort_stats(order).print_stats(25)
        say(""); say(title); say(s.getvalue()[s.getvalue().find("ncalls"):].rstrip())

tmp = tempfile.mkdtemp(prefix="lis_speed_")
try:
    main(tmp)
except Exception as e:
    import traceback
    say("صار خطأ: %s: %s" % (type(e).__name__, e)); say(traceback.format_exc())
finally:
    finish()
    shutil.rmtree(tmp, ignore_errors=True)
os._exit(0)
