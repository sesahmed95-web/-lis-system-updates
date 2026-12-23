# -*- coding: utf-8 -*-
"""
تحويل صفحات التقارير (نفس القوالب المستخدمة بزر "طباعة") إلى PDF حقيقي على جهاز المختبر.
v107 — إصلاحات:
  1) make_temp_pdf_path كان يفشل (FileNotFoundError) إذا مجلد static/whatsapp_pdfs غير موجود عند العميل،
     فيسقط البرنامج صامتاً إلى صفحة HTML بدل PDF. الآن ينشئ المجلد، وإن لم يقدر يستعمل مجلد temp.
  2) إذا Playwright غير منصّب أو فشل تشغيله: بديل مباشر عبر Edge/Chrome (--headless --print-to-pdf) بدون أي تنصيب.
تثبيت Playwright (اختياري الآن):  pip install playwright   (ولا يحتاج playwright install إن كان Edge موجوداً)
"""
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

_playwright_lock = threading.Lock()

# v316: صفحات التقارير تفرّغ document.title عند beforeprint (لإخفاء العنوان بالطباعة العادية) — Playwright يطلق الحدث فيصير عنوان الـPDF «about:blank».
# نمنع تفريغ العنوان أثناء توليد الـPDF حتى يظهر اسم المريض ببرنامج الـPDF.
_KEEP_TITLE_JS = """(() => { try { const d = Object.getOwnPropertyDescriptor(Document.prototype, 'title');
  Object.defineProperty(document, 'title', { configurable: true, get() { return d.get.call(document); },
    set(v) { if (v !== '' && v != null) d.set.call(document, v); } }); } catch (e) {} })()"""


def _keep_title(page):
    try:
        page.evaluate(_KEEP_TITLE_JS)
    except Exception:
        pass


def _inject_base(html_content: str, base_url: str) -> str:
    if "<head>" in html_content and "<base " not in html_content:
        html_content = html_content.replace("<head>", f'<head><base href="{base_url}">', 1)
    return html_content


def _find_browser():
    cands = []
    for env in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        b = os.environ.get(env)
        if b:
            cands.append(os.path.join(b, "Microsoft", "Edge", "Application", "msedge.exe"))
            cands.append(os.path.join(b, "Google", "Chrome", "Application", "chrome.exe"))
    for n in ("msedge", "chrome", "google-chrome", "chromium", "chromium-browser"):
        w = shutil.which(n)
        if w:
            cands.append(w)
    for c in cands:
        if c and os.path.exists(c):
            return c
    return None


def _cli_pdf(html_content: str, base_url: str, output_path: str) -> None:
    """بديل بدون Playwright: متصفح Edge/Chrome بوضع headless يطبع الصفحة PDF."""
    exe = _find_browser()
    if not exe:
        raise RuntimeError("No Edge/Chrome/Chromium browser found for PDF export")
    html_content = _inject_base(html_content, base_url)
    tmp = tempfile.mkdtemp(prefix="lis_pdf_")
    try:
        src = os.path.join(tmp, "in.html")
        with open(src, "w", encoding="utf-8") as f:
            f.write(html_content)
        cmd = [exe, "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions",
               "--user-data-dir=" + os.path.join(tmp, "profile"),
               "--no-pdf-header-footer", "--print-to-pdf-no-header",
               "--virtual-time-budget=8000",
               "--print-to-pdf=" + os.path.abspath(output_path), Path(src).as_uri()]
        if os.name != "nt":
            cmd.insert(1, "--no-sandbox")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        subprocess.run(cmd, timeout=90, capture_output=True, creationflags=flags)
        if not os.path.exists(output_path) or os.path.getsize(output_path) < 500:
            raise RuntimeError("browser CLI did not produce a PDF")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---- v248: متصفح PDF دائم (خيط واحد يملك Playwright) بدل تشغيل متصفح جديد لكل ملف.
# تشغيل Chrome/Edge لكل PDF كان يستهلك 2-5 ثوانٍ ومعالجاً كاملاً، ومع توليد PDF الأرشيف/واتساب/السجل بالخلفية
# يتزاحم مع نافذة الطباعة فيحصل «صفنة». الآن المتصفح يبقى مفتوحاً 3 دقائق بعد آخر استعمال ثم يُغلق تلقائياً.
# أي فشل ← يرجع تلقائياً للطريقة القديمة (متصفح لكل ملف) ثم لطريقة CLI، فلا تتعطل أي وظيفة.
import queue
import time

_IDLE_SEC = 180
_jobs = queue.Queue()
_worker = {"t": None}
_worker_lock = threading.Lock()
_persist_disabled = {"v": False}


def _launch(p):
    for _ch in ("msedge", "chrome", None):
        try:
            return p.chromium.launch(channel=_ch) if _ch else p.chromium.launch()
        except Exception:
            continue
    return None


