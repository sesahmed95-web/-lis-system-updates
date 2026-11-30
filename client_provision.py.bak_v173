# -*- coding: utf-8 -*-
"""client_provision.py (v166) — تجهيز عميل جديد بضغطة: Worker + D1 مستقلان + مفاتيح خاصة + ملف ربط.
يعمل على جهاز المصمم فقط (يحتاج Node + wrangler مسجّل دخول). كل عميل = Worker وقاعدة بيانات ومفاتيح خاصة به، فلا تداخل ببياناتهم."""
import json, os, re, secrets, shutil, subprocess, tempfile, time, urllib.request, urllib.error, base64

UA = {"User-Agent": "Mozilla/5.0 lab-provision", "Content-Type": "application/json"}


def slugify(name, hw):
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:24]
    tail = re.sub(r"[^a-z0-9]", "", hw.lower())[:6]
    return ("lab-%s-%s" % (s, tail) if s else "lab-%s" % tail).strip("-")


def _run(args, log, cwd, inp=None, timeout=300):
    cmd = ["npx", "--yes", "wrangler"] + args
    log("› wrangler " + " ".join(a for a in args if not a.startswith("--secret")))
    r = subprocess.run(subprocess.list2cmdline(cmd) if os.name == "nt" else cmd, cwd=cwd, input=inp, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=timeout, shell=(os.name == "nt"))
    out = (r.stdout or "") + "\n" + (r.stderr or "")
    if r.returncode != 0:
        raise RuntimeError("wrangler فشل (%s): %s" % (" ".join(args[:2]), out.strip()[-600:]))
    return out


def _http(method, url, body=None, headers=None, timeout=30):
    req = urllib.request.Request(url, data=(json.dumps(body).encode() if body is not None else None), method=method,
                                 headers=dict(headers or UA))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def provision(name, hw, template_dir, log, ai_key=""):
    """يرجّع dict: url, ledger_key, portal_key, admin_user, admin_pass, reset_code, worker, db."""
    if not os.path.isfile(os.path.join(template_dir, "wrangler.toml")) or not os.path.isfile(os.path.join(template_dir, "src", "worker.js")):
        raise RuntimeError("مجلد القالب لازم فيه wrangler.toml و src\\worker.js (هو مجلد lab-ledger-cloud)")
    worker = slugify(name, hw)
    dbname = worker + "-db"
    work = os.path.join(tempfile.gettempdir(), "lab_provision", worker)
    shutil.rmtree(work, ignore_errors=True)
    shutil.copytree(template_dir, work, ignore=shutil.ignore_patterns("node_modules", ".wrangler", ".git", "_backups*"))
    log("1/7 نسخت قالب السجل السحابي → %s" % worker)
    out = _run(["d1", "create", dbname], log, work)
    m = re.search(r"database_id\"?\s*[:=]\s*\"?([0-9a-fA-F-]{36})", out)
    if not m:
        out2 = _run(["d1", "list", "--json"], log, work)
        for d in json.loads(out2[out2.index("["):]):
            if d.get("name") == dbname:
                m = re.search(r"([0-9a-fA-F-]{36})", d.get("uuid", ""))
    if not m:
        raise RuntimeError("ما قدرت أقرأ database_id من ناتج wrangler: " + out[-300:])
    dbid = m.group(1)
    log("2/7 أنشأت قاعدة بيانات مستقلة %s" % dbname)
    tp = os.path.join(work, "wrangler.toml")
    t = open(tp, encoding="utf-8").read()
    for key, val in (("name", worker), ("database_name", dbname), ("database_id", dbid)):
        t, n = re.subn(r'(?m)^(\s*%s\s*=\s*)"[^"]*"' % key, lambda mm: mm.group(1) + '"%s"' % val, t, count=1)
        if n != 1:
            raise RuntimeError("wrangler.toml ينقصه السطر: " + key)
    open(tp, "w", encoding="utf-8").write(t)
    log("3/7 ضبطت wrangler.toml")
    out = _run(["deploy"], log, work, timeout=600)
    m = re.search(r"https://[A-Za-z0-9.-]+\.workers\.dev", out)
    if not m:
        raise RuntimeError("تم النشر لكن ما لقيت الرابط: " + out[-300:])
    url = m.group(0)
    log("4/7 نُشر الـWorker: " + url)
    sec = dict(AUTH_SECRET=secrets.token_hex(32), LIS_KEY="lis-" + secrets.token_urlsafe(30),
               PORTAL_KEY="portal-" + secrets.token_urlsafe(30), RESET_CODE="".join(secrets.choice("0123456789") for _ in range(8)))
    if ai_key:
        sec["GEMINI_KEY"] = ai_key   # يُرفع كسرّ بنفس الـWorker لقراءة النتائج من الصور (v168)
    for k, v in sec.items():
        _run(["secret", "put", k], log, work, inp=v + "\n", timeout=120)
    log("5/7 رفعت المفاتيح الخاصة بهذا العميل (AUTH/LIS/PORTAL/RESET)")
    user, pw = "admin", secrets.token_urlsafe(9)
    ok = False
    for i in range(24):
        st, body = _http("POST", url + "/api/auth/setup", {"username": user, "password": pw})
        if st == 200:
            ok = True
            break
        if st == 403 and "already_setup" in body:
            user = pw = ""
            ok = True
            break
        time.sleep(5)
    if not ok:
        raise RuntimeError("الـWorker منشور لكن ما استجاب لإنشاء الحساب (آخر رد %s). جرّب فتح %s بعد دقيقة." % (st, url))
    log("6/7 أنشأت حساب مدير السجل")
    st, body = _http("GET", url + "/api/lis/ping", headers=dict(UA, **{"x-lis-key": sec["LIS_KEY"]}))
    log("   فحص مفتاح الربط: HTTP %s" % st)
    if st not in (200, 204):
        raise RuntimeError("فحص LIS_KEY فشل (HTTP %s): %s" % (st, body[:150]))
    return dict(url=url, ledger_key=sec["LIS_KEY"], portal_key=sec["PORTAL_KEY"], admin_user=user, admin_pass=pw,
                reset_code=sec["RESET_CODE"], worker=worker, db=dbname)


