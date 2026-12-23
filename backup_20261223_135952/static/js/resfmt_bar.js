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
    inp.style.lineHeight = e.lh ? String(e.lh) : '';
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
  /* v316: تغيير حالة الأحرف مثل الوورد — AA = كل المحدد كابيتال ⇄ سمول ، Aa = أول حرف فقط كابيتال ⇄ سمول (رموز الأسهم ⟦ARW…⟧ ما تنلمس) */
  function caseApply(mode) {
    var t = cur; if (!t || t.readOnly || typeof t.selectionStart !== 'number') return;
    var v = t.value, s = t.selectionStart, e = t.selectionEnd, TK = /⟦[^⟧]*⟧/g;
    if (s === e) { var a = s, b = s, W = /[\p{L}\p{N}'’\-]/u; while (a > 0 && W.test(v[a - 1])) a--; while (b < v.length && W.test(v[b])) b++; if (a === b) return; s = a; e = b; }
    var seg = v.slice(s, e), parts = [], pos = 0, m; TK.lastIndex = 0;
    while ((m = TK.exec(seg))) { parts.push([seg.slice(pos, m.index), 1]); parts.push([m[0], 0]); pos = m.index + m[0].length; }
    parts.push([seg.slice(pos), 1]);
    var txt = parts.filter(function (p) { return p[1]; }).map(function (p) { return p[0]; }).join('');
    var out;
    if (mode === 'all') {
      var up = /\p{Ll}/u.test(txt);                       // فيه حروف صغيرة → كلها كابيتال ، وإلا → كلها سمول
      out = parts.map(function (p) { return p[1] ? (up ? p[0].toUpperCase() : p[0].toLowerCase()) : p[0]; }).join('');
    } else {
      var done = false;
      out = parts.map(function (p) {
        if (!p[1] || done) return p[0];
        var i = p[0].search(/\p{L}/u); while (i > -1 && p[0][i].toUpperCase() === p[0][i].toLowerCase()) { var j = p[0].slice(i + 1).search(/\p{L}/u); i = j < 0 ? -1 : i + 1 + j; }
        if (i < 0) return p[0]; done = true;
        var c = p[0][i], n = c === c.toUpperCase() ? c.toLowerCase() : c.toUpperCase();
        return p[0].slice(0, i) + n + p[0].slice(i + 1);
      }).join('');
    }
    if (out === seg) return;
    t.focus(); t.setSelectionRange(s, e);
    var ok = false; try { ok = document.execCommand('insertText', false, out); } catch (x) {}
    if (!ok) { t.value = v.slice(0, s) + out + v.slice(e); t.dispatchEvent(new Event('input', {bubbles: true})); }
    t.setSelectionRange(s, s + out.length);
  }
  /* v322: أس / سفلي (x² / x₂) بحروف يونيكود — حدّد النص (أو بدون تحديد = الحرف قبل المؤشر). نفس الزر ثاني مرة يرجّعه عادي. رموز الأسهم ⟦…⟧ ما تنلمس */
  var SUPM = {}, SUBM = {};
  (function () {
    var a = '0123456789+-=()abcdefghijklmnoprstuvwxyz', sp = '⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖʳˢᵗᵘᵛʷˣʸᶻ', sb = ['₀','₁','₂','₃','₄','₅','₆','₇','₈','₉','₊','₋','₌','₍','₎'];
    var i, spa = Array.from(sp); for (i = 0; i < a.length; i++) { SUPM[a[i]] = spa[i]; }
    for (i = 0; i < sb.length; i++) SUBM[a[i]] = sb[i];
    var sbl = {a:'ₐ',e:'ₑ',h:'ₕ',i:'ᵢ',j:'ⱼ',k:'ₖ',l:'ₗ',m:'ₘ',n:'ₙ',o:'ₒ',p:'ₚ',r:'ᵣ',s:'ₛ',t:'ₜ',u:'ᵤ',v:'ᵥ',x:'ₓ'}; Object.keys(sbl).forEach(function (k) { SUBM[k] = sbl[k]; });
  })();
  function scriptApply(M) {
    var t = cur; if (!t || t.readOnly || typeof t.selectionStart !== 'number') return;
    var v = t.value, s = t.selectionStart, e = t.selectionEnd;
    if (s === e) { if (s === 0) return; s = s - 1; }
    var seg = v.slice(s, e), rev = {}; Object.keys(M).forEach(function (k) { rev[M[k]] = k; });
    var has = Array.from(seg.replace(/⟦[^⟧]*⟧/g, '')).some(function (c) { return rev[c]; });
    var out = seg.replace(/⟦[^⟧]*⟧|[\s\S]/gu, function (m) { if (m.length > 1 && m[0] === '⟦') return m; return has ? (rev[m] || m) : (M[m.toLowerCase()] || m); });
    if (out === seg) return;
    t.focus(); t.setSelectionRange(s, e);
    var ok = false; try { ok = document.execCommand('insertText', false, out); } catch (x) {}
    if (!ok) { t.value = v.slice(0, s) + out + v.slice(e); t.dispatchEvent(new Event('input', {bubbles: true})); }
    t.setSelectionRange(s + out.length, s + out.length);
  }
  function build() {
    bar = document.createElement('div'); bar.className = 'rs-np';
    bar.style.cssText = 'position:absolute;z-index:99998;background:#0f172a;color:#fff;border-radius:8px;padding:3px 5px;display:none;align-items:center;gap:2px;white-space:nowrap;direction:ltr;box-shadow:0 2px 8px rgba(0,0,0,.35)';
    var B = el('button', 'B', 'غامق', toggle('bold')); B.style.fontWeight = '700';
    var N = el('button', 'N', 'ناعم (Narrow)', toggle('narrow')); N.style.fontStretch = 'condensed';
    var U = el('button', 'U', 'خط تحت النتيجة', toggle('under')); U.style.textDecoration = 'underline';
    var CA = el('button', 'AA', 'حدّد كلمة أو جملة: كل الأحرف كابيتال ⇄ سمول (مثل الوورد). بدون تحديد = الكلمة تحت المؤشر', function () { caseApply('all'); });
    var CF = el('button', 'Aa', 'حدّد كلمة أو جملة: أول حرف فقط كابيتال ⇄ سمول. بدون تحديد = الكلمة تحت المؤشر', function () { caseApply('first'); });
    CA.style.fontWeight = '700'; CF.style.fontWeight = '700';
    bar.append(B, N, U, CA, CF, el('button', '⇤', 'يسار', function () { setv('align', 'left'); }), el('button', '≡', 'وسط', function () { setv('align', 'center'); }), el('button', '⇥', 'يمين', function () { setv('align', 'right'); }),
      el('button', '؟', 'علامة استفهام', function () { var e = entry(); if (e.mark === '?') delete e.mark; else e.mark = '?'; save(e); }),
      el('button', '!', 'علامة تعجب', function () { var e = entry(); if (e.mark === '!') delete e.mark; else e.mark = '!'; save(e); }));
    var sz = document.createElement('input'); sz.type = 'number'; sz.min = 8; sz.max = 40; sz.title = 'حجم الخط'; sz.style.cssText = 'margin:0 2px;box-sizing:border-box'; [['width','64px'],['min-width','64px'],['max-width','64px'],['height','26px'],['min-height','26px'],['padding','0 4px']].forEach(function (q) { sz.style.setProperty(q[0], q[1], 'important'); }); sz.onchange = function () { setv('size', sz.value ? +sz.value : ''); }; sz.id = 'rfSize';
    var ff = document.createElement('select'); ff.title = 'نوع الخط'; ff.id = 'rfFam'; [['width','150px'],['min-width','150px'],['max-width','150px'],['height','26px'],['min-height','26px'],['padding','0 6px'],['font-size','13px']].forEach(function (q) { ff.style.setProperty(q[0], q[1], 'important'); }); FONTS.forEach(function (f) { ff.add(new Option(f || 'الخط', f)); }); ff.onchange = function () { setv('family', ff.value); };
    var co = document.createElement('input'); co.type = 'color'; co.title = 'لون الخط'; co.id = 'rfCol'; co.style.cssText = 'padding:0;vertical-align:middle'; [['width','28px'],['min-width','28px'],['max-width','28px'],['height','22px'],['min-height','22px']].forEach(function (q) { co.style.setProperty(q[0], q[1], 'important'); }); co.onchange = function () { setv('color', co.value); };
    var SUPB = el('button', 'x²', 'أس (فوق السطر): حدّد النص أو بدون تحديد = الحرف قبل المؤشر. اضغط ثاني مرة يرجّعه عادي', function () { scriptApply(SUPM); });
    var SUBB = el('button', 'x₂', 'سفلي (تحت السطر): حدّد النص أو بدون تحديد = الحرف قبل المؤشر. اضغط ثاني مرة يرجّعه عادي', function () { scriptApply(SUBM); });
    SUPB.style.fontWeight = '700'; SUBB.style.fontWeight = '700';
    var lh = document.createElement('select'); lh.id = 'rfLh'; lh.title = 'تباعد الأسطر (مثل الوورد) لهذا الحقل';
    [['', '↕ تباعد'], ['1', '1.0'], ['1.15', '1.15'], ['1.5', '1.5'], ['2', '2.0'], ['2.5', '2.5'], ['3', '3.0']].forEach(function (o) { var op = document.createElement('option'); op.value = o[0]; op.textContent = o[1]; lh.appendChild(op); });
    lh.style.cssText = 'height:26px;min-height:26px;padding:0 4px;font-size:13px;margin:0 2px;width:86px;min-width:86px;max-width:86px;box-sizing:border-box';
    lh.onchange = function () { setv('lh', lh.value === '' ? '' : parseFloat(lh.value)); };
    bar.append(SUPB, SUBB, lh, sz, ff, co, el('button', '✖', 'إلغاء تنسيق هذا الحقل (لهذا المريض)', function () { save({}); preview(cur, {}); }));
    bar.append(el('button', '⭐', 'احفظ هذا التنسيق افتراضيًا لكل المرضى لهذا الحقل في هذا التقرير فقط (حتى تغيّره)', function () { var e = entry(); delete e._none; setDef(e); }),
      el('button', '☆', 'ألغِ التنسيق الافتراضي لهذا الحقل في هذا التقرير', function () { setDef({}); }));
    ['mousedown', 'focusin'].forEach(function (t) { bar.addEventListener(t, function (ev) { if (ev.target.tagName === 'INPUT' || ev.target.tagName === 'SELECT') return; ev.preventDefault(); }); });
    document.body.append(bar);
  }
  function show(inp) {
    var e = entry(); bar.querySelector('#rfSize').value = e.size || ''; bar.querySelector('#rfFam').value = e.family || ''; bar.querySelector('#rfLh').value = e.lh ? String(e.lh) : ''; if (e.color) bar.querySelector('#rfCol').value = e.color;
    preview(inp, e);
    /* v317: لو فوق الحقل أزرار رموز/أسهم (Conclusion وأمثاله) نضع الشريط داخل الخلية مباشرة فوق مربع الكتابة (بالتدفق الطبيعي)
       حتى ما يغطي الأزرار. الحقول الباقية يبقى الشريط عائماً فوقها مثل قبل. */
    var td = inp.closest('td'), tools = td && td.querySelector('.math-toolbar, .conclusion-toolbar');
    if (tools || inp.tagName === 'TEXTAREA') {
      bar.style.position = 'static'; bar.style.display = 'flex'; bar.style.margin = '0 0 4px'; bar.style.width = 'fit-content'; bar.style.maxWidth = '100%';
      bar.style.whiteSpace = 'normal'; bar.style.flexWrap = 'wrap'; bar.style.zIndex = '1';
      if (bar.nextSibling !== inp || bar.parentNode !== inp.parentNode) inp.parentNode.insertBefore(bar, inp);
      return;
    }
    /* v317b: الشريط العائم يلتصق بالحقل نفسه (داخل أقرب عنصر موضوع) — حتى لو الصفحة تنزل بمنطقة تمرير داخلية يتحرك وياه ولا يبقى واقف بمكانه */
    var host = inp.offsetParent;
    if (host && host !== document.body && host !== document.documentElement) {
      if (bar.parentNode !== host) host.appendChild(bar);
      bar.style.position = 'absolute'; bar.style.margin = '0'; bar.style.width = ''; bar.style.maxWidth = ''; bar.style.whiteSpace = 'nowrap'; bar.style.flexWrap = 'nowrap'; bar.style.zIndex = '99998'; bar.style.display = 'flex';
      bar.style.left = inp.offsetLeft + 'px'; bar.style.top = (inp.offsetTop - bar.offsetHeight - 3) + 'px';
      return;
    }
    if (bar.parentNode !== document.body) document.body.append(bar);
    bar.style.position = 'absolute'; bar.style.margin = '0'; bar.style.width = ''; bar.style.maxWidth = ''; bar.style.whiteSpace = 'nowrap'; bar.style.flexWrap = 'nowrap'; bar.style.zIndex = '99998';
    var r = inp.getBoundingClientRect(); bar.style.display = 'flex';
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
