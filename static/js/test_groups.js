document.addEventListener('DOMContentLoaded', function () {
  const search = document.getElementById('testFilterInput');
  if (!search) return;
  let G = [], open = new Set();
  const box = document.createElement('div');
  box.style.cssText = 'border:2px solid #38bdf8;border-radius:10px;padding:8px;margin:8px 0';
  search.parentElement.after(box);
  const $ = id => document.getElementById('test_' + id);
  const label = id => { const l = document.getElementById('test_label_' + id); return l ? l.dataset.full : '#' + id; };
  const norm = s => (s || '').toLowerCase().replace(/[^a-z0-9\u0600-\u06ff]/g, '');
  function check(id, on) { const c = $(id); if (c && c.checked !== on) { c.checked = on; c.dispatchEvent(new Event('change', {bubbles: true})); } }
  function save() { return fetch('/api/test-groups', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({groups: G})}).then(r => { if (!r.ok) alert('تعذّر الحفظ'); render(); }); }
  function el(tag, text, fn) { const e = document.createElement(tag); if (text) e.textContent = text; if (tag === 'button') { e.type = 'button'; e.className = 'btn small'; e.style.margin = '2px'; } if (fn) e.onclick = fn; return e; }
  function num(ph, val) { const i = el('input'); i.type = 'number'; i.min = 0; i.placeholder = ph; i.value = val ?? ''; i.style.cssText = 'width:100px;margin:0 6px'; i.addEventListener('keydown', e => { if (e.key === 'Enter') e.preventDefault(); }); return i; }
  // سعر القائمة كلها: يوضع على أول تحليل والباقي صفر (لهذه الزيارة)
  function applyGroupPrice(g) {
    if (g.price == null) return;
    const ids = g.tests.filter($), all = ids.length && ids.every(i => $(i).checked);
    if (all) { const share = Math.floor(g.price / ids.length); ids.forEach((id, k) => nvSetOverride(id, k ? share : g.price - share * (ids.length - 1))); g.applied = true; }
    else if (!ids.some(i => $(i).checked)) g.applied = false;   // مسح تحليل من الشامل يطرح حصته فقط
  }
  function render() {
    box.innerHTML = '';
    box.append(el('b', 'قوائم التحاليل (الكيمياء والشاملة) '), el('button', '+ قائمة / شامل جديد', () => { const n = prompt('اسم القائمة'); if (n) { G.push({name: n, tests: [], aliases: [], price: null}); save(); } }));
    G.forEach((g, gi) => {
      const d = el('details'); d.open = open.has(gi);
      d.ontoggle = () => d.open ? open.add(gi) : open.delete(gi);
      const ids = g.tests.filter($);
      d.append(el('summary', g.name + '  (' + ids.filter(i => $(i).checked).length + '/' + ids.length + ')'));
      d.append(el('button', 'اختيار الكل', () => { ids.forEach(i => check(i, true)); render(); }), el('button', 'إلغاء الكل', () => { ids.forEach(i => check(i, false)); render(); }));
      const gp = num('سعر القائمة', g.price);
      gp.onchange = () => { if (g.applied) ids.forEach(i => nvSetOverride(i, '')); g.price = gp.value === '' ? null : +gp.value; g.applied = false; applyGroupPrice(g); save(); };
      d.append(gp);
      ids.forEach(id => {
        const row = el('div'), c = el('input'), t = el('label');
        c.type = 'checkbox'; c.checked = $(id).checked;
        c.onchange = () => { check(id, c.checked); render(); };
        t.append(c, ' ' + label(id));
        const p = num('السعر', priceFor(id, currentDoctorId()) ?? '');
        p.onchange = () => nvSetOverride(id, p.value);
        row.append(t, p, el('button', 'حفظ كافتراضي', () => nvSaveDefaultPrice(id, p.value)), el('button', '✏️', () => nvRenameTest(String(id))), el('button', '✖', () => { g.tests = g.tests.filter(x => x !== id); save(); }));
        d.append(row);
      });
      const add = el('select'); add.append(new Option('+ أضف تحليل للقائمة', ''));
      Object.keys(TEST_META).map(Number).filter(i => $(i) && !g.tests.includes(i)).sort((a, b) => label(a).localeCompare(label(b))).forEach(i => add.append(new Option(label(i), i)));
      add.onchange = () => { if (add.value) { g.tests.push(+add.value); save(); } };
      d.append(add, el('button', 'تعديل اسم القائمة', () => { const n = prompt('الاسم', g.name); if (n) { g.name = n; save(); } }), el('button', 'مسح القائمة', () => { if (confirm('مسح ' + g.name + '؟')) { G.splice(gi, 1); open.clear(); save(); } }));
      box.append(d);
    });
    hideDuplicates();
  }
  // إخفاء المكرر من القائمة العادية: أعضاء القوائم + التحليل المجمّع القديم
  const composite = id => G.find(g => { const names = [g.name].concat(g.aliases || []).map(norm); const m = TEST_META[id] || {}; return !g.tests.includes(+id) && [m.name, m.code].some(n => n && names.includes(norm(n))); });
  function hideDuplicates() {
    const inGroup = new Set(G.flatMap(g => g.tests));
    document.querySelectorAll('.test-check').forEach(c => { const w = document.getElementById('test_item_' + c.value); if (w) w.style.display = inGroup.has(+c.value) || composite(c.value) ? 'none' : ''; });
  }
  // كتابة RFT أو LFT بحقل التحاليل تختار تحاليل القائمة المنفصلة بدل الحقل الواحد
  document.addEventListener('change', e => {
    const c = e.target;
    if (!c.classList || !c.classList.contains('test-check')) return;
    const g = c.checked && composite(c.value);
    if (g && g.tests.length) { check(c.value, false); g.tests.forEach(i => check(i, true)); }
    G.forEach(applyGroupPrice);
    render();
  });
  search.addEventListener('input', () => setTimeout(hideDuplicates, 0));
  fetch('/api/test-groups').then(r => r.json()).then(j => { if (j.created) return location.reload(); G = j.groups; render(); });
});