def github_put(token, update_base, filename, content_bytes, log):
    """يرفع الملف بجانب update.json بمستودع GitHub (من رابط raw.githubusercontent.com). يرجّع True/False."""
    m = re.match(r"https://raw\.githubusercontent\.com/([^/]+)/([^/]+)/([^/]+)/?(.*)$", (update_base or "").rstrip("/"))
    if not (m and token):
        return False
    owner, repo, branch, folder = m.groups()
    path = (folder + "/" if folder else "") + filename
    api = "https://api.github.com/repos/%s/%s/contents/%s" % (owner, repo, path)
    h = {"Authorization": "token " + token, "User-Agent": "lab-provision", "Accept": "application/vnd.github+json"}
    st, body = _http("GET", api + "?ref=" + branch, headers=h)
    sha = json.loads(body).get("sha") if st == 200 else None
    d = {"message": "client link " + filename, "content": base64.b64encode(content_bytes).decode(), "branch": branch}
    if sha:
        d["sha"] = sha
    st, body = _http("PUT", api, d, headers=dict(h, **{"Content-Type": "application/json"}))
    log("   GitHub: HTTP %s" % st)
    return st in (200, 201)


def redeploy(worker, dbname, template_dir, log):
    """يعيد نشر كود الـWorker فقط لعميل مجهَّز سابقاً. لا يمس البيانات (D1) ولا الأسرار؛ فشل النشر يُبقي النسخة القديمة شغّالة."""
    if not os.path.isfile(os.path.join(template_dir, "wrangler.toml")):
        raise RuntimeError("مجلد القالب غير صالح")
    work = os.path.join(tempfile.gettempdir(), "lab_redeploy", worker)
    shutil.rmtree(work, ignore_errors=True)
    shutil.copytree(template_dir, work, ignore=shutil.ignore_patterns("node_modules", ".wrangler", ".git", "_backups*"))
    out = _run(["d1", "list", "--json"], log, work)
    dbid = ""
    for d in json.loads(out[out.index("["):]):
        if d.get("name") == dbname:
            dbid = d.get("uuid", "")
    if not dbid:
        raise RuntimeError("ما لقيت قاعدة البيانات %s بحسابك" % dbname)
    tp = os.path.join(work, "wrangler.toml")
    t = open(tp, encoding="utf-8").read()
    for key, val in (("name", worker), ("database_name", dbname), ("database_id", dbid)):
        t, n = re.subn(r'(?m)^(\s*%s\s*=\s*)"[^"]*"' % key, lambda mm: mm.group(1) + '"%s"' % val, t, count=1)
        if n != 1:
            raise RuntimeError("wrangler.toml ينقصه السطر: " + key)
    open(tp, "w", encoding="utf-8").write(t)
    out = _run(["deploy"], log, work, timeout=600)
    m = re.search(r"https://[A-Za-z0-9.-]+\.workers\.dev", out)
    return m.group(0) if m else ""
