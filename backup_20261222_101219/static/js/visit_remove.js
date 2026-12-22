// v296: مسح تحاليل من مريض واحد (مثلاً الدهون لغير الصائم)
document.addEventListener('DOMContentLoaded', function () {
  const ids = document.getElementById('lisShownIds'), list = window.LIS_OTS || [];
  const vid = (location.pathname.match(/visits\/(\d+)\//) || [])[1];
  if (!ids || !vid || !list.length) return;
  const btn = document.createElement('button'), dlg = document.createElement('dialog');
  btn.type = 'button'; btn.className = 'btn small'; btn.textContent = '🗑 مسح تحاليل من هذا المريض'; btn.style.margin = '6px';
  dlg.style.cssText = 'direction:rtl;border-radius:12px;max-height:80vh;min-width:300px';
  ids.closest('form').before(btn); document.body.append(dlg);
  list.forEach(([id, name, status]) => {
    const l = document.createElement('label'), c = document.createElement('input'), done = status === 'Completed' || status === 'Verified';
    l.style.display = 'block'; c.type = 'checkbox'; c.value = id; c.disabled = done;
    l.append(c, ' ' + name + (done ? ' (مكتمل: يُمسح من صفحة تعديل الزيارة)' : '')); dlg.append(l);
  });
  const ok = document.createElement('button'), no = document.createElement('button');
  ok.type = no.type = 'button'; ok.className = no.className = 'btn small'; ok.textContent = 'مسح المحدد'; no.textContent = 'إلغاء';
  dlg.append(ok, no); btn.onclick = () => dlg.showModal(); no.onclick = () => dlg.close();
  ok.onclick = async () => {
    const sel = [...dlg.querySelectorAll('input:checked')];
    if (!sel.length || !confirm('مسح ' + sel.length + ' تحليل من هذا المريض؟ النتائج المكتوبة وغير المحفوظة تضيع.')) return;
    ok.disabled = true;
    for (const c of sel) await fetch('/front-desk/visits/' + vid + '/remove-test/' + c.value, {method: 'POST'});
    location.reload();
  };
});
