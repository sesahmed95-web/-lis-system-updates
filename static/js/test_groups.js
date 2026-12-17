/* v298: قوائم التحاليل تظهر داخل القسم التابعة له (Biochemistry / Immunology ...)،
   والشوامل/العامة بقسم خاص «التحاليل الشاملة». أي تحليل من أي قسم يقدر ينضم لأي قائمة. */
document.addEventListener('DOMContentLoaded', function () {
  const search = document.getElementById('testFilterInput');
  const grid = document.querySelector('.nv-checkbox-grid');
  if (!search || !grid) return;
  const COMP = 'التحاليل الشاملة';
  let G = [], open = new Set(), editing = new Set();
  const L = {};   // تعديلات «لهذا المريض فقط» (بذاكرة الصفحة، ما تنحفظ)
  const T = g => L[g.name] || g.tests;

  const st = document.createElement('style');
  st.textContent = `
  .nv-grp-wrap{grid-column:1/-1;padding:2px 12px 4px}
  .nv-grp{border:1px solid rgba(56,189,248,.55);border-radius:8px;margin:3px 0;background:rgba(56,189,248,.08)}
  .nv-grp>summary{cursor:pointer;display:flex;gap:6px;align-items:center;padding:4px 8px;font-weight:600;font-size:13px;list-style:none}
  .nv-grp>summary::-webkit-details-marker{display:none}
  .nv-grp>summary::before{content:'\\25C2';color:#64748B;transition:transform .15s}
  .nv-grp[open]>summary::before{transform:rotate(-90deg)}
  .nv-grp-act{margin-inline-start:auto;display:inline-flex;gap:3px}
  .nv-grp-act button,.nv-grp-add{border:none;background:transparent;cursor:pointer;font-size:12px;padding:0 3px;opacity:.75}
  .nv-grp-act button:hover,.nv-grp-add:hover{opacity:1}
  .nv-grp-body{padding:2px 10px 8px}
  .nv-grp-edit{border-top:1px dashed rgba(100,116,139,.5);margin-top:6px;padding-top:6px;display:flex;flex-wrap:wrap;gap:4px;align-items:center}
  .nv-grp-edit .btn,.nv-grp-edit select,.nv-grp-edit input{margin:2px}
  .nv-grp-row{display:flex;align-items:center;gap:3px;flex-wrap:wrap}
  .nv-grp-row label{flex:1;min-width:150px}
  .nv-grp-comp>summary{color:#0369a1}
  `;
  document.head.appendChild(st);

  const $ = id => document.getElementById('test_' + id);
  const label = id => { const l = document.getElementById('test_label_' + id); return l ? (l.dataset.short || l.dataset.full) : '#' + id; };   // المختصر أولاً
  const norm = s => (s || '').toLowerCase().replace(/[^a-z0-9\u0600-\u06ff]/g, '');
  function check(id, on) { const c = $(id); if (c && c.checked !== on) { c.checked = on; c.dispatchEvent(new Event('change', {bubbles: true})); } }
  function save() { return fetch('/api/test-groups', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({groups: G})}).then(r => { if (!r.ok) alert('تعذّر الحفظ'); render(); }); }
  function el(tag, text, fn) { const e = document.createElement(tag); if (text) e.textContent = text; if (tag === 'button') { e.type = 'button'; e.className = 'btn small'; } if (fn) e.onclick = fn; return e; }
  function num(ph, val) { const i = el('input'); i.type = 'number'; i.min = 0; i.placeholder = ph; i.value = val ?? ''; i.style.cssText = 'width:100px;margin:0 6px'; i.addEventListener('keydown', e => { if (e.key === 'Enter') e.preventDefault(); }); return i; }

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

  // سؤال: التعديل لكل المرضى (دائم) أم لهذا المريض فقط
  function askScope(msg) {
    return new Promise(res => {
      const ov = document.createElement('div');
      ov.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:99999;display:flex;align-items:center;justify-content:center';
      const bx = document.createElement('div');
      bx.style.cssText = 'background:#fff;color:#0f172a;border-radius:12px;padding:18px 20px;max-width:420px;text-align:center;box-shadow:0 10px 40px rgba(0,0,0,.35)';
      const h = document.createElement('div'); h.style.cssText = 'font-weight:700;margin-bottom:12px'; h.textContent = msg + ' — تريده لكل المرضى أم لهذا المريض فقط؟';
      const done = v => { ov.remove(); res(v); };
      const mk = (t, v, bg) => { const b = el('button', t, () => done(v)); b.style.cssText = 'margin:4px;padding:8px 14px;border-radius:8px;border:0;cursor:pointer;color:#fff;background:' + bg; return b; };
      bx.append(h, mk('✔ لكل المرضى (دائم)', 'all', '#0369a1'), mk('👤 لهذا المريض فقط', 'visit', '#15803d'), mk('إلغاء', null, '#64748b'));
      ov.append(bx); document.body.append(ov);
    });
  }
  function mutate(g, what, fn) {
    askScope(what).then(sc => {
      if (!sc) return;
      if (sc === 'all') { delete L[g.name]; fn(g.tests); save(); }
      else { L[g.name] = L[g.name] || g.tests.slice(); fn(L[g.name]); render(); }
    });
  }

  // سعر القائمة كلها: يوضع على أول تحليل والباقي صفر (لهذه الزيارة)
  function applyGroupPrice(g) {
    if (g.price == null) return;
    const ids = T(g).filter($), all = ids.length && ids.every(i => $(i).checked);
    if (all) { const share = Math.floor(g.price / ids.length); ids.forEach((id, k) => nvSetOverride(id, k ? share : g.price - share * (ids.length - 1))); g.applied = true; }
    else if (!ids.some(i => $(i).checked)) g.applied = false;
  }

  function newGroup(sec) {
    const n = prompt(sec ? 'اسم القائمة الجديدة داخل قسم ' + sec.name + ' (بالإنكليزي)' : 'اسم التحليل الشامل / القائمة العامة');
    if (!n) return;
    G.push({name: n, tests: [], aliases: [], price: null, section: sec ? sec.name : '', section_id: sec ? sec.id : null, hide: true});
    open.add(n); editing.add(n); save();
  }

  function renderGroup(g, host) {
    const d = el('details'); d.className = 'nv-grp' + (host.dataset.comp ? ' nv-grp-comp' : '');
    d.dataset.gname = g.name; d.open = open.has(g.name);
    d.ontoggle = () => d.open ? open.add(g.name) : open.delete(g.name);
    const ids = T(g).filter($), on = ids.filter(i => $(i).checked).length;
    const sm = el('summary');
    const nm = el('span', g.name + (L[g.name] ? ' 👤' : '')), cnt = el('span', '(' + on + '/' + ids.length + ')'); cnt.className = 'muted';
    const act = el('span'); act.className = 'nv-grp-act';
    const stop = fn => e => { e.preventDefault(); e.stopPropagation(); fn(); };
    const b1 = el('button', '☑', stop(() => { ids.forEach(i => check(i, true)); render(); })); b1.title = 'اختيار كل تحاليل القائمة';
    const b2 = el('button', '☐', stop(() => { ids.forEach(i => check(i, false)); render(); })); b2.title = 'إلغاء الكل';
    const b3 = el('button', '⚙', stop(() => { editing.has(g.name) ? editing.delete(g.name) : (editing.add(g.name), open.add(g.name)); render(); })); b3.title = 'تعديل القائمة';
    act.append(b1, b2, b3); sm.append(nm, cnt, act); d.append(sm);

    const body = el('div'); body.className = 'nv-grp-body';
    const gr = el('div'); gr.className = 'nv-sec-grid'; gr.style.padding = '2px 0';
    const isEd = editing.has(g.name);
    T(g).forEach((id, k) => {
      if (!$(id)) return;
      const row = el('div'); row.className = 'nv-grp-row';
      const c = el('input'), t = el('label');
      c.type = 'checkbox'; c.checked = $(id).checked; c.onchange = () => { check(id, c.checked); render(); };
      t.append(c, ' ' + label(id)); row.append(t);
      if (isEd) {
        const p = num('السعر', priceFor(id, currentDoctorId()) ?? ''); p.style.width = '70px'; p.onchange = () => nvSetOverride(id, p.value);
        const mv = (dx) => () => { const j = k + dx; if (j < 0 || j >= T(g).length) return; mutate(g, 'تغيير الترتيب', a => { [a[k], a[j]] = [a[j], a[k]]; }); };
        row.append(p, el('button', '↑', mv(-1)), el('button', '↓', mv(1)), el('button', '💾', () => nvSaveDefaultPrice(id, p.value)), el('button', '✏️', () => nvRenameTest(String(id))), el('button', '✖', () => mutate(g, 'حذف ' + label(id) + ' من القائمة', a => { const i = a.indexOf(id); if (i >= 0) a.splice(i, 1); })));
        row.lastChild.previousSibling.previousSibling.title = 'حفظ السعر كافتراضي';
      }
      gr.append(row);
    });
    body.append(gr);

    if (isEd) {
      const ed = el('div'); ed.className = 'nv-grp-edit';
      const gp = num('سعر القائمة', g.price);
      gp.onchange = () => { if (g.applied) ids.forEach(i => nvSetOverride(i, '')); g.price = gp.value === '' ? null : +gp.value; g.applied = false; applyGroupPrice(g); save(); };
      const add = el('select'); add.append(new Option('+ أضف تحليل للقائمة', ''));
      const metas = Object.keys(TEST_META).map(Number).filter(i => $(i) && !T(g).includes(i));
      const bySec = {};
      metas.forEach(i => (bySec[(TEST_META[i].section || 'بدون قسم')] = bySec[(TEST_META[i].section || 'بدون قسم')] || []).push(i));
      Object.keys(bySec).sort((a, b) => (norm(a) === norm(g.section) ? -1 : norm(b) === norm(g.section) ? 1 : a.localeCompare(b))).forEach(s => {
        const og = document.createElement('optgroup'); og.label = s;
        bySec[s].sort((a, b) => label(a).localeCompare(label(b))).forEach(i => og.append(new Option(label(i), i)));
        add.append(og);
      });
      add.onchange = () => { if (add.value) { const v = +add.value; mutate(g, 'إضافة ' + label(v) + ' للقائمة', a => { if (!a.includes(v)) a.push(v); }); } };
      const sel = el('select'); sel.title = 'القسم الذي تظهر فيه القائمة';
      sel.append(new Option(COMP + ' (عامة)', ''));
      secList().forEach(s => sel.append(new Option(secName(s), s.dataset.sec)));
      sel.value = (findSec(g) === comp) ? '' : findSec(g).dataset.sec;
      sel.onchange = () => { const s = secList().find(x => String(x.dataset.sec) === sel.value); g.section = s ? secName(s) : ''; g.section_id = s ? +s.dataset.sec : null; save(); };
      const hid = el('input'); hid.type = 'checkbox'; hid.checked = g.hide !== false;
      hid.onchange = () => { g.hide = hid.checked; save(); };
      const hl = el('label'); hl.append(hid, ' إخفاء تحاليلها من القائمة العادية');
      ed.append(gp, add, sel, hl,
        el('button', 'تعديل اسم القائمة', () => { const n = prompt('الاسم', g.name); if (n) { editing.delete(g.name); open.delete(g.name); g.name = n; editing.add(n); open.add(n); save(); } }),
        el('button', 'مسح القائمة', () => { if (confirm('مسح ' + g.name + '؟')) { G.splice(G.indexOf(g), 1); editing.delete(g.name); save(); } }));
      if (L[g.name]) ed.append(el('button', '↺ إلغاء تعديل هذا المريض', () => { delete L[g.name]; render(); }));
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
        const b = el('button', s === comp ? '＋ قائمة' : '📋');
        b.className = 'nv-grp-add'; b.title = s === comp ? 'إضافة تحليل شامل / قائمة عامة' : 'إنشاء قائمة تحاليل داخل هذا القسم';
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
  function hideDuplicates() {
    const inGroup = new Set(G.filter(g => g.hide !== false).flatMap(T));
    document.querySelectorAll('.test-check').forEach(c => { const w = document.getElementById('test_item_' + c.value); if (w) w.style.display = inGroup.has(+c.value) || composite(c.value) ? 'none' : ''; });
  }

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
