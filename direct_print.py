# -*- coding: utf-8 -*-
"""v418: طباعة مباشرة على ويندوز بقياس ورقة يحدده البرنامج (ما يعتمد على إعداد الطابعة أو نافذة المتصفح)."""
import os, subprocess, tempfile
from pathlib import Path
import accounts_daily

W, H, SCALE = 559, 794, 3   # A5 = 148×210مم بوحدة بكسل CSS

PS1 = r'''param([string]$Png, [string]$Paper)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Drawing
$img = [System.Drawing.Image]::FromFile($Png)
try {
  $pd = New-Object System.Drawing.Printing.PrintDocument
  if (-not $pd.PrinterSettings.IsValid) { throw 'No default printer' }
  # v424: نستعمل ورقة الطابعة الافتراضية نفسها ونوسّط عليها (فرض A5 وبالطابعة A4 كان يزيح الطباعة للجانب)
  # v435: زر A5 أو A4 يحدد ورقة هذه الطبعة؛ وإذا الطابعة ما بيها القياس نرجع لورقتها الافتراضية
  $ps = $pd.PrinterSettings.PaperSizes | Where-Object { [string]$_.Kind -eq $Paper } | Select-Object -First 1
  if ($ps) { $pd.DefaultPageSettings.PaperSize = $ps } else { $ps = $pd.DefaultPageSettings.PaperSize }
  $pd.DefaultPageSettings.Landscape = $false
  $pd.PrintController = New-Object System.Drawing.Printing.StandardPrintController
  $pd.add_PrintPage({
    param($s, $e)
    $k = [Math]::Min(1.0, [Math]::Min($e.PageBounds.Width / 583.0, $e.PageBounds.Height / 827.0))
    $x = ($e.PageBounds.Width - 583 * $k) / 2 - $e.PageSettings.HardMarginX
    $y = 0 - $e.PageSettings.HardMarginY
    $dst = New-Object System.Drawing.RectangleF($x, $y, (583 * $k), (827 * $k))
    $src = New-Object System.Drawing.RectangleF(0, 0, SRCW, SRCH)
    $e.Graphics.DrawImage($img, $dst, $src, [System.Drawing.GraphicsUnit]::Pixel)
    $e.HasMorePages = $false
  })
  $pd.Print()
  Write-Output ($pd.PrinterSettings.PrinterName + ' | ' + $ps.PaperName)
} finally { $img.Dispose() }
'''.replace("SRCW", str(W * SCALE)).replace("SRCH", str(H * SCALE))


def render(html, base_url, folder):
    """يحوّل صفحة الوصل/الفاتورة إلى صورة بقياس A5."""
    css = ("<style>html,body{width:148mm!important;margin:0!important;background:#fff!important;overflow:hidden}"
           ".bar,.topbar,.panel,#invToast{display:none!important}#sheet{margin:0!important;box-shadow:none!important}</style>")
    # v422: إذا الفاتورة أطول من A5 تتصغّر حتى تطلع كلها بورقة وحدة (قبل كان المجموع ينقص من الأسفل)
    css += ("<script>addEventListener('load',function(){var b=document.body,h=b.scrollHeight;"
            "if(h>%d){b.style.transformOrigin='top center';b.style.transform='scale('+(%d/h)+')'}})</script>") % (H + 2, H - 4)
    html = html.replace("<head>", '<head><base href="%s">' % base_url, 1).replace("</body>", css + "</body>", 1)
    src, png = Path(folder, "a.html"), Path(folder, "a.png")
    src.write_text(html, "utf-8")
    subprocess.run([accounts_daily.browser(), "--headless", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
                    "--force-device-scale-factor=%d" % SCALE, "--window-size=%d,%d" % (W, H + 200),
                    "--virtual-time-budget=4000", "--user-data-dir=%s" % Path(folder, "u"),
                    "--screenshot=%s" % png, src.as_uri()], check=True, timeout=90, capture_output=True)
    return png


def print_html(html, base_url, paper):
    if os.name != "nt":
        raise RuntimeError("الطباعة المباشرة تشتغل على ويندوز فقط")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        png = render(html, base_url, tmp)
        script = Path(tmp, "p.ps1")
        script.write_text(PS1, "utf-8-sig")
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                            "-Png", str(png), "-Paper", paper], capture_output=True, timeout=90,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode:
            raise RuntimeError(r.stderr.decode("utf-8", "replace").strip()[:300])
        return r.stdout.decode("utf-8", "replace").strip()
