# -*- coding: utf-8 -*-
"""مؤقت للتشخيص: يكتب بـ slow_pages.txt وقت فتح صفحة النتائج وشنو كان يشتغل وياها. أوقات وأسماء دوال فقط."""
import os, sys, threading, time, collections

_active = {}          # thread id -> (path, start)
_lock = threading.Lock()

def _busy(me):
    """أسماء الدوال الي تشتغل هسه بباقي الخيوط (المهام الخلفية)."""
    names = {t.ident: t.name for t in threading.enumerate()}
    out = []
    for tid, f in list(sys._current_frames().items()):
        if tid == me:
            continue
        chain = []
        while f is not None and len(chain) < 4:
            chain.append("%s:%s" % (os.path.basename(f.f_code.co_filename), f.f_code.co_name))
            f = f.f_back
        name = names.get(tid, "?")
        if name != "lis-slowlog":
            out.append("%s[%s]" % (name, " < ".join(chain)))
    return out

def register(app):
    folder = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
    log = os.path.join(folder, "slow_pages.txt")
    inner = app.wsgi_app

    def middleware(environ, start_response):
        path = environ.get("PATH_INFO", "")
        watch = path.endswith("/results") and "/visits/" in path
        me = threading.get_ident()
        now = time.perf_counter()
        with _lock:
            others = ["%s (%.1fs)" % (p, now - s) for p, s in _active.values()]
            _active[me] = (path, now)
        done = threading.Event()
        samples = collections.Counter()
        if watch:
            def sample():
                while not done.wait(0.1):
                    for line in _busy(me):
                        samples[line] += 1
            threading.Thread(target=sample, daemon=True, name="lis-slowlog").start()
        cpu = time.thread_time()
        try:
            return inner(environ, start_response)
        finally:
            done.set()
            wall = time.perf_counter() - now
            cpu = time.thread_time() - cpu
            with _lock:
                _active.pop(me, None)
            if watch or wall > 1.0:
                try:
                    if os.path.exists(log) and os.path.getsize(log) > 300000:
                        os.remove(log)
                    with open(log, "a", encoding="utf-8") as fh:
                        fh.write("%s %s total=%.2fs cpu=%.2fs others=%s\n"
                                 % (time.strftime("%m-%d %H:%M:%S"), path, wall, cpu, others or "-"))
                        for line, n in samples.most_common(8):
                            fh.write("      x%d %s\n" % (n, line))
                except OSError:
                    pass

    app.wsgi_app = middleware
