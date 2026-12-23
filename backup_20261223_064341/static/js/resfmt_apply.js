/* v308: يطبّق تنسيق الحقول المحفوظ لهذي الزيارة على التقرير (شاشة/طباعة). يعدّل style مباشرة، فيطلع بالطباعة وPDF. */
(function () {
  var F0 = window.__RESFMT || {}; if (!Object.keys(F0).length) return;
  var F = {};                                    // نسخ الاسم: كامل / بدون الأقواس / الاختصار الذي بين القوسين (WBC) — ربط اسم لوحة الإدخال باسم التقرير
  Object.keys(F0).forEach(function (k) {
    F[k] = F0[k]; var m = k.match(/^(.*?)\s*\(([^)]{1,20})\)\s*$/);
    if (m) { if (!F[m[1]]) F[m[1]] = F0[k]; if (!F[m[2]]) F[m[2]] = F0[k]; }
  });
  function clean(t) { return String(t || '').replace(/\s+/g, ' ').replace(/[✎✏️💬]/g, '').replace(/[:：]\s*$/, '').replace(/[^\w .,'()\/+\-%\u0600-\u06FF]/g, '').trim().slice(0, 60).toLowerCase(); }
  function norm(t) { return String(t || '').toLowerCase().replace(/[^a-z0-9\u0600-\u06FF]/g, ''); }   // v309: P.T = PT = p t
  var FN = {}; Object.keys(F).forEach(function (k) { var n = norm(k); if (n && !FN[n]) FN[n] = F[k]; });
  function lookup(c) {                            // اسم كامل / بدون أقواس / الاختصار داخل الأقواس / مطابقة بلا نقاط وفواصل
    if (!c) return null; var e = F[c] || FN[norm(c)]; if (e) return e;
    var m = c.match(/^(.*?)\s*\(([^)]{1,20})\)\s*$/);
    if (m) { e = F[m[1]] || FN[norm(m[1])] || F[m[2]] || FN[norm(m[2])]; if (e) return e; }
    return null;
  }
  var FAM = {Arial: 'Arial,sans-serif', 'Times New Roman': "'Times New Roman',serif", Tahoma: 'Tahoma,sans-serif', 'Segoe UI': "'Segoe UI',Tahoma,sans-serif", Calibri: 'Calibri,Arial,sans-serif', Verdana: 'Verdana,sans-serif', Georgia: 'Georgia,serif', 'Courier New': "'Courier New',monospace"};
  function paint(el, e, key) {
    if (!el || el.getAttribute('data-rfk')) return false; el.setAttribute('data-rfk', key);
    var s = el.style;
    if (e.bold) s.setProperty('font-weight', '700', 'important');
    if (e.under) s.setProperty('text-decoration', 'underline', 'important');
    if (e.align) { s.setProperty('text-align', e.align, 'important'); if (getComputedStyle(el).display === 'inline') s.setProperty('display', 'inline-block', 'important'); }
    if (e.size) s.setProperty('font-size', e.size + 'px', 'important');
    if (e.color) s.setProperty('color', e.color, 'important');
    if (e.narrow) { s.setProperty('font-family', "'Arial Narrow',Arial,sans-serif", 'important'); s.setProperty('font-stretch', 'condensed', 'important'); s.setProperty('letter-spacing', '-.3px', 'important'); }
    else if (e.family) s.setProperty('font-family', FAM[e.family] || e.family, 'important');
    el.querySelectorAll('b,i,u,span,div,p').forEach(function (c) {
      if (c.classList.contains('rf-mark')) return;
      if (e.bold) c.style.setProperty('font-weight', '700', 'important'); if (e.size) c.style.setProperty('font-size', e.size + 'px', 'important');
      if (e.color) c.style.setProperty('color', e.color, 'important'); if (e.under) c.style.setProperty('text-decoration', 'underline', 'important');
      if (e.narrow) { c.style.setProperty('font-family', "'Arial Narrow',Arial,sans-serif", 'important'); c.style.setProperty('font-stretch', 'condensed', 'important'); }
    });
    if (e.mark) { var m = document.createElement('span'); m.className = 'rf-mark'; m.textContent = ' ' + e.mark; m.style.cssText = 'font-weight:700;color:#b91c1c'; el.appendChild(m); }
    return true;
  }
  function valueOf(lab) {                       // خلية/عنصر النتيجة المرتبط بعنوان الحقل
    if (lab.matches('td,th')) { var n = lab.nextElementSibling; return n; }
    var p = lab.parentElement, n2 = lab.nextElementSibling;
    if (n2) return n2;
    return p && p !== document.body ? (p.querySelector('.rich-note,[data-rich],.val,.rs-v') || null) : null;
  }
  function run() {
    var root = document.querySelectorAll('#rptResults'); if (!root.length) return;
    root.forEach(function (r) {
      r.querySelectorAll('.result-row[data-param-name]').forEach(function (row) {      // بول/براز/منوي/سوائل: صف div
        var k = clean(row.getAttribute('data-param-name')), e = F[k], v = row.querySelector('.rval'); if (e && v) paint(v, e, k);
      });
      r.querySelectorAll('[data-original-key]').forEach(function (sp) {                  // فلم الدم/ريتك: العنوان داخل <b> والقيمة نص بنفس الخلية
        var k = clean(sp.getAttribute('data-original-key')), e = F[k], c = sp.closest('td'); if (e && c) paint(c, e, k);
      });
      r.querySelectorAll('.lis-esr').forEach(function (b) {                              // ESR بتقرير CBC
        var k = clean((b.querySelector('span') || {}).textContent), e = F[k] || F.esr, v = b.querySelector('b'); if (e && v) paint(v, e, k);
      });
      r.querySelectorAll('.rich-note[data-rich^="lbl-"]').forEach(function (l) {        // نخاع/خزعة: عنوان ثم حقل بنفس الاسم
        var k = clean(l.getAttribute('data-rich').slice(4)), e = F[k];
        var want = clean(l.getAttribute('data-rich').slice(4).replace(/_/g, ' ')), v = null;
        if (e) r.querySelectorAll('.rich-note[data-ot="' + l.getAttribute('data-ot') + '"]').forEach(function (x) { var d = x.getAttribute('data-rich') || ''; if (!v && d.indexOf('lbl-') !== 0 && clean(d.replace(/_/g, ' ')) === want) v = x; });
        if (v) paint(v, e, k);
      });
      r.querySelectorAll('.rich-note[data-rich]').forEach(function (rn) {               // v309: حقول rich (Clinical notes بالنخاع/الخزعة، وصف الفلم...) — المفتاح = اسم الحقل
        var d = rn.getAttribute('data-rich') || ''; if (d.indexOf('lbl-') === 0) return;
        var e = F[clean(d)] || lookup(clean(d.replace(/_/g, ' '))); if (e) paint(rn, e, clean(d));
      });
      r.querySelectorAll('.it > .l').forEach(function (l) {                              // v309: ريتك (Reticulocyte count: 7 %)
        var k = clean(l.textContent), e = lookup(k), v = l.parentElement.querySelector('.v'); if (e && v) paint(v, e, k);
      });
      r.querySelectorAll('[data-pn],td[data-nm],b[data-v242k="name"],.box-field > b,td,th,label').forEach(function (lab) {
        var nm = lab.getAttribute && (lab.getAttribute('data-pn') || lab.getAttribute('data-nm')); var key = clean(nm || (lab.children.length > 2 ? '' : lab.textContent));
        var e = lookup(key); if (!e) return;
        var v = valueOf(lab); if (!v || v.closest('table') !== lab.closest('table') && lab.closest('table')) return;
        paint(v, e, key);
      });
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run); else run();
  window.addEventListener('load', function () { setTimeout(run, 400); });
})();
