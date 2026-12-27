"""v376: تحويل تقرير الـPDF (HTML) إلى صفحة بوابة مستقلة بنفس الترويسة والشعار والترتيب.
البوابة (Cloudflare) تمنع السكربتات والملفات الخارجية، فنضمّن الصور/الخطوط/الـCSS من مجلد static داخل الصفحة نفسها."""
import os, re, base64, mimetypes
from urllib.parse import urlsplit, unquote

MARK = "<!--LISDOC-->"
MAX_TOTAL = 1300000          # البوابة ترفض أكثر من 1.5 مليون حرف
_FONT = {".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf"}


def _file_for(url, root, prefix):
    u = (url or "").strip().replace("&amp;", "&")
    if not u or u.startswith(("data:", "#")):
        return None
    sp = urlsplit(u)
    if sp.scheme in ("http", "https"):
        if (sp.hostname or "") not in ("127.0.0.1", "localhost"):
            return None
    elif sp.scheme:
        return None
    path = unquote(sp.path)
    if not path.startswith(prefix.rstrip("/") + "/"):
        return None
    fp = os.path.normpath(os.path.join(root, path[len(prefix.rstrip("/")) + 1:]))
    if not fp.startswith(root + os.sep) or not os.path.isfile(fp):
        return None
    return fp


def _data_uri(url, root, prefix, budget):
    fp = _file_for(url, root, prefix)
    if not fp:
        return None
    size = os.path.getsize(fp)
    if size > 400000 or size * 4 // 3 + 64 > budget[0]:
        return None
    ext = os.path.splitext(fp)[1].lower()
    ct = _FONT.get(ext) or mimetypes.guess_type(fp)[0] or ""
    if not (ct.startswith("image/") or ct.startswith("font/")):
        return None
    with open(fp, "rb") as fh:
        raw = fh.read()
    budget[0] -= len(raw) * 4 // 3 + 64
    return "data:%s;base64,%s" % (ct, base64.b64encode(raw).decode("ascii"))


def pack(html, static_folder, static_url="/static"):
    """يرجع نصًا يبدأ بـ MARK (أنماط + محتوى التقرير) أو None إذا تعذّر/كبر الحجم."""
    if not isinstance(html, str) or len(html) < 200 or not static_folder:
        return None
    root = os.path.abspath(static_folder)
    budget = [800000]
    h = re.sub(r"<script\b.*?</script\s*>", "", html, flags=re.I | re.S)
    h = re.sub(r"<(iframe|object|embed)\b.*?</\1\s*>|<base\b[^>]*>", "", h, flags=re.I | re.S)
    h = re.sub(r"""\son[a-z]+\s*=\s*("[^"]*"|'[^']*')""", "", h, flags=re.I)

    def link(m):                                       # <link rel=stylesheet> ← <style> بمحتواه
        tag = m.group(0)
        if not re.search(r"rel\s*=\s*[\"']?stylesheet", tag, re.I):
            return ""
        hm = re.search(r"""href\s*=\s*["']([^"']+)["']""", tag, re.I)
        fp = _file_for(hm.group(1), root, static_url) if hm else None
        if not fp or os.path.getsize(fp) > 300000:
            return ""
        with open(fp, "rb") as fh:
            css = fh.read().decode("utf-8", "replace")
        return "<style>" + css + "</style>"
    h = re.sub(r"<link\b[^>]*>", link, h, flags=re.I)

    def img(m):
        d = _data_uri(m.group(2), root, static_url, budget)
        return m.group(1) + d + m.group(3) if d else m.group(0)
    h = re.sub(r"""(<img\b[^>]*?\bsrc\s*=\s*["'])([^"']+)(["'])""", img, h, flags=re.I)

    def cssurl(m):
        d = _data_uri(m.group(2), root, static_url, budget)
        return m.group(1) + d + m.group(3) if d else m.group(0)
    h = re.sub(r"""(url\(\s*["']?)([^)"']+)(["']?\s*\))""", cssurl, h, flags=re.I)

    bm = re.search(r"<body\b([^>]*)>(.*)</body\s*>", h, flags=re.I | re.S)
    if bm:
        head = h[:bm.start()]
        attrs, inner = bm.group(1), bm.group(2)
    else:
        head, attrs, inner = "", "", re.sub(r"<head\b.*?</head\s*>|</?(html|body)\b[^>]*>|<!doctype[^>]*>", "", h, flags=re.I | re.S)
    styles = "".join(re.findall(r"<style\b[^>]*>.*?</style\s*>", head, flags=re.I | re.S))
    # v428: التقرير بعرض A4 ثابت واتجاه يسار-يمين مثل الـPDF، ويتصغّر على قدّ شاشة الموبايل (البوابة كانت توسّط النص وتقص الجانب)
    fit = ".lisfit{direction:ltr;text-align:left;width:850px;margin:0 auto;overflow:hidden}.lisfit .sheet{width:794px!important;margin:0 auto!important;box-shadow:none!important}.lisfit .preview-bar,.lisfit .no-print,.lisfit button,.lisfit select{display:none!important}" + "".join(
        "@media screen and (max-width:%dpx){.lisfit{zoom:%.3f}}" % (w + 19, (w - 36) / 850) for w in range(880, 299, -20))
    out = MARK + styles + "<style>%s</style><div class='lisfit'><div%s>%s</div></div>" % (fit, attrs, inner)
    return out if len(out) <= MAX_TOTAL else None
