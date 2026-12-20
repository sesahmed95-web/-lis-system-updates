/* v308: شريط تنسيق فوق حقل النتيجة — يُحفظ لهذي الزيارة فقط (result_fmt). */
(function () {
  var inputs = 'input[name*="_param_"], textarea[name*="_param_"]';
  var FONTS = ['', 'Arial', 'Times New Roman', 'Tahoma', 'Segoe UI', 'Calibri', 'Verdana', 'Georgia', 'Courier New'];
  var bar, cur, fmt = null, busy = false, VID = (location.pathname.match(/visits\/(\d+)\//) || [])[1];
  function clean(t) { return String(t || '').replace(/\s+/g, ' ').replace(/[✎✏️]/g, '').replace(/[:：]\s*$/, '').replace(/[^\w .,'()\/+\-%\u0600-\u06FF]/g, '').trim().slice(0, 60); }
  function keyOf(inp) { var tr = inp.closest('tr'), c = tr && tr.cells[0]; return c ? clean(c.textContent).toLowerCase() : ''; }
  function load() { return fmt ? Promise.resolve() : fetch('/api/result-fmt/' + VID).then(function (r) { return r.json(); }).then(function (j) { fmt = j.fmt || {}; }); }
  function el(tag, txt, title, fn) { var e = document.createElement(tag); if (txt) e.textContent = txt; if (title) e.title = title; if (fn) { e.type = 'button'; e.onmousedown = function (ev) { ev.preventDefault(); }; e.onclick = fn; } e.style.cssText = 'margin:0 1px;padding:1px 6px;font:13px Tahoma;cursor:pointer'; return e; }
  function entry() { return Object.assign({}, fmt[keyOf(cur)] || {}); }
  function preview(inp, e) {
    inp.style.fontWeight = e.bold ? '700' : ''; inp.style.textDecoration = e.under ? 'underline' : '';
    inp.style.textAlign = e.align || ''; inp.style.fontSize = e.size ? e.size + 'px' : ''; inp.style.color = e.color || '';
    inp.style.fontFamily = e.narrow ? "'Arial Narrow',Arial" : (e.family || '');
  }
  function save(e) {
    if (busy) return; busy = true; var k = keyOf(cur);
    fetch('/api/result-fmt/' + VID, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({key: k, fmt: e})})
      .then(function (r) { return r.json(); }).then(function (j) {
        busy = false; if (!j.ok) { alert(j.error || 'ما انحفظ التنسيق'); return; }
        fmt = j.fmt || {}; show(cur);
      }).catch(function () { busy = false; alert('تعذّر الحفظ'); });
  }
  function toggle(k) { return function () { var e = entry(); if (e[k]) delete e[k]; else e[k] = 1; preview(cur, e); save(e); }; }
  function setv(k, v) { var e = entry(); if (v === '' || v == null) delete e[k]; else e[k] = v; preview(cur, e); save(e); }
  function setDef(e) {
    var bx = cur.closest('.rb-box'), tc = bx && bx.querySelector('.lis-tc'), code = tc ? (tc.dataset.code || '') : '';
    if (!code) { alert('تعذّر معرفة التقرير لهذا الحقل'); return; }
    if (busy) return; busy = true; var k = code.toLowerCase() + '/' + keyOf(cur);   /* الافتراضي لكل (تقرير + اسم حقل) */
    fetch('/api/result-fmt/0', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({key: k, fmt: e})})
      .then(function (r) { return r.json(); }).then(function (j) {
        busy = false; if (!j.ok) { alert(j.error || 'ما انحفظ'); return; }
        fmt = null; return load().then(function () { show(cur); });
      }).catch(function () { busy = false; alert('تعذّر الحفظ'); });
  }
  function build() {
    bar = document.createElement('div'); bar.className = 'rs-np';
    bar.style.cssText = 'position:absolute;z-index:99998;background:#0f172a;color:#fff;border-radius:8px;padding:3px 5px;display:none;white-space:nowrap;direction:ltr;box-shadow:0 2px 8px rgba(0,0,0,.35)';
    var B = el('button', 'B', 'غامق', toggle('bold')); B.style.fontWeight = '700';
    var N = el('button', 'N', 'ناعم (Narrow)', toggle('narrow')); N.style.fontStretch = 'condensed';
    var U = el('button', 'U', 'خط تحت النتيجة', toggle('under')); U.style.textDecoration = 'underline';
    bar.append(B, N, U, el('button', '⇤', 'يسار', function () { setv('align', 'left'); }), el('button', '≡', 'وسط', function () { setv('align', 'center'); }), el('button', '⇥', 'يمين', function () { setv('align', 'right'); }),
      el('button', '؟', 'علامة استفهام', function () { var e = entry(); if (e.mark === '?') delete e.mark; else e.mark = '?'; save(e); }),
      el('button', '!', 'علامة تعجب', function () { var e = entry(); if (e.mark === '!') delete e.mark; else e.mark = '!'; save(e); }));
    var sz = document.createElement('input'); sz.type = 'number'; sz.min = 8; sz.max = 40; sz.title = 'حجم الخط'; sz.style.cssText = 'width:64px;margin:0 2px'; sz.onchange = function () { setv('size', sz.value ? +sz.value : ''); }; sz.id = 'rfSize';
    var ff = document.createElement('select'); ff.title = 'نوع الخط'; ff.id = 'rfFam'; FONTS.forEach(function (f) { ff.add(new Option(f || 'الخط', f)); }); ff.onchange = function () { setv('family', ff.value); };
    var co = document.createElement('input'); co.type = 'color'; co.title = 'لون الخط'; co.id = 'rfCol'; co.style.cssText = 'width:28px;height:22px;padding:0;vertical-align:middle'; co.onchange = function () { setv('color', co.value); };
    bar.append(sz, ff, co, el('button', '✖', 'إلغاء تنسيق هذا الحقل (لهذا المريض)', function () { save({}); preview(cur, {}); }));
    bar.append(el('button', '⭐', 'احفظ هذا التنسيق افتراضيًا لكل المرضى لهذا الحقل في هذا التقرير فقط (حتى تغيّره)', function () { var e = entry(); delete e._none; setDef(e); }),
      el('button', '☆', 'ألغِ التنسيق الافتراضي لهذا الحقل في هذا التقرير', function () { setDef({}); }));
    ['mousedown', 'focusin'].forEach(function (t) { bar.addEventListener(t, function (ev) { if (ev.target.tagName === 'INPUT' || ev.target.tagName === 'SELECT') return; ev.preventDefault(); }); });
    document.body.append(bar);
  }
  function show(inp) {
    var e = entry(); bar.querySelector('#rfSize').value = e.size || ''; bar.querySelector('#rfFam').value = e.family || ''; if (e.color) bar.querySelector('#rfCol').value = e.color;
    preview(inp, e);
    var r = inp.getBoundingClientRect(); bar.style.display = 'block';
    bar.style.top = (window.scrollY + r.top - bar.offsetHeight - 3) + 'px'; bar.style.left = (window.scrollX + r.left) + 'px';
  }
  document.addEventListener('DOMContentLoaded', function () {
    if (!VID || !document.querySelector(inputs)) return; build();
    document.addEventListener('focusin', function (ev) {
      var t = ev.target; if (!t.matches || !t.matches(inputs)) return;
      cur = t; load().then(function () { if (cur === t && keyOf(t)) show(t); });
    });
    document.addEventListener('mousedown', function (ev) { if (!ev.target.closest('.rs-np') && !(ev.target.matches && ev.target.matches(inputs))) bar.style.display = 'none'; });
    load().then(function () { document.querySelectorAll(inputs).forEach(function (i) { var e = fmt[keyOf(i)]; if (e) preview(i, e); }); });
  });
})();
