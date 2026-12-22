/* v303 (مسح جماعي + استرجاع المحذوف + أزرار مرتبة) / v302 (مسح بثلاث خيارات + Blood Bank ينضم للقائمة) / v300: قوائم التحاليل تظهر داخل القسم التابعة له، والشوامل/العامة بقسم «التحاليل الشاملة».
   - أزرار ظاهرة: ＋ إضافة تحليل (نافذة اختيار بالأسعار + إنشاء تحليل جديد بسعره)، ✖ مسح تحليل من القائمة،
     ✏️ اسم القائمة، 🗑 مسح القائمة. كل تغيير يسأل: لهذا المريض فقط أم لكل المرضى (القائمة الأساسية ما تتغير إلا بموافقتك).
   - سعر التحليل المضاف يُضاف لسعر القائمة (إذا للقائمة سعر ثابت)، ومسحه يُنقص منه.
   - 🗑 مسح تحليل نهائيًا (من الطلبات) متاح من وضع تعديل القائمة ومن القائمة العادية. */
document.addEventListener('DOMContentLoaded', function () {
  const search = document.getElementById('testFilterInput');
  const grid = document.querySelector('.nv-checkbox-grid');
  if (!search || !grid) return;
  const COMP = 'التحاليل الشاملة';
  let G = [], open = new Set(), editing = new Set();
  const manage = new Set(), msel = {};   // وضع المسح الجماعي لكل قائمة
  const L = {};    // قوائم تحاليل «لهذا المريض فقط» (بذاكرة الصفحة، ما تنحفظ)
  const LP = {};   // أسعار قوائم «لهذا المريض فقط»
  const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);
  const T = g => L[g.name] || g.tests;
  const GP = g => has(LP, g.name) ? LP[g.name] : g.price;
  const fmt = n => Math.round(n).toLocaleString('en-US');

  const st = document.createElement('style');
  st.textContent = `
  .nv-grp-wrap{grid-column:1/-1;padding:2px 12px 4px}
  .nv-grp{border:1px solid rgba(56,189,248,.55);border-radius:8px;margin:3px 0;background:rgba(56,189,248,.08)}
  .nv-grp>summary{cursor:pointer;display:flex;gap:6px;align-items:center;padding:4px 8px;font-weight:600;font-size:13px;list-style:none}
  .nv-grp>summary::-webkit-details-marker{display:none}
  .nv-grp>summary::before{content:'\\25C2';color:#64748B;transition:transform .15s}
  .nv-grp[open]>summary::before{transform:rotate(-90deg)}
  .nv-grp-price{font-weight:600;color:#15803d;font-size:12px}
  .nv-grp-act{margin-inline-start:auto;display:inline-flex;gap:3px}
  .nv-grp-act button,.nv-grp-add{border:none;background:transparent;cursor:pointer;font-size:12px;padding:0 3px;opacity:.8}
  .nv-grp-act button:hover,.nv-grp-add:hover{opacity:1}
  .nv-grp-body{padding:2px 10px 8px}
  .nv-grp-bar{display:flex;flex-wrap:wrap;gap:4px;border-top:1px dashed rgba(100,116,139,.45);margin-top:6px;padding-top:6px}
  .nv-grp-edit{border-top:1px dashed rgba(100,116,139,.5);margin-top:6px;padding-top:6px;display:flex;flex-wrap:wrap;gap:4px;align-items:center}
  .nv-grp-edit .btn,.nv-grp-edit select,.nv-grp-edit input{margin:2px}
  .nv-grp-row{display:flex;align-items:center;gap:3px;flex-wrap:nowrap}
  .nv-grp-row label{flex:1;min-width:0}
  .nv-grp-row button,.nv-grp-act button{background:transparent!important;border:none!important;box-shadow:none!important;padding:0 4px!important;min-width:0!important;width:auto!important;height:auto!important;line-height:1.3;font-size:13px;color:inherit;opacity:.9;cursor:pointer}
  .nv-grp-row button:hover,.nv-grp-act button:hover{opacity:1;transform:none}
  .nv-grp-row button.nv-grp-x{color:#b91c1c!important}
  .nv-grp-mbar{display:flex;flex-wrap:wrap;gap:4px;background:rgba(251,191,36,.18);border-radius:8px;padding:6px;margin-top:6px}
  .nv-grp-px{font-size:12px;min-width:44px;text-align:end}
  .nv-grp-x{color:#b91c1c}
  .nv-grp-comp>summary{color:#0369a1}
  .nv-pk-sec{font-weight:700;font-size:12px;color:#0369a1;margin:8px 0 2px}
  .nv-pk-row{display:flex;align-items:center;gap:6px;padding:2px 4px;border-radius:6px;cursor:pointer}
  .nv-pk-row:hover{background:rgba(56,189,248,.15)}
  .nv-pk-row .nv-pk-n{flex:1}
  `;
  document.head.appendChild(st);

  const $ = id => document.getElementById('test_' + id);
  const label = id => { const l = document.getElementById('test_label_' + id); return l ? (l.dataset.short || l.dataset.full || l.textContent) : '#' + id; };   // المختصر أولاً
  const norm = s => (s || '').toLowerCase().replace(/[^a-z0-9\u0600-\u06ff]/g, '');
  function check(id, on) { const c = $(id); if (c && c.checked !== on) { c.checked = on; c.dispatchEvent(new Event('change', {bubbles: true})); } }
  function save() { return fetch('/api/test-groups', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({groups: G})}).then(r => { if (!r.ok) alert('تعذّر الحفظ'); render(); }); }
  function el(tag, text, fn) { const e = document.createElement(tag); if (text) e.textContent = text; if (tag === 'button') { e.type = 'button'; e.className = 'btn small'; } if (fn) e.onclick = fn; return e; }
  function num(ph, val) { const i = el('input'); i.type = 'number'; i.min = 0; i.placeholder = ph; i.value = val ?? ''; i.style.cssText = 'width:100px;margin:0 6px'; i.addEventListener('keydown', e => { if (e.key === 'Enter') e.preventDefault(); }); return i; }

  // سعر التحليل الافتراضي (بدون تعديلات هذه الزيارة)
  function basePrice(id) {
    const had = has(NV_OVERRIDE, id), v = NV_OVERRIDE[id];
    if (had) delete NV_OVERRIDE[id];
    const p = priceFor(id, currentDoctorId());
    if (had) NV_OVERRIDE[id] = v;
    return p == null ? 0 : p;
  }

  // قسم «التحاليل الشاملة» (أول القائمة)
  const comp = document.createElement('details');
  comp.className = 'nv-sec nv-comp';
  comp.innerHTML = '<summary><span class="nv-sec-name"></span><span class="muted nv-sec-count"></span><span class="nv-sec-sel"></span><span class="nv-sec-actions"></span></summary><div class="nv-grp-wrap"></div>';
  comp.querySelector('.nv-sec-name').textContent = '⭐ ' + COMP;
  grid.prepend(comp);

  const secList = () => Array.from(grid.querySelectorAll('.nv-sec[data-sec]')).filter(d => d !== comp);
  const secName = d => { const n = d.querySelector(':scope > summary .nv-sec-name'); return n ? n.textContent.trim() : ''; };
  function findSec(g) {
    if (!g.section && !g.section_id) return comp;
    const all = secList();
    let d = g.section_id ? all.find(x => String(x.dataset.sec) === String(g.section_id)) : null;
    if (!d && g.section) d = all.find(x => norm(secName(x)) === norm(g.section));
    if (d && secName(d) && g.section !== secName(d)) g.section = secName(d);
    return d || comp;
  }

  function overlay() {
    const ov = document.createElement('div');
    ov.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:99999;display:flex;align-items:center;justify-content:center';
    const bx = document.createElement('div');
    bx.style.cssText = 'background:#fff;color:#0f172a;border-radius:12px;padding:18px 20px;width:min(560px,94vw);max-height:88vh;overflow:auto;text-align:center;box-shadow:0 10px 40px rgba(0,0,0,.35)';
    ov.append(bx); document.body.append(ov);
    return {ov, bx};
  }

  // سؤال: التعديل لكل المرضى (دائم) أم لهذا المريض فقط
  function askScope(msg) {
    return new Promise(res => {
      const {ov, bx} = overlay(); bx.style.width = 'min(430px,94vw)';
      const h = document.createElement('div'); h.style.cssText = 'font-weight:700;margin-bottom:12px'; h.textContent = msg + ' — تريده لكل المرضى أم لهذا المريض فقط؟';
      const done = v => { ov.remove(); res(v); };
      const mk = (t, v, bg) => { const b = el('button', t, () => done(v)); b.style.cssText = 'margin:4px;padding:8px 14px;border-radius:8px;border:0;cursor:pointer;color:#fff;background:' + bg; return b; };
      bx.append(h, mk('✔ لكل المرضى (دائم)', 'all', '#0369a1'), mk('👤 لهذا المريض فقط', 'visit', '#15803d'), mk('إلغاء', null, '#64748b'));
    });
  }

  // ترتيب التحاليل (↑↓) — نفس منطق السؤال
  function mutate(g, what, fn) {
    askScope(what).then(sc => {
      if (!sc) return;
      if (sc === 'all') { delete L[g.name]; delete LP[g.name]; fn(g.tests); save(); }
      else { L[g.name] = L[g.name] || g.tests.slice(); fn(L[g.name]); render(); }
    });
  }

  // إضافة/مسح تحاليل من قائمة + تعديل سعرها تلقائيًا (إذا للقائمة سعر ثابت)
  function change(g, scope, add, rem) {
    const oldT = T(g).slice();
    const present = oldT.filter($);
    const wasAll = present.length > 0 && present.every(i => $(i).checked);
    if (g.applied) { present.forEach(i => nvSetOverride(i, '')); g.applied = false; }   // نشيل توزيع السعر القديم
    let price = GP(g);
    if (price != null) price = Math.max(0, price + add.filter(i => !oldT.includes(i)).reduce((s, i) => s + basePrice(i), 0) - rem.filter(i => oldT.includes(i)).reduce((s, i) => s + basePrice(i), 0));
    const list = oldT.filter(i => !rem.includes(i)).concat(add.filter(i => !oldT.includes(i)));
    if (scope === 'all') { delete L[g.name]; delete LP[g.name]; g.tests = list; if (price != null) g.price = price; }
    else { L[g.name] = list; if (price != null) LP[g.name] = price; }
    rem.forEach(i => check(i, false));
    if (wasAll) add.forEach(i => check(i, true));      // القائمة كانت كاملة التحديد: التحاليل الجديدة تنحدد وياها
    applyGroupPrice(g);
    open.add(g.name);
    if (scope === 'all') return save();
    render(); return Promise.resolve();
  }

  // سعر القائمة كلها: يوضع على أول تحليل والباقي صفر (لهذه الزيارة)
  function applyGroupPrice(g) {
    const gp = GP(g);
    if (gp == null) return;
    const ids = T(g).filter($), all = ids.length && ids.every(i => $(i).checked);
    if (all) { const share = Math.floor(gp / ids.length); ids.forEach((id, k) => nvSetOverride(id, k ? share : gp - share * (ids.length - 1))); g.applied = true; }
    else if (!ids.some(i => $(i).checked)) g.applied = false;
  }

  // ---------- إنشاء تحليل جديد (بسعره) وإدخاله للصفحة ----------
  function injectTest(data, secNm) {
    const idStr = String(data.id);
    DEFAULT_PRICES[idStr] = data.price;
    if (!TEST_META[idStr]) TEST_META[idStr] = {code: data.code || '', name: data.name, name_ar: '', section: secNm || '', aliases: [], requires: []};
    if (!document.getElementById('test_' + idStr)) {
      const sg = data.section_id ? document.querySelector('details.nv-sec[data-sec="' + data.section_id + '"] .nv-sec-grid') : null;
      const wrap = document.createElement('span');
      wrap.className = 'checkbox-item-wrap'; wrap.id = 'test_item_' + idStr;
      wrap.innerHTML = '<label class="checkbox-item"><input type="checkbox" class="test-check" id="test_' + idStr + '" name="tests" value="' + idStr + '" data-exam="0"><span id="test_label_' + idStr + '"></span> <span class="muted" id="pricewrap_' + idStr + '" style="display:none;">(<span id="price_' + idStr + '">0</span>)</span></label><input type="hidden" id="selected_params_' + idStr + '" name="selected_params_' + idStr + '" value="">';
      wrap.querySelector('#test_label_' + idStr).textContent = data.name;
      (sg || grid).appendChild(wrap);
      if (typeof nvMainCheckboxChanged === 'function') wrap.querySelector('.test-check').addEventListener('change', nvMainCheckboxChanged);
    }
    if (typeof refreshPrices === 'function') refreshPrices();
    return +data.id;
  }

  // ---------- نافذة إضافة تحاليل للقائمة ----------
  function openPicker(g) {
    const sel = new Set();
    const {ov, bx} = overlay();
    const h = el('div', '＋ إضافة تحليل إلى «' + g.name + '»'); h.style.cssText = 'font-weight:700;margin-bottom:8px';
    const q = el('input'); q.type = 'search'; q.placeholder = '🔎 ابحث عن تحليل...'; q.style.cssText = 'width:100%;padding:6px 8px;box-sizing:border-box';
    const box = el('div'); box.style.cssText = 'max-height:38vh;overflow:auto;border:1px solid #cbd5e1;border-radius:8px;padding:6px;margin:8px 0;text-align:start';
    const go = el('button', '', () => {
      if (!sel.size) return;
      const ids = Array.from(sel); ov.remove();
      askScope('إضافة ' + ids.length + ' تحليل إلى ' + g.name).then(sc => { if (sc) change(g, sc, ids, []); });
    });
    go.style.cssText = 'margin:4px;padding:8px 14px;border-radius:8px;border:0;cursor:pointer;color:#fff;background:#0369a1';
    const cancel = el('button', 'إلغاء', () => ov.remove()); cancel.style.cssText = 'margin:4px;padding:8px 14px;border-radius:8px;border:0;cursor:pointer;color:#fff;background:#64748b';
    const upd = () => { go.textContent = 'إضافة المحدد (' + sel.size + ')'; go.disabled = !sel.size; go.style.opacity = sel.size ? 1 : .5; };

    function draw() {
      const taken = new Set(T(g)), f = norm(q.value);
      box.innerHTML = '';
      const bySec = {};
      Object.keys(TEST_META).map(Number).filter(i => $(i) && !taken.has(i)).forEach(i => {
        const hay = norm(label(i) + ' ' + (TEST_META[i].name || '') + ' ' + (TEST_META[i].code || ''));
        if (f && !hay.includes(f)) return;
        const s = TEST_META[i].section || 'بدون قسم'; (bySec[s] = bySec[s] || []).push(i);
      });
      const keys = Object.keys(bySec).sort((a, b) => (norm(a) === norm(g.section) ? -1 : norm(b) === norm(g.section) ? 1 : a.localeCompare(b)));
      if (!keys.length) box.append(el('div', 'لا توجد تحاليل مطابقة'));
      keys.forEach(s => {
        const hd = el('div', s); hd.className = 'nv-pk-sec'; box.append(hd);
        bySec[s].sort((a, b) => label(a).localeCompare(label(b))).forEach(i => {
          const r = el('label'); r.className = 'nv-pk-row';
          const c = el('input'); c.type = 'checkbox'; c.checked = sel.has(i); c.onchange = () => { c.checked ? sel.add(i) : sel.delete(i); upd(); };
          const n = el('span', label(i)); n.className = 'nv-pk-n'; n.title = TEST_META[i].name || '';
          const p = el('span', fmt(basePrice(i))); p.className = 'muted';
          r.append(c, n, p); box.append(r);
        });
      });
    }
    q.oninput = draw;

    // تحليل جديد غير موجود: اسم + سعر + قسم → يُنشأ ويُضاف مباشرة
    const nw = el('details'); nw.style.cssText = 'text-align:start;margin-top:4px';
    nw.append(el('summary', '➕ تحليل غير موجود؟ أنشئه بسعره'));
    const nn = el('input'); nn.placeholder = 'اسم التحليل'; nn.style.cssText = 'margin:4px;padding:5px 8px';
    const np = num('السعر', ''); np.style.width = '90px';
    const ns = el('select'); ns.style.margin = '4px';
    secList().forEach(s => ns.append(new Option(secName(s), s.dataset.sec)));
    const cur = findSec(g); if (cur !== comp) ns.value = cur.dataset.sec;
    const nb = el('button', 'إنشاء وتحديده', () => {
      const name = nn.value.trim(), price = parseFloat(np.value || '0');
      if (!name) { alert('اكتب اسم التحليل'); return; }
      if (isNaN(price) || price < 0) { alert('اكتب سعرًا صحيحًا'); return; }
      if (!ns.value) { alert('اختر القسم'); return; }
      nb.disabled = true;
      fetch('/api/tests/quick-add-with-price', {method: 'POST', body: new URLSearchParams({name: name, price: String(price), section_id: ns.value})})
        .then(r => r.json()).then(d => {
          nb.disabled = false;
          if (d.error) { alert(d.error); return; }
          const sn = secName(secList().find(x => String(x.dataset.sec) === String(ns.value)) || document.body);
          sel.add(injectTest(d, sn)); nn.value = ''; np.value = ''; draw(); upd();
        }).catch(() => { nb.disabled = false; alert('تعذّر الاتصال بالخادم'); });
    });
    nw.append(nn, np, ns, nb);

    bx.append(h, q, box, nw, go, cancel);
    draw(); upd(); q.focus();
  }

  // ---------- مسح جماعي + استرجاع ----------
  const codeOf = id => ((TEST_META[id] || {}).code || '');
  function bulkHide(ids) {
    let p = Promise.resolve(), done = [];
    ids.forEach(id => { p = p.then(() => nvHideTest(String(id)).then(ok => { if (ok) done.push(+id); })); });
    return p.then(() => { if (typeof refreshPrices === 'function') refreshPrices(); if (done.length) window.nvGroupsForget(done); else render(); return done.length; });
  }
  function setVisAll(g, v) { g.vis = g.vis || {}; g.tests.forEach(i => { g.vis[i] = v; }); save(); }
  function openRestore() {
    const {ov, bx} = overlay();
    const h = el('div', '♻️ التحاليل المحذوفة / المخفية — استرجاع'); h.style.cssText = 'font-weight:700;margin-bottom:8px';
    const box = el('div', 'جاري التحميل...'); box.style.cssText = 'max-height:50vh;overflow:auto;border:1px solid #cbd5e1;border-radius:8px;padding:6px;text-align:start';
    const close = el('button', 'إغلاق', () => ov.remove()); close.style.cssText = 'margin-top:8px;padding:8px 14px;border-radius:8px;border:0;cursor:pointer;color:#fff;background:#64748b';
    bx.append(h, box, close);
    fetch('/api/tests/removed').then(r => r.json()).then(j => {
      box.innerHTML = '';
      if (!j.tests || !j.tests.length) { box.textContent = 'ما كو تحاليل محذوفة.'; return; }
      j.tests.forEach(t => {
        const r = el('div'); r.className = 'nv-pk-row';
        const n = el('span', (t.short || t.name) + (t.dept ? '  ·  ' + t.dept : '')); n.className = 'nv-pk-n'; n.title = t.name || '';
        const b = el('button', '♻️ استرجاع', () => fetch('/api/tests/' + t.id + '/restore', {method: 'POST'}).then(x => x.json()).then(d => { if (d.ok) { r.remove(); box.dataset.changed = '1'; } }));
        r.append(n, b); box.append(r);
      });
    }).catch(() => { box.textContent = 'تعذّر التحميل'; });
    const old = close.onclick; close.onclick = () => { ov.remove(); if (box.dataset.changed) location.reload(); };
  }

  function newGroup(sec) {
    const n = (prompt(sec ? 'اسم القائمة الجديدة داخل قسم ' + sec.name + ' (بالإنكليزي)' : 'اسم التحليل الشامل / القائمة العامة') || '').trim();
    if (!n) return;
    if (G.some(x => norm(x.name) === norm(n))) { alert('توجد قائمة بنفس الاسم'); return; }
    const g = {name: n, tests: [], aliases: [], price: null, section: sec ? sec.name : '', section_id: sec ? sec.id : null, hide: true};
    G.push(g); open.add(n); save().then(() => openPicker(g));     // بعد إنشائها تفتح نافذة اختيار تحاليلها
  }

  function renameGroup(g) {
    const n = (prompt('اسم القائمة', g.name) || '').trim();
    if (!n || n === g.name) return;
    if (G.some(x => x !== g && norm(x.name) === norm(n))) { alert('توجد قائمة بنفس الاسم'); return; }
    [L, LP].forEach(o => { if (has(o, g.name)) { o[n] = o[g.name]; delete o[g.name]; } });
    [open, editing].forEach(s => { if (s.has(g.name)) { s.delete(g.name); s.add(n); } });
    g.name = n; save();
  }

  function deleteGroup(g) {
    if (!confirm('مسح القائمة «' + g.name + '» لكل المرضى؟ (التحاليل نفسها ما تنمسح، ترجع تظهر بقسمها)')) return;
    if (g.applied) T(g).forEach(i => nvSetOverride(i, ''));
    G.splice(G.indexOf(g), 1); delete L[g.name]; delete LP[g.name]; editing.delete(g.name); open.delete(g.name); save();
  }

  function renderGroup(g, host) {
    const d = el('details'); d.className = 'nv-grp' + (host.dataset.comp ? ' nv-grp-comp' : '');
    d.dataset.gname = g.name; d.open = open.has(g.name);
    d.ontoggle = () => d.open ? open.add(g.name) : open.delete(g.name);
    const ids = T(g).filter($), on = ids.filter(i => $(i).checked).length;
    const sm = el('summary');
    const nm = el('span', g.name + ((L[g.name] || has(LP, g.name)) ? ' 👤' : '')), cnt = el('span', '(' + on + '/' + ids.length + ')'); cnt.className = 'muted';
    const gp = GP(g), sum = ids.reduce((s, i) => s + basePrice(i), 0);
    const pr = el('span', gp != null ? '💰 ' + fmt(gp) : (sum ? 'Σ ' + fmt(sum) : '')); pr.className = 'nv-grp-price';
    pr.title = gp != null ? 'سعر القائمة كاملة' : 'مجموع أسعار تحاليل القائمة';
    const act = el('span'); act.className = 'nv-grp-act';
    const stop = fn => e => { e.preventDefault(); e.stopPropagation(); fn(); };
    const b0 = el('button', '＋', stop(() => openPicker(g))); b0.title = 'إضافة تحليل للقائمة';
    const b1 = el('button', '☑', stop(() => { ids.forEach(i => check(i, true)); render(); })); b1.title = 'اختيار كل تحاليل القائمة';
    const b2 = el('button', '☐', stop(() => { ids.forEach(i => check(i, false)); render(); })); b2.title = 'إلغاء الكل';
    const b3 = el('button', '⚙', stop(() => { editing.has(g.name) ? editing.delete(g.name) : (editing.add(g.name), open.add(g.name)); render(); })); b3.title = 'تعديل القائمة (أسعار، ترتيب، قسم)';
    act.append(b0, b1, b2, b3); sm.append(nm, cnt, pr, act); d.append(sm);

    const body = el('div'); body.className = 'nv-grp-body';
    const gr = el('div'); gr.className = 'nv-sec-grid'; gr.style.padding = '2px 0';
    const isEd = editing.has(g.name);
    T(g).forEach((id, k) => {
      if (!$(id)) return;
      const row = el('div'); row.className = 'nv-grp-row';
      const c = el('input'), t = el('label');
      c.type = 'checkbox'; c.checked = $(id).checked; c.onchange = () => { check(id, c.checked); render(); };
      if (manage.has(g.name)) {
        const ms = (msel[g.name] = msel[g.name] || new Set());
        const mc = el('input'); mc.type = 'checkbox'; mc.checked = ms.has(id); mc.title = 'تحديد للمسح';
        mc.onchange = () => { mc.checked ? ms.add(id) : ms.delete(id); render(); }; row.append(mc);
      }
      t.append(c, ' ' + label(id)); row.append(t);
      if (isEd) {
        const p = num('السعر', priceFor(id, currentDoctorId()) ?? ''); p.style.width = '70px'; p.onchange = () => nvSetOverride(id, p.value);
        const mv = dx => () => { const j = k + dx; if (j < 0 || j >= T(g).length) return; mutate(g, 'تغيير الترتيب', a => { [a[k], a[j]] = [a[j], a[k]]; }); };
        const sv = el('button', '💾', () => nvSaveDefaultPrice(id, p.value)); sv.title = 'حفظ السعر كافتراضي';
        const rn = el('button', '✏️', () => nvRenameTest(String(id))); rn.title = 'تعديل اسم التحليل';
        const dl = el('button', '🗑', () => deleteChoice(id, g)); dl.title = 'مسح التحليل (من القائمة / القسم / الاثنين)';
        const vb = el('button', hiddenIn(g, id) ? '🙈' : '👁', () => setVis(id, hiddenIn(g, id) ? 'show' : 'hide')); vb.title = hiddenIn(g, id) ? 'مخفي من القسم — اضغط لإظهاره بالقسم أيضًا' : 'ظاهر بالقسم وبالقائمة — اضغط لإخفائه من القسم';
        row.append(p, el('button', '↑', mv(-1)), el('button', '↓', mv(1)), sv, rn, vb, dl);
      } else {
        const px = el('span', fmt(basePrice(id))); px.className = 'nv-grp-px muted'; px.title = 'سعر التحليل'; row.append(px);
      }
      const x = el('button', '✖', () => deleteChoice(id, g));
      x.className += ' nv-grp-x'; x.title = 'مسح التحليل: من القائمة / من القسم / من الاثنين'; row.append(x);
      gr.append(row);
    });
    body.append(gr);

    const bar = el('div'); bar.className = 'nv-grp-bar';
    bar.append(el('button', '＋ إضافة تحليل', () => openPicker(g)), el('button', '✏️ اسم القائمة', () => renameGroup(g)), el('button', '🗑 مسح القائمة', () => deleteGroup(g)));
    if (L[g.name] || has(LP, g.name)) bar.append(el('button', '↺ إلغاء تعديل هذا المريض', () => { if (g.applied) ids.forEach(i => nvSetOverride(i, '')); g.applied = false; delete L[g.name]; delete LP[g.name]; applyGroupPrice(g); render(); }));
    bar.append(el('button', '🧹 مسح عدة تحاليل', () => { manage.has(g.name) ? manage.delete(g.name) : manage.add(g.name); msel[g.name] = new Set(); render(); }),
      el('button', '👁 إظهار الكل بالقسم', () => setVisAll(g, 'show')), el('button', '🙈 إخفاء الكل من القسم', () => setVisAll(g, 'hide')), el('button', '♻️ استرجاع المحذوف', openRestore));
    body.append(bar);
    if (manage.has(g.name)) {
      const ms = (msel[g.name] = msel[g.name] || new Set()), mb = el('div'); mb.className = 'nv-grp-mbar';
      const all = T(g).filter($);
      const pick = fn => () => { ms.clear(); all.filter(fn).forEach(i => ms.add(i)); render(); };
      const sel = () => Array.from(ms).filter($);
      mb.append(el('span', 'المحدد: ' + sel().length),
        el('button', 'تحديد الكل', pick(() => true)),
        el('button', 'تحديد التلقائية (G_)', pick(i => /^G_/i.test(codeOf(i)))),
        el('button', 'تحديد سعرها 0', pick(i => basePrice(i) === 0)),
        el('button', 'إلغاء التحديد', pick(() => false)),
        el('button', '✖ مسح المحدد من القائمة', () => { const ids = sel(); if (!ids.length) return; askScope('مسح ' + ids.length + ' تحليل من ' + g.name).then(sc => { if (sc) { ms.clear(); change(g, sc, [], ids); } }); }),
        el('button', '🗑 مسح المحدد نهائيًا', () => { const ids = sel(); if (!ids.length) return; if (!confirm('مسح ' + ids.length + ' تحليل نهائيًا من قائمة الطلبات (من القسم والقائمة)؟\nالنتائج والزيارات القديمة ما تتأثر، ويمكن استرجاعها من ♻️.')) return; ms.clear(); bulkHide(ids); }),
        el('button', 'إنهاء', () => { manage.delete(g.name); render(); }));
      body.append(mb);
    }

    if (isEd) {
      const ed = el('div'); ed.className = 'nv-grp-edit';
      const gpi = num('سعر القائمة', GP(g));
      gpi.onchange = () => { if (g.applied) ids.forEach(i => nvSetOverride(i, '')); delete LP[g.name]; g.price = gpi.value === '' ? null : +gpi.value; g.applied = false; applyGroupPrice(g); save(); };
      const sel = el('select'); sel.title = 'القسم الذي تظهر فيه القائمة';
      sel.append(new Option(COMP + ' (عامة)', ''));
      secList().forEach(s => sel.append(new Option(secName(s), s.dataset.sec)));
      sel.value = (findSec(g) === comp) ? '' : findSec(g).dataset.sec;
      sel.onchange = () => { const s = secList().find(x => String(x.dataset.sec) === sel.value); g.section = s ? secName(s) : ''; g.section_id = s ? +s.dataset.sec : null; save(); };
      const hid = el('input'); hid.type = 'checkbox'; hid.checked = g.hide !== false;
      hid.onchange = () => { g.hide = hid.checked; save(); };
      const hl = el('label'); hl.append(hid, ' إخفاء تحاليلها من القائمة العادية');
      ed.append(gpi, sel, hl);
      body.append(ed);
    }
    d.append(body); host.append(d);
  }

  function render() {
    // نظّف كل الحاويات ثم وزّع القوائم على أقسامها
    const hosts = new Map();
    secList().concat([comp]).forEach(s => {
      let w = s.querySelector(':scope > .nv-grp-wrap');
      if (!w) { w = document.createElement('div'); w.className = 'nv-grp-wrap'; s.querySelector(':scope > summary').after(w); }
      w.innerHTML = ''; if (s === comp) w.dataset.comp = '1';
      hosts.set(s, w);
      const acts = s.querySelector(':scope > summary .nv-sec-actions');
      if (acts && !acts.querySelector('.nv-grp-add')) {
        const b = el('button', s === comp ? '＋ قائمة' : '📋 قائمة');
        b.className = 'nv-grp-add'; b.title = s === comp ? 'إضافة تحليل شامل / قائمة عامة' : 'إنشاء قائمة تحاليل داخل هذا القسم (تختار تحاليلها)';
        b.onclick = e => { e.preventDefault(); e.stopPropagation(); newGroup(s === comp ? null : {name: secName(s), id: +s.dataset.sec}); };
        acts.prepend(b);
      }
    });
    G.forEach(g => { const s = findSec(g); renderGroup(g, hosts.get(s) || hosts.get(comp)); });
    // عدّاد كل قسم (عدد القوائم) + علامة ✓ لقسم الشوامل
    hosts.forEach((w, s) => {
      if (s === comp) {
        s.querySelector('.nv-sec-count').textContent = '(' + w.children.length + ')';
        const n = new Set(G.filter(g => findSec(g) === comp).flatMap(g => T(g).filter($).filter(i => $(i).checked))).size;
        s.querySelector('.nv-sec-sel').textContent = n ? '✓ ' + n : '';
      }
    });
    hideDuplicates();
  }

  // إخفاء المكرر من القائمة العادية: أعضاء القوائم + التحليل المجمّع القديم
  const composite = id => G.find(g => { const names = [g.name].concat(g.aliases || []).map(norm); const m = TEST_META[id] || {}; return !g.tests.includes(+id) && [m.name, m.code].some(n => n && names.includes(norm(n))); });
  // ظهور التحليل بالقسم: افتراضيًا حسب «إخفاء تحاليلها من القائمة العادية»، ويقدر يتغيّر لكل تحليل (g.vis)
  const hiddenIn = (g, id) => (g.vis && g.vis[id]) ? g.vis[id] === 'hide' : g.hide !== false;
  function hideDuplicates() {
    const hid = new Set();
    G.forEach(g => T(g).forEach(i => { if (hiddenIn(g, +i)) hid.add(+i); }));
    document.querySelectorAll('.test-check').forEach(c => { const w = document.getElementById('test_item_' + c.value); if (w) w.style.display = hid.has(+c.value) || composite(c.value) ? 'none' : ''; });
  }
  function setVis(id, v) { id = +id; G.forEach(g => { if (g.tests.includes(id)) { g.vis = g.vis || {}; g.vis[id] = v; } }); return save(); }

  // نافذة اختيارات
  function choice(title, btns) {
    const {ov, bx} = overlay(); bx.style.width = 'min(460px,94vw)';
    const h = document.createElement('div'); h.style.cssText = 'font-weight:700;margin-bottom:10px'; h.textContent = title; bx.append(h);
    btns.forEach(([t, bg, fn]) => { const b = el('button', t, () => { ov.remove(); if (fn) fn(); }); b.style.cssText = 'display:block;width:100%;margin:6px 0;padding:9px 12px;border-radius:8px;border:0;cursor:pointer;color:#fff;background:' + bg; bx.append(b); });
  }
  function fullDelete(id) { if (typeof nvDeleteTest === 'function') nvDeleteTest(String(id)); }
  // مسح تحليل موجود بقوائم: من القائمة فقط / من القسم فقط (يبقى بالقائمة) / من الاثنين (مسح نهائي)
  function deleteChoice(id, g0) {
    id = +id;
    const gs = G.filter(g => T(g).includes(id));
    if (!gs.length) { fullDelete(id); return; }
    const nm = label(id), btns = [];
    gs.forEach(g => btns.push(['✖ من القائمة فقط: ' + g.name + ' (يبقى بالقسم)', '#0369a1', () => askScope('مسح ' + nm + ' من ' + g.name).then(sc => { if (sc) { change(g, sc, [], [id]); } })]));
    const shown = gs.some(g => !hiddenIn(g, id));
    btns.push([shown ? '🙈 من القسم فقط (يبقى بالقائمة)' : '👁 إظهاره بالقسم أيضًا (بالقسم وبالقائمة)', '#15803d', () => setVis(id, shown ? 'hide' : 'show')]);
    btns.push(['🗑 من القسم والقائمة معًا (مسح نهائي)', '#b91c1c', () => fullDelete(id)]);
    btns.push(['إلغاء', '#64748b', null]);
    choice('«' + nm + '» — شنو تريد؟', btns);
  }
  window.nvDeleteChoice = id => deleteChoice(id);

  // تحليل انمسح نهائيًا: ينشال من كل القوائم
  window.nvGroupsForget = function (ids) {
    ids = [].concat(ids).map(Number); let ch = false;
    G.forEach(g => {
      ids.forEach(id => {
        const i = g.tests.indexOf(id); if (i >= 0) { g.tests.splice(i, 1); ch = true; }
        if (L[g.name]) { const j = L[g.name].indexOf(id); if (j >= 0) L[g.name].splice(j, 1); }
      });
    });
    if (ch) save(); else render();
  };

  // كتابة RFT أو LFT أو TFT بحقل التحاليل تختار تحاليل القائمة المنفصلة بدل الحقل الواحد
  document.addEventListener('change', e => {
    const c = e.target;
    if (!c.classList || !c.classList.contains('test-check')) return;
    const g = c.checked && composite(c.value);
    if (g && T(g).length) { check(c.value, false); T(g).forEach(i => check(i, true)); }
    G.forEach(applyGroupPrice);
    render();
  });

  // البحث: القوائم تطابق باسمها أو بأسماء تحاليلها، ويُفتح قسمها
  search.addEventListener('input', () => setTimeout(() => {
    const q = norm(search.value);
    grid.querySelectorAll('.nv-grp').forEach(d => {
      const g = G.find(x => x.name === d.dataset.gname); if (!g) return;
      const hay = norm([g.name].concat(g.aliases || [], T(g).map(i => label(i) + ' ' + ((TEST_META[i] || {}).code || ''))).join(' '));
      const show = !q || hay.includes(q);
      d.style.display = show ? '' : 'none';
      if (q && show) { d.open = true; let p = d.closest('.nv-sec'); while (p) { p.style.display = ''; p.open = true; p = p.parentElement && p.parentElement.closest('.nv-sec'); } }
    });
    if (!q) comp.style.display = '';
    else if (!comp.querySelector('.nv-grp:not([style*="none"])')) comp.style.display = 'none';
    hideDuplicates();
  }, 0));

  fetch('/api/test-groups').then(r => r.json()).then(j => { if (j.created) return location.reload(); G = j.groups; render(); });
});