def _pdf_kw(html):
    """حجم الورق: A4 دائماً إلا إذا الصفحة تحمل علامة <!--lis-paper:A5--> (الفاتورة) فيُستعمل حجمها."""
    try:
        import re as _re
        m = _re.search(r"<!--lis-paper:(A4L|A4|A5|A6)-->", html[:4000] if isinstance(html, str) else "")
        if m and m.group(1) == "A4L":
            return {"format": "A4", "landscape": True, "margin": {"top": "8mm", "bottom": "8mm", "left": "7mm", "right": "7mm"}}
        if m and m.group(1) != "A4":
            return {"format": m.group(1), "margin": {"top": "6mm", "bottom": "6mm", "left": "6mm", "right": "6mm"}}
    except Exception:
        pass
    return {"format": "A4", "margin": {"top": "10mm", "bottom": "10mm", "left": "8mm", "right": "8mm"}}


def _render(browser, html2, output_path):
    ctx = browser.new_context()
    try:
        page = ctx.new_page()
        page.set_content(html2, wait_until="load")
        _keep_title(page)
        page.emulate_media(media="print")
        page.pdf(path=output_path, print_background=True, **_pdf_kw(html2))
    finally:
        try:
            ctx.close()
        except Exception:
            pass


def _worker_main():
    from playwright.sync_api import sync_playwright
    pw = None
    browser = None
    try:
        while True:
            try:
                job = _jobs.get(timeout=_IDLE_SEC if browser else 3600)
            except queue.Empty:
                if browser is not None:                       # خمول: أغلق المتصفح لتحرير الذاكرة
                    try:
                        browser.close()
                    except Exception:
                        pass
                    browser = None
                    try:
                        pw.stop()
                    except Exception:
                        pass
                    pw = None
                continue
            html2, out, ev, res = job
            try:
                if pw is None:
                    pw = sync_playwright().start()
                if browser is None or not browser.is_connected():
                    browser = _launch(pw)
                    if browser is None:
                        raise RuntimeError("No Edge/Chrome/Chromium browser found for PDF export")
                _render(browser, html2, out)
                res["ok"] = os.path.exists(out) and os.path.getsize(out) > 500
            except Exception as e:  # noqa: BLE001
                res["ok"] = False
                res["err"] = e
                try:
                    if browser is not None:
                        browser.close()
                except Exception:
                    pass
                browser = None
            finally:
                ev.set()
    except Exception:
        _persist_disabled["v"] = True


def _persistent_pdf(html2, output_path, timeout=120):
    if _persist_disabled["v"]:
        return False
    with _worker_lock:
        if _worker["t"] is None or not _worker["t"].is_alive():
            t = threading.Thread(target=_worker_main, name="pdf-browser", daemon=True)
            t.start()
            _worker["t"] = t
    ev, res = threading.Event(), {}
    _jobs.put((html2, output_path, ev, res))
    if not ev.wait(timeout):
        return False
    return bool(res.get("ok"))


def html_to_pdf(html_content: str, base_url: str, output_path: str) -> None:
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return _cli_pdf(html_content, base_url, output_path)

    html2 = _inject_base(html_content, base_url)
    try:
        if _persistent_pdf(html2, output_path):
            return
    except Exception:
        pass
    try:
        with _playwright_lock:
            with sync_playwright() as p:
                browser = _launch(p)
                if browser is None:
                    raise RuntimeError("No Edge/Chrome/Chromium browser found for PDF export")
                try:
                    page = browser.new_page()
                    page.set_content(html2, wait_until="load")
                    _keep_title(page)
                    page.emulate_media(media="print")
                    page.pdf(path=output_path, print_background=True, **_pdf_kw(html2))
                finally:
                    browser.close()
        if os.path.exists(output_path) and os.path.getsize(output_path) > 500:
            return
    except Exception:
        pass
    _cli_pdf(html_content, base_url, output_path)      # بديل أخير


def merge_pdfs(pdf_paths, output_path: str) -> None:
    from pypdf import PdfWriter
    writer = PdfWriter()
    for path in pdf_paths:
        writer.append(path)
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    with open(output_path, "wb") as f:
        writer.write(f)


def make_temp_pdf_path(prefix: str) -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    base = os.path.join(here, "static", "whatsapp_pdfs")
    try:
        os.makedirs(base, exist_ok=True)
        probe = os.path.join(base, ".w")
        with open(probe, "w") as f:
            f.write("1")
        os.remove(probe)
    except Exception:
        base = os.path.join(tempfile.gettempdir(), "lis_pdfs")
        os.makedirs(base, exist_ok=True)
    safe = (prefix or "report")[:60]
    fd, path = tempfile.mkstemp(prefix=f"{safe}_", suffix=".pdf", dir=base)
    os.close(fd)
    return path
