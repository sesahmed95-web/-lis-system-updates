# -*- coding: utf-8 -*-
"""صفحات HTML/JS الثابتة (مفصولة من app.py)."""

_PL_IMPORT_HTML = """<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>رفع قائمة كلف مختبر</title><style>
body{font-family:Tahoma,Arial;background:#F1F5F9;margin:0;padding:14px;color:#0F172A}.c{background:#fff;border:1px solid #CBD5E1;border-radius:12px;padding:14px;max-width:980px;margin:0 auto 12px}
h2{margin:0 0 8px}input,select,textarea{padding:8px;border:1px solid #CBD5E1;border-radius:8px;font:inherit}button{background:#205072;color:#fff;border:0;border-radius:8px;padding:9px 14px;font:700 13px Tahoma;cursor:pointer}
button.s{background:#E2E8F0;color:#0F172A}table{width:100%;border-collapse:collapse;margin-top:8px}th,td{border:1px solid #E2E8F0;padding:5px 7px;font-size:13px;text-align:right}th{background:#205072;color:#fff}
.r{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:8px 0}.ok{color:#15803D;font-weight:700}.er{color:#B91C1C;font-weight:700}.w{background:#FEF9C3}.bad{background:#FEE2E2}small{color:#64748B}</style></head><body>
<div class="c"><h2>📥 رفع قائمة كلف مختبر شريك</h2>
<small>القائمة التي يرسلها المختبر الآخر (كم يكلّفكم كل تحليل). ارفعها مرة ثانية متى تغيّرت الأسعار فتتحدّث الكلف المحفوظة وتُرحَّل تلقائيًا لسجل المرضى.</small>
<div class="r"><label>المختبر: <input id="lab" list="labs" placeholder="اختر أو اكتب اسم مختبر جديد" style="min-width:260px"></label><datalist id="labs"></datalist></div>
<div class="r"><button onclick="document.getElementById('fi').click()">📎 ملف Excel / CSV / نص</button><button onclick="document.getElementById('im').click()">📷 صورة / لقطة شاشة (ذكاء صناعي)</button>
<input type="file" id="fi" accept=".xlsx,.xlsm,.csv,.txt,.tsv" style="display:none"><input type="file" id="im" accept="image/*" style="display:none"></div>
<textarea id="tx" rows="5" style="width:100%;box-sizing:border-box" placeholder="أو الصق القائمة هنا: اسم التحليل ثم الكلفة بكل سطر&#10;CBC 3000&#10;TSH 7500"></textarea>
<div class="r"><button onclick="fromText()">قراءة النص</button><span id="msg"></span></div></div>
<div class="c" id="rv" style="display:none"><h2>مراجعة قبل الحفظ</h2><small>صحّح التحليل أو الكلفة. الصفوف الحمراء بلا مطابقة ولن تُحفظ حتى تختار لها تحليلًا (أو تتركها).</small>
<table><thead><tr><th>الاسم بالقائمة</th><th>التحليل عندنا</th><th>الكلفة</th><th>الحالة</th><th></th></tr></thead><tbody id="tb"></tbody></table>
<div class="r"><label><input type="checkbox" id="rep"> احذف تحاليل هذا المختبر غير الموجودة بالقائمة الجديدة</label></div>
<div class="r"><button onclick="save()">💾 حفظ وترحيل لسجل المرضى</button><span id="sm"></span></div></div>
<datalist id="tl"></datalist>
<script>
var D=__DATA__,rows=[],$=function(i){return document.getElementById(i);};
D.labs.forEach(function(l){var o=document.createElement('option');o.value=l;$('labs').appendChild(o);});
D.tests.forEach(function(t){var o=document.createElement('option');o.value=t.n+(t.c?' ['+t.c+']':'');$('tl').appendChild(o);});
function msg(t,c){$('msg').className=c||'';$('msg').textContent=t;}
function show(rs){rows=rs;$('rv').style.display='';draw();}
function draw(){var h='';rows.forEach(function(r,i){var cl=r.tid?(r.conf<1?'w':''):'bad';
 h+='<tr class="'+cl+'"><td>'+esc(r.name)+'</td><td><input list="tl" value="'+esc(r.tid?r.tname:'')+'" data-i="'+i+'" onchange="pick(this)" style="width:100%;box-sizing:border-box" placeholder="اختر تحليل"></td>'+
 '<td><input type="number" step="any" min="0" value="'+(r.cost==null?'':r.cost)+'" style="width:100px" onchange="rows['+i+'].cost=this.value"></td><td>'+(r.tid?(r.conf<1?'تطابق تقريبي':'✔'):'غير مطابق')+'</td>'+
 '<td><button class="s" onclick="rows.splice('+i+',1);draw()">✕</button></td></tr>';});$('tb').innerHTML=h;}
function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
function pick(el){var v=el.value.trim().toLowerCase(),r=rows[el.dataset.i],f=null;D.tests.forEach(function(t){if(!f&&((t.n+(t.c?' ['+t.c+']':'')).toLowerCase()===v||t.n.toLowerCase()===v||(t.c&&t.c.toLowerCase()===v)))f=t;});
 if(f){r.tid=f.id;r.tname=f.n;r.conf=1;}else{r.tid=null;r.tname='';}draw();}
function post(u,b){return fetch(u,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)}).then(function(r){return r.json();});}
function fromText(){var t=$('tx').value;if(!t.trim()){msg('الصق نصًا أولاً','er');return;}msg('جاري القراءة…');post('/api/partner-labs/parse',{text:t}).then(done).catch(function(){msg('تعذّر الاتصال','er');});}
function done(d){if(!d.ok){msg(d.error||'فشل','er');return;}msg('تمت قراءة '+d.rows.length+' سطر','ok');show(d.rows);}
$('fi').onchange=function(){var f=this.files[0];if(!f)return;msg('جاري القراءة…');var fd=new FormData();fd.append('file',f);fetch('/api/partner-labs/parse',{method:'POST',credentials:'same-origin',body:fd}).then(function(r){return r.json();}).then(done).catch(function(){msg('تعذّر الاتصال','er');});this.value='';};
$('im').onchange=function(){var f=this.files[0];if(!f)return;msg('الذكاء الصناعي يقرأ القائمة…');var self=this;
 var im=new Image(),u=URL.createObjectURL(f);im.onload=function(){var k=Math.min(1,2000/Math.max(im.width,im.height)),c=document.createElement('canvas');c.width=im.width*k;c.height=im.height*k;c.getContext('2d').drawImage(im,0,0,c.width,c.height);
  var b64=c.toDataURL('image/jpeg',.85).split(',')[1];post('/ai/api/extract-prices',{image:b64,mime:'image/jpeg'}).then(done).catch(function(){msg('تعذّر الاتصال','er');});};
 im.onerror=function(){msg('تعذّرت قراءة الصورة','er');};im.src=u;self.value='';};
function save(){var lab=$('lab').value.trim();if(!lab){$('sm').className='er';$('sm').textContent='اختر/اكتب اسم المختبر';return;}
 var items=rows.filter(function(r){return r.tid&&r.cost!==''&&r.cost!=null;}).map(function(r){return {tid:r.tid,cost:r.cost};});if(!items.length){$('sm').className='er';$('sm').textContent='لا توجد صفوف مطابقة للحفظ';return;}
 var sk=rows.length-items.length;if(sk&&!confirm(sk+' صف غير مطابق لن يُحفظ. متابعة؟'))return;
 $('sm').className='';$('sm').textContent='جاري الحفظ…';post('/api/partner-labs/save-prices',{lab:lab,rows:items,replace_all:$('rep').checked}).then(function(d){
  if(!d.ok){$('sm').className='er';$('sm').textContent=d.error||'فشل';return;}
  $('sm').className='ok';$('sm').textContent='✅ جديد '+d.added+' · تغيّر '+d.changed+' · بدون تغيير '+d.same+(d.removed?' · محذوف '+d.removed:'')+(d.synced?' · رُحّل لسجل المرضى':' · (الترحيل لسجل المرضى يتم بالمزامنة القادمة)');}).catch(function(){$('sm').className='er';$('sm').textContent='تعذّر الاتصال';});}
</script></body></html>"""

_V436_RECEIPT_JS = r"""
var nm=[].filter.call(document.querySelectorAll('input[type=text],input:not([type])'),function(i){return i.parentElement.textContent.indexOf('اسم المختبر')>=0})[0];
if(nm){var sv=document.createElement('button');sv.type='button';sv.id='lisSaveName';sv.textContent='💾 حفظ الاسم لكل المرضى';
 sv.style.cssText='margin:0 6px;padding:5px 12px;border-radius:6px;border:0;background:#166534;color:#fff;cursor:pointer';
 sv.onclick=function(){fetch('/api/slip-title',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:nm.value})}).then(function(r){if(!r.ok)throw 0;sv.textContent='✓ انحفظ لكل المرضى'}).catch(function(){sv.textContent='✗ ما انحفظ، جرّب مرة ثانية'})};
 nm.addEventListener('input',function(){sv.textContent='💾 حفظ الاسم لكل المرضى'});
 nm.parentNode.insertBefore(sv,nm.nextSibling);
 var hs=document.createElement('style');hs.textContent='@media print{#lisSaveName{display:none!important}}';document.head.appendChild(hs)}
function deep(t){return els.filter(function(e){return e.textContent.indexOf(t)>=0}).pop()}
var box=document.querySelector('.slip .in');
if(box){var base='.in,.in *{-webkit-print-color-adjust:exact;print-color-adjust:exact}';
 var soft='.in .f,.in .f span,.in .f i,.in .f b{border-bottom-color:transparent!important}.in .f{border-bottom:1px solid #e2e8f0!important;padding-bottom:1.5mm}.in th,.in td{border-color:#94a3b8!important}.in #rdyRow{border-radius:6px;padding:1.5mm 2mm}';
 var S=['',
  soft+'.in{border:2px solid #205072!important;border-radius:14px}.in h1{background:#205072!important;color:#fff!important;border:0!important;border-radius:10px!important}.in th{background:#f1f5f9}.in #rdyRow{background:#ecfeff}',
  soft+'.in{border:2px solid #000!important}.in,.in *{color:#000!important;background:transparent!important}.in h1{border:0!important;border-bottom:3px double #000!important;border-radius:0!important}.in th,.in td{border-color:#000!important}.in #rdyRow{border:1.5px solid #000!important}',
  soft+'.in{border:0!important;border-top:7px solid #0d9488!important;box-shadow:0 0 0 1px #99f6e4}.in h1{background:#ccfbf1!important;color:#115e59!important;border:0!important}.in .f b{color:#0f766e}.in th{background:#ccfbf1;color:#115e59}.in #rdyRow{background:#f0fdfa}',
  soft+'.in{border:4px double #7f1d1d!important;border-radius:6px}.in h1{background:#7f1d1d!important;color:#fff!important;border:0!important;border-radius:4px!important}.in .f b{color:#7f1d1d}.in th{background:#fef2f2}.in #rdyRow{background:#fff7ed}'];
 var st=document.createElement('style');st.textContent=base+(S[D.rs-1]||'');
 var bar=document.querySelector('.bar');
 if(bar){var lb=document.createElement('label');lb.textContent='ستايل الوصل (لكل المرضى) ';var se=document.createElement('select');
  ['كلاسيكي','ملون','أبيض وأسود','تركواز','فاخر'].forEach(function(n,i){var o=document.createElement('option');o.value=i+1;o.textContent=(i+1)+'. '+n;o.selected=i+1===D.rs;se.appendChild(o)});
  se.onchange=function(){fetch('/api/invoice-style',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({rc:+se.value})}).then(function(r){if(!r.ok)throw 0;D.rs=+se.value;st.textContent=base+(S[D.rs-1]||'')}).catch(function(){alert('ما انحفظ الستايل')})};
  lb.appendChild(se);bar.appendChild(lb)}
 document.head.appendChild(st);
 setTimeout(function(){var W=box.offsetWidth,H=box.offsetHeight,css='',i;if(!W)return;
  for(i=160;i<541;i+=8)css+='@media print and (min-width:'+i+'px) and (max-width:'+(i+7.99)+'px){:root{--zw:'+(i*.94/W).toFixed(3)+'}}';
  for(i=200;i<900;i+=8)css+='@media print and (min-height:'+i+'px) and (max-height:'+(i+7.99)+'px){:root{--zh:'+(i*.94/(H+16)).toFixed(3)+'}}';
  css+='@media print and (max-width:540px){html,body{margin:0!important;padding:0!important;height:auto!important;min-height:0!important}#sheet{width:'+W+'px!important;margin:0 auto!important;padding:0!important;zoom:min(1,var(--zw,1),var(--zh,1))}body .slip{width:'+W+'px!important;max-width:none!important;margin:2mm auto 0!important;transform:none!important}body .slip .in{width:'+W+'px!important;zoom:1!important;box-sizing:border-box}}';
  var f=document.createElement('style');f.textContent=css;document.head.appendChild(f)},400)}
"""

_V436_INVOICE_JS = r"""
function leaf(t){return [].slice.call(document.body.querySelectorAll('*')).filter(function(e){return !e.children.length&&e.textContent.replace(/[:\s]+$/,'').trim()===t})[0]}
var a=leaf('العمر'),g=leaf('الجنس'),d=leaf('الطبيب المحيل')||leaf('الطبيب المرسل');
if(a&&a.nextElementSibling&&g&&g.nextElementSibling){
 a.textContent='العمر / الجنس:';a.style.whiteSpace='nowrap';a.nextElementSibling.textContent=D.ag;
 var row=g.parentElement;g.style.display=g.nextElementSibling.style.display='none';
 if([].every.call(row.children,function(x){return x.style.display==='none'}))row.style.display='none'}
if(d){d.textContent='الطبيب المرسل:';d.style.whiteSpace='nowrap'}
var q=[].slice.call(document.images).filter(function(i){return /qr|^data:/i.test(i.getAttribute('src')||'')&&!/logo/i.test(i.className+i.alt)})[0];
var w=leaf('تتمنى لكم الشفاء العاجل')||leaf('نتمنى لكم الشفاء العاجل'),t1=leaf('الإجمالي')||leaf('مجموع أسعار التحاليل'),t2=leaf('المتبقي');
if(q){
 var p=q.parentElement,b=p!==document.body&&p.children.length<=2&&!(w&&p.contains(w))&&!(t1&&p.contains(t1))?p:q;
 var T=t1;while(T&&t2&&!T.contains(t2))T=T.parentElement;
 if(T&&/^(TR|TBODY|TFOOT)$/.test(T.tagName))T=T.closest('table');
 var ok=T&&t2&&T!==document.body&&!/السعر|اسم المريض/.test(T.textContent);
 if(ok||w){
  var c=document.createElement('div');c.id='lisQr';if(w)w.id='lisWish';c.style.cssText='flex:0 0 auto;text-align:center;font-size:10px';
  b.style.cssText+=';position:static!important;float:none!important;margin:0 auto!important';
  q.style.cssText+=';display:block;width:27mm;height:27mm;margin:0 auto';c.appendChild(b);
  if(c.textContent.indexOf('امسح')<0)c.appendChild(document.createTextNode('امسح لعرض النتيجة'));
  if(ok){var f=document.createElement('div');f.style.cssText='display:flex;align-items:center;gap:8mm;margin-top:8px;break-inside:avoid';
   T.parentNode.insertBefore(f,T);T.style.flex='1';T.style.margin='0';f.appendChild(T);f.appendChild(c)}
  else{c.style.margin='10px auto';w.parentNode.insertBefore(c,w)}}}
"""

_V445_CSS = """
h1,h2,.page-title{position:static!important;transform:none!important;white-space:nowrap}
table.lisT tbody tr:nth-child(even) td{background:#f8fafc}table.lisT tbody tr:hover td{background:#eef6ff}
table.lisT th{position:sticky;top:0;z-index:2}table.lisT td{vertical-align:middle;padding-top:7px;padding-bottom:7px}
#lisStats{display:flex;flex-wrap:wrap;gap:10px;padding:12px 18px 0;direction:rtl}
#lisStats a{flex:1 1 130px;background:#fff;color:#0f172a;border:1px solid #e2e8f0;border-radius:12px;padding:8px 14px;text-decoration:none;display:flex;gap:10px;align-items:center}
#lisStats a.on{border:2px solid #205072}#lisStats b{font-size:22px;color:#205072}#lisStats span{font-size:13px}
.lisPg{padding:3px 12px;border-radius:14px;text-decoration:none;font-size:13px}.lisPg.ok{background:#dcfce7;color:#166534}.lisPg.no{background:#fef3c7;color:#92400e}
#lisTools{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:8px 0}
#lisTools input{flex:1 1 220px;max-width:340px;padding:8px 12px;border:1px solid #cbd5e1;border-radius:8px}
#lisTools button{padding:6px 12px;border-radius:20px;border:1px solid #cbd5e1;background:#fff;color:#0f172a;cursor:pointer}
#lisTools button.on{background:#205072;border-color:#205072;color:#fff}
.lisEmpty{text-align:center;padding:28px;color:#475569;font-size:16px}
.lisEmpty a{display:inline-block;margin-top:10px;padding:8px 18px;border-radius:8px;background:#205072;color:#fff;text-decoration:none}
#lisLate{border:1px solid #fcd34d;background:#fffbeb;color:#0f172a;border-radius:12px;padding:12px;margin:12px 0}
#lisLate a{display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px;padding:7px 0;border-bottom:1px solid #fde68a;color:#0f172a;text-decoration:none}
"""

_V445_JS = r"""
function all(q,r){return [].slice.call((r||document).querySelectorAll(q))}
var home=all('a,button').filter(function(e){return e.textContent.indexOf('الرئيسية')>=0&&e.textContent.length<20})[0];
if(home){home.style.cssText+=';white-space:nowrap;flex:0 0 auto';var bar=home.parentElement;bar.style.flexWrap='wrap';
 [].forEach.call(bar.children,function(c){c.style.position='static';c.style.transform='none';if(!c.querySelector('input'))c.style.minWidth='max-content'})}
if(D.stats){var sr=document.createElement('div');sr.id='lisStats';
 D.stats.forEach(function(x){var a=document.createElement('a');a.href=x[2];var n=document.createElement('b');n.textContent=x[1];var l=document.createElement('span');l.textContent=x[0];a.appendChild(n);a.appendChild(l);if(location.pathname===x[2])a.className='on';sr.appendChild(a)});
 var host=document.querySelector('.topbar');if(host)host.parentNode.insertBefore(sr,host.nextSibling)}
var table=all('table').sort(function(a,b){return b.rows.length-a.rows.length})[0],filter='',q='';
if(!table)return;table.classList.add('lisT');
var heads=all('th',table).map(function(t){return t.textContent.trim().toLowerCase()});
function col(re){for(var i=0;i<heads.length;i++)if(re.test(heads[i]))return i;return -1}
var st=col(/^status|الحالة/),ph=col(/phone|الهاتف/);
function data(){return all('tr',table).filter(function(r){return !r.querySelector('th')&&r.cells.length>2})}
function isHead(r){return /أرسل الكل/.test(r.textContent)||all('a,button',r).some(function(b){return b.textContent.trim()==='Print'})}
function clean(){
 data().forEach(function(r){
  if(D.wa&&ph>=0&&r.cells[ph]&&r.cells[ph].textContent.trim()==='None'){r.cells[ph].textContent='ما عنده رقم';r.dataset.nophone=1;
   all('td',r).forEach(function(c){if(/تطبيق واتساب/.test(c.textContent)){c.textContent='المريض ما عنده رقم هاتف. ';var a=document.createElement('a');a.href='/front-desk/patients';a.textContent='أضف الرقم';c.appendChild(a)}})}
  if(ph>=0&&r.cells[ph]&&/^(None|—|)$/.test(r.cells[ph].textContent.trim()))r.dataset.nophone=1;
  var w=document.createTreeWalker(r,NodeFilter.SHOW_TEXT),n;
  while(n=w.nextNode()){var t=n.nodeValue.trim();
   if(t==='None')n.nodeValue='—';
   else{var m=t.match(/^(\d{4})-(\d\d)-(\d\d)T(\d\d:\d\d)(:\d\d(\.\d+)?)?$/);if(m)n.nodeValue=m[3]+'/'+m[2]+'/'+m[1]+' '+m[4]}}})}
var tools=document.createElement('div');tools.id='lisTools';var count=document.createElement('b');
function apply(){
 var head=null,shown=0,total=0,inGroup=0;
 data().forEach(function(r){
  if(isHead(r)){if(head)head.style.display=inGroup?'':'none';head=r;inGroup=0;return}
  total++;var ok=(!q||(r.textContent+' '+(head?head.textContent:'')).toLowerCase().indexOf(q)>=0)&&
   (!filter||(filter==='#np'?!!r.dataset.nophone:st>=0&&r.cells[st]&&r.cells[st].textContent.trim()===filter));
  r.style.display=ok?'':'none';if(ok){shown++;inGroup++}});
 if(head)head.style.display=inGroup?'':'none';
 var txt='العدد: '+shown+(shown!==total?' من '+total:'');if(count.textContent!==txt)count.textContent=txt}
function chip(label,val){var b=document.createElement('button');b.type='button';b.textContent=label;if(val===filter)b.className='on';
 b.onclick=function(){filter=val;all('button',tools).forEach(function(x){x.classList.remove('on')});b.classList.add('on');apply()};tools.appendChild(b)}
if(D.prog){all('tr',table).forEach(function(r){if(r.querySelector('th')||r.cells.length<3)return;var p=D.prog[r.cells[0].textContent.trim()];if(!p)return;
 var i=col(/status|الحالة/);if(i<0)i=2;var a=document.createElement('a');a.href='/front-desk/visits/'+p[2]+'/results';
 a.textContent=p[0]>=p[1]?'مكتملة':'ناقص '+(p[1]-p[0]);a.className='lisPg '+(p[0]>=p[1]?'ok':'no');r.cells[i].textContent='';r.cells[i].appendChild(a)})}
clean();
if(D.q){var inp=document.createElement('input');inp.placeholder='🔎 بحث بالاسم أو الرقم أو التحليل';inp.oninput=function(){q=inp.value.trim().toLowerCase();apply()};tools.appendChild(inp)}
var seen={};data().forEach(function(r){if(st>=0&&!isHead(r)&&r.cells[st]){var v=r.cells[st].textContent.trim();if(v&&v.length<25)seen[v]=(seen[v]||0)+1}});
var keys=Object.keys(seen),np=data().filter(function(r){return r.dataset.nophone}).length;
if(keys.length>1||np){chip('الكل','');if(keys.length>1)keys.forEach(function(k){chip(k+' ('+seen[k]+')',k)});if(np)chip('بدون رقم ('+np+')','#np')}
tools.appendChild(count);table.parentNode.insertBefore(tools,table);apply();
if(D.empty&&!data().length){var em=document.createElement('div');em.className='lisEmpty';em.appendChild(document.createTextNode(D.empty[0]));
 if(D.empty[1]){em.appendChild(document.createElement('br'));var l=document.createElement('a');l.href=D.empty[2];l.textContent=D.empty[1];em.appendChild(l)}
 table.parentNode.insertBefore(em,table.nextSibling)}
var mo=new MutationObserver(function(){mo.disconnect();clean();apply();mo.observe(table,{childList:true,subtree:true})});mo.observe(table,{childList:true,subtree:true});
if(D.late&&D.late.length){var box=document.createElement('div');box.id='lisLate';var h=document.createElement('b');h.textContent='⏰ تحاليل متأخرة من أيام سابقة ('+D.late.length+')';box.appendChild(h);
 D.late.forEach(function(x){var a=document.createElement('a');a.href='/front-desk/visits/'+x.id+'/results';
  [x.name+' — '+x.reg,x.n+' تحليل ناقص',x.date,x.phone||'بدون رقم'].forEach(function(t){var sp=document.createElement('span');sp.textContent=t;a.appendChild(sp)});box.appendChild(a)});
 tools.parentNode.insertBefore(box,tools)}
"""

_V256_PE_JS = r'''(function(){
  var D = __PE_DATA__; if (!D || !D.rows || !D.rows.length) return;
  var VID = D.visit, on = false, bar, fab;
  function trs(){ return Array.prototype.filter.call(document.querySelectorAll('.lis-pn254 .rs-a-table tr.rs-a-main'), function(t){ return t.querySelector('td.rs-a-res'); }); }
  var T = trs(); if (T.length !== D.rows.length) return;      // لا نعدّل إلا لو طابقت الصفوف تماماً
  function uc(tr){ return tr.querySelector('td.rs-unit'); }
  function rc(tr){ var u = uc(tr); return u ? u.nextElementSibling : null; }
  function ce(el, v){ if (v) { el.style.direction = 'ltr'; el.style.unicodeBidi = 'isolate'; } else { el.style.direction = ''; el.style.unicodeBidi = ''; } try { el.contentEditable = v ? 'plaintext-only' : 'false'; if (v && el.contentEditable !== 'plaintext-only') el.contentEditable = 'true'; } catch (e) {} if (!v) el.removeAttribute('contenteditable'); }
  function txt(el){ return (el.textContent || '').replace(/\s+/g, ' ').trim(); }
  function readTiers(cell){
    var ts = cell.querySelectorAll('.rs-a-tier'), out = [], i;
    if (ts.length) { for (i = 0; i < ts.length; i++) { var b = ts[i].querySelector('b'), s = ts[i].querySelector('span'); var v = s ? txt(s) : ''; if (v) out.push({label: b ? (txt(b) || null) : null, value: v}); } return out; }
    var h0 = cell.querySelector('[data-pe-host]');
    if (h0) { var t0 = txt(h0); return t0 ? [{label: null, value: t0}] : []; }
    var c = cell.cloneNode(true); Array.prototype.forEach.call(c.querySelectorAll('[data-pe-ui],.rs-a-sec'), function(x){ x.remove(); });
    var t = txt(c); return t ? [{label: null, value: t}] : [];
  }
  function addTier(cell){
    if (!cell.querySelector('.rs-a-tier')) {            // تحويل المدى الواحد إلى نسب متعددة
      var h1 = cell.querySelector('[data-pe-host]'), old = h1 ? txt(h1) : '';
      if (h1) h1.remove();
      cell.insertBefore(mk('', old), cell.firstChild);
    }
    var d = mk('', ''); var ui = cell.querySelector('[data-pe-ui]'); cell.insertBefore(d, ui || null);
    var l = d.querySelector('b'); if (l) l.focus();
  }
  function mk(l, v){ var d = document.createElement('div'); d.className = 'rs-a-tier'; d.innerHTML = '<b></b><span></span>'; d.firstChild.textContent = l; d.lastChild.textContent = v; if (on) { ce(d.firstChild, 1); ce(d.lastChild, 1); } return d; }
  function setEdit(v){
    on = v;
    T.forEach(function(tr){
      var u = uc(tr), r = rc(tr); if (!u || !r) return;
      ce(u, v); u.style.cssText = v ? 'outline:1.5px dashed #2563eb;outline-offset:-2px;background:#eff6ff;min-width:50px' : '';
      r.style.cssText = v ? 'outline:1.5px dashed #2563eb;outline-offset:-2px;background:#eff6ff;position:relative;padding-bottom:16px' : '';
      var ts = r.querySelectorAll('.rs-a-tier');
      if (ts.length) { Array.prototype.forEach.call(ts, function(t){ Array.prototype.forEach.call(t.children, function(c){ ce(c, v); }); }); ce(r, false); }
      else {
        var hh = r.querySelector('[data-pe-host]');
        if (v && !hh) {
          hh = document.createElement('span'); hh.setAttribute('data-pe-host', '1');
          var kids = Array.prototype.slice.call(r.childNodes).filter(function(n){ return !(n.nodeType === 1 && (n.classList.contains('rs-a-sec') || n.hasAttribute('data-pe-ui'))); });
          r.insertBefore(hh, r.firstChild); kids.forEach(function(k){ hh.appendChild(k); });
          if (!hh.children.length) hh.textContent = txt(hh);      // plaintext-only يعرض المسافات حرفيًا فنقصّها
        }
        if (hh) { ce(hh, v); hh.style.display = 'block'; hh.style.minHeight = '1em'; }
      }
      var ui = r.querySelector('[data-pe-ui]');
      if (v && !ui) { var b = document.createElement('button'); b.type = 'button'; b.setAttribute('data-pe-ui', '1'); b.contentEditable = 'false'; b.textContent = '＋ نسبة'; b.style.cssText = 'position:absolute;left:3px;bottom:2px;font:10px Tahoma;line-height:1.3;padding:0 5px;border:1px solid #2563eb;background:#fff;color:#2563eb;border-radius:4px;cursor:pointer'; b.onclick = function(e){ e.preventDefault(); e.stopPropagation(); addTier(r); }; r.appendChild(b); }
      if (!v && ui) ui.remove();
    });
    bar.style.display = v ? 'flex' : 'none'; fab.style.display = v ? 'none' : 'block';
  }
  function collect(){
    var rows = [];
    T.forEach(function(tr, i){
      var m = D.rows[i], u = uc(tr), r = rc(tr); if (!u || !r) return;
      var unit = txt(u), tiers = readTiers(r), o = {ot: m.ot, p: m.p}, ch = false;
      if (unit !== (m.unit || '')) { o.unit = unit; ch = true; }
      var norm = function(a){ return JSON.stringify((a || []).map(function(t){ return [t.label || '', t.value || '']; })); };
      if (norm(tiers) !== norm(m.tiers)) { o.tiers = tiers; ch = true; }
      if (ch) rows.push(o);
    });
    return rows;
  }
  function post(method, body){
    return fetch('/api/panel-edit/' + VID, {method: method, credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})}).then(function(r){ return r.json(); });
  }
  var css = document.createElement('style'); css.textContent = '@media print{.pe-ui{display:none !important}}.pe-ui button{font:13px Tahoma,Arial;border:1px solid #94a3b8;background:#f1f5f9;border-radius:6px;padding:4px 10px;cursor:pointer}.pe-ui button.pri{background:#1e3a8a;color:#fff;border-color:#1e3a8a}'; document.head.appendChild(css);
  fab = document.createElement('div'); fab.className = 'pe-ui'; fab.style.cssText = 'position:fixed;top:8px;left:170px;z-index:99997;direction:rtl';
  fab.innerHTML = '<button type="button" class="pri">✏️ تعديل المدى والوحدة</button>'; document.body.appendChild(fab);
  bar = document.createElement('div'); bar.className = 'pe-ui'; bar.style.cssText = 'display:none;position:fixed;top:0;left:0;right:0;z-index:99997;background:#1e3a8a;color:#fff;font:13px Tahoma,Arial;padding:8px 12px;gap:12px;align-items:center;direction:rtl;flex-wrap:wrap';
  bar.innerHTML = '<b style="background:#fff;color:#1e3a8a;padding:3px 10px;border-radius:5px">✏️ وضع التعديل</b><span>اضغط على الوحدة أو المدى الطبيعي وعدّله مباشرة</span>' +
    '<label><input type="checkbox" id="peAll"> طبّق على كل تقارير هذا الفحص (المرضى القادمين أيضاً)</label>' +
    '<button type="button" class="pri" id="peSave">💾 حفظ</button><button type="button" id="peReset">↺ إرجاع الأصلي</button><button type="button" id="peClose">إغلاق</button><span id="peMsg"></span>';
  document.body.appendChild(bar);
  fab.firstChild.onclick = function(){ setEdit(true); };
  bar.querySelector('#peClose').onclick = function(){ if (collect().length && !confirm('في تعديلات غير محفوظة. إغلاق بدون حفظ؟')) return; location.reload(); };
  bar.querySelector('#peSave').onclick = function(){
    var rows = collect(), m = bar.querySelector('#peMsg'); if (!rows.length) { m.textContent = 'لا يوجد تعديل.'; return; }
    m.textContent = 'جارِ الحفظ…';
    post('POST', {rows: rows, apply_all: bar.querySelector('#peAll').checked}).then(function(j){ if (j && j.ok) location.reload(); else m.textContent = (j && j.error) || 'تعذّر الحفظ'; }).catch(function(){ m.textContent = 'تعذّر الاتصال'; });
  };
  bar.querySelector('#peReset').onclick = function(){
    var all = bar.querySelector('#peAll').checked;
    if (!confirm(all ? 'إرجاع الوحدات والمدى الأصلي لهذا التقرير ولكل تقارير هذه الفحوصات؟' : 'إرجاع الوحدات والمدى الأصلي لهذا التقرير؟')) return;
    post('DELETE', {all_type: all}).then(function(j){ if (j && j.ok) location.reload(); });
  };
})();'''

_V263_COAG_UI = r"""<div class="pe-ui lis-coag-ui" style="direction:rtl">
<button type="button" id="cgOpen" class="cg-b cg-pri" style="position:fixed;top:8px;left:170px;z-index:99997">✏️ الوحدة والمدى الطبيعي</button>
<div id="cgBox" style="display:none;position:fixed;top:44px;left:12px;z-index:99998;width:560px;max-width:96vw;max-height:80vh;overflow:auto;background:#fff;border:1.5px solid #1e3a8a;border-radius:10px;box-shadow:0 8px 30px rgba(0,0,0,.25);padding:12px;font:13px Tahoma,Arial">
<div style="font-weight:700;color:#1e3a8a;margin-bottom:8px">اكتب الوحدة والمدى الطبيعي لكل تحليل ثم احفظ</div>
<table id="cgTbl" style="width:100%;border-collapse:collapse"></table>
<label style="display:block;margin:8px 0"><input type="checkbox" id="cgAll" checked> احفظها لكل تقارير هذا الفحص (المرضى القادمين أيضاً)</label>
<div style="display:flex;gap:8px;align-items:center"><button type="button" class="cg-b cg-pri" id="cgSave">💾 حفظ</button><button type="button" class="cg-b" id="cgReset">↺ إرجاع الأصلي</button><button type="button" class="cg-b" id="cgClose">إغلاق</button><span id="cgMsg"></span></div>
</div>
<style>@media print{.pe-ui{display:none !important}}.cg-b{font:13px Tahoma,Arial;border:1px solid #94a3b8;background:#f1f5f9;border-radius:6px;padding:4px 10px;cursor:pointer}.cg-pri{background:#1e40af;color:#fff;border-color:#1e40af}#cgTbl td,#cgTbl th{padding:4px;border-bottom:1px solid #e2e8f0;text-align:right}#cgTbl input{width:100%;box-sizing:border-box;direction:ltr;font:13px Arial;padding:4px;border:1px solid #94a3b8;border-radius:4px}</style>
<script>(function(){var D=__CG_DATA__,$=function(i){return document.getElementById(i)};
var t=$('cgTbl');t.innerHTML='<tr><th>التحليل</th><th style="width:90px">الوحدة</th><th>المدى الطبيعي</th></tr>';
D.rows.forEach(function(r,i){var tr=document.createElement('tr');tr.innerHTML='<td></td><td><input data-k="u"></td><td><input data-k="r"></td>';
tr.children[0].textContent=r.p;tr.querySelector('[data-k=u]').value=r.unit||'';tr.querySelector('[data-k=r]').value=r.range||'';t.appendChild(tr)});
$('cgOpen').onclick=function(){$('cgBox').style.display='block'};$('cgClose').onclick=function(){$('cgBox').style.display='none'};
function post(m,b){return fetch('/api/panel-edit/'+D.visit,{method:m,credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify(b||{})}).then(function(r){return r.json()})}
$('cgSave').onclick=function(){var rows=[];Array.prototype.forEach.call(t.querySelectorAll('tr'),function(tr,i){if(!i)return;var m=D.rows[i-1],u=tr.querySelector('[data-k=u]').value.trim(),g=tr.querySelector('[data-k=r]').value.trim();
var o={ot:m.ot,p:m.p};var ch=false;if(u!==(m.unit||'')){o.unit=u;ch=true}if(g!==(m.range||'')){o.tiers=g?[{label:null,value:g}]:[];ch=true}if(ch)rows.push(o)});
if(!rows.length){$('cgMsg').textContent='لا تغيير';return}
$('cgMsg').textContent='...';post('POST',{rows:rows,apply_all:$('cgAll').checked}).then(function(j){if(j.ok){location.reload()}else{$('cgMsg').textContent=j.error||'تعذّر الحفظ'}}).catch(function(){$('cgMsg').textContent='تعذّر الاتصال'})};
$('cgReset').onclick=function(){if(!confirm('إرجاع الوحدة والمدى الأصليين؟'))return;post('DELETE',{all_type:$('cgAll').checked}).then(function(){location.reload()})};
})();</script></div>"""

_V242_ENGINE_JS = r'''/* v242: محرك تعديل التقرير داخل الصفحة — يعمل على أي قالب: الأحجام + الخط + إعادة تسمية/حذف/وحدة/إضافة باراميتر. أي خطأ = يطبع التقرير كما هو. */
(function () {
  var SC = document.currentScript;
  if (SC && SC.getAttribute('data-done')) return;
  if (SC) SC.setAttribute('data-done', '1');
  var D = __V242_DATA__;
  var SCOPE = (SC && SC.parentElement) || document.body;
  var ROOT = SCOPE.querySelector('#rptResults');
  if (!ROOT) return;
  var NC = /[^a-z0-9؀-ۿ%]/g;
  function norm(s) { return String(s == null ? '' : s).replace(/[ ‎‏\s]+/g, ' ').replace(/\s*:\s*$/, '').trim().toLowerCase(); }
  function skipEl(el) { return !el || !!(el.closest && el.closest('script,style,button,select,textarea,.no-print,.rs-t,.rs-np,.edit-pencil,.rtw-ui')); }
  function textNodes() {
    var out = [], w = document.createTreeWalker(ROOT, NodeFilter.SHOW_TEXT, null), n;
    while ((n = w.nextNode())) { if (n.nodeValue && n.nodeValue.trim() && !skipEl(n.parentElement)) out.push(n); }
    return out;
  }
  function cands(p) {
    var c = [], add = function (x) { x = norm(x); if (x && c.indexOf(x) < 0) c.push(x); };
    [p.l, p.n].forEach(function (x) { if (!x) return; add(x); add(x + 's'); if (/s$/i.test(x)) add(String(x).slice(0, -1)); });
    return c;
  }
  var ALLC = {};
  (D.params || []).forEach(function (p) { cands(p).forEach(function (x) { ALLC[x] = 1; }); });
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function unitHtml(u) { return esc(u).replace(/\^(\d+)/g, '<sup>$1</sup>'); }

  /* موقع صف الباراميتر: {tn, el, row, cells, li (خلية الاسم), vi (النتيجة), ui (الوحدة), multi (الصف فيه باراميتر آخر بجنبه)} */
  function locate(p, nodes) {
    var cs = cands(p); if (!cs.length) return null;
    var tn = null, i;
    for (i = 0; i < nodes.length; i++) { if (cs.indexOf(norm(nodes[i].nodeValue)) >= 0) { tn = nodes[i]; break; } }
    if (!tn) return null;
    var el = tn.parentElement, row = el.closest('tr'), cells, lc = el, li = -1;
    if (row && ROOT.contains(row)) {
      cells = Array.prototype.filter.call(row.children, function (c) { return /^(TD|TH)$/.test(c.tagName); });
      cells.forEach(function (c, k) { if (li < 0 && c.contains(el)) li = k; });
    } else {
      row = el.parentElement;
      while (row && row !== ROOT && row.children.length < 2) { row = row.parentElement; }
      if (!row || row === ROOT || row.children.length > 8 || row.textContent.length > 300) {
        return { tn: tn, el: el, row: null, cells: [el], li: 0, vi: -1, ui: -1, multi: false };
      }
      lc = el; while (lc.parentElement && lc.parentElement !== row) lc = lc.parentElement;
      cells = Array.prototype.slice.call(row.children); li = cells.indexOf(lc);
    }
    if (li < 0) return { tn: tn, el: el, row: null, cells: [el], li: 0, vi: -1, ui: -1, multi: false };
    var vi = -1, ui = -1, v = norm(p.v == null ? '' : p.v), un = norm(p.u).replace(NC, ''), k;
    for (k = li + 1; k < cells.length; k++) {
      var t = norm(cells[k].textContent);
      if (k > li + 1 && t && ALLC[t]) break;            /* وصلنا لاسم باراميتر آخر */
      if (v && t === v) { vi = k; break; }
    }
    if (vi < 0 && li + 1 < cells.length && !ALLC[norm(cells[li + 1].textContent)]) vi = li + 1;
    if (vi >= 0) {
      for (k = vi + 1; k < Math.min(cells.length, vi + 3); k++) {
        var tt = norm(cells[k].textContent);
        if (ALLC[tt]) break;
        if (un && tt.replace(NC, '') === un) { ui = k; break; }
        if (!un && k === vi + 1 && tt === '') { ui = k; break; }
      }
    }
    var multi = false, hi = Math.max(li, vi, ui), lcell = cells[li];
    cells.forEach(function (c, j) {
      var t = norm(c.textContent);
      if (j >= li && j <= hi) return;
      if (ALLC[t]) multi = true;
      /* خلية اسم ثانية بنفس الصنف تلي مجموعة الأولى مباشرة (مثل Blood film: اسم|نتيجة|وحدة|اسم|نتيجة|وحدة) */
      else if (j === hi + 1 && lcell.className && c.className === lcell.className && c.tagName === lcell.tagName && cells.length - j >= 2) multi = true;
    });
    return { tn: tn, el: el, row: row, cells: cells, li: li, vi: vi, ui: ui, multi: multi };
  }

  function setSize(el, px) {
    el.style.setProperty('font-size', px + 'px', 'important');
    Array.prototype.forEach.call(el.querySelectorAll('*'), function (c) {
      if (/^(SUP|SUB|BUTTON|SCRIPT|STYLE|SVG|PATH|IMG|INPUT)$/i.test(c.tagName) || skipEl(c)) return;
      /* v292: حجم اختاره المستخدم داخل نص التقرير (تحديد حرف/مسافة/كلمة وتكبيرها مثل الوورد) لا يُمسح بالحجم العام */
      if (c.closest && c.closest('.rich-note') && c.style.getPropertyValue('font-size') && c.style.getPropertyPriority('font-size') !== 'important') return;
      /* v294: <b>/<i>/<u> داخل نص مكبّر (أو مصغّر) يرث حجم أبيه ولا يُرجَّع للحجم العام */
      if (c.closest && c.closest('.rich-note')) { var _a = c.parentElement, _sk = false; while (_a && _a !== el) { if (_a.style && _a.style.getPropertyValue('font-size') && _a.style.getPropertyPriority('font-size') !== 'important') { _sk = true; break; } _a = _a.parentElement; } if (_sk) return; }
      c.style.setProperty('font-size', px + 'px', 'important');
    });
  }
  function fam(f) { return (f === 'Cambria' || f === 'Times New Roman') ? '"' + f + '", "Times New Roman", serif' : '"' + f + '", Arial, sans-serif'; }
  function pOf(name) { var r = null; (D.params || []).forEach(function (q) { if (q.n === name) r = q; }); return r; }

  function run() {
    var F = D.fmt || {}, DF = D.def || {};
    var nodes = textNodes(), loc = {}, order = [];
    (D.params || []).forEach(function (p) { var L = locate(p, nodes); if (L) { loc[p.n] = L; order.push(p.n); } });

    /* 1) تعديلات الصفوف: وحدة / إعادة تسمية / حذف */
    var R = D.rows || {};
    Object.keys(R).forEach(function (name) {
      var e = R[name], L = loc[name]; if (!L) return;
      if (e.u !== undefined && e.u !== null) {
        if (L.ui >= 0) { L.cells[L.ui].innerHTML = unitHtml(e.u); }
        else if (L.vi >= 0) {
          var vc = L.cells[L.vi], old = vc.querySelector('.v242u'); if (old) old.remove();
          if (e.u !== '') { var sp = document.createElement('span'); sp.className = 'v242u'; sp.style.marginInlineStart = '6px'; sp.innerHTML = unitHtml(e.u); vc.appendChild(sp); }
        }
      }
      if (e.l) { var m = /(\s*:\s*)$/.exec(L.tn.nodeValue); L.tn.nodeValue = e.l + (m ? ' :' : ''); }
      if (e.h) {
        if (L.multi) {
          for (var j = L.li; j <= Math.max(L.li, L.vi, L.ui); j++) { if (L.cells[j]) L.cells[j].innerHTML = ''; }
        } else if (L.row) { L.row.style.setProperty('display', 'none', 'important'); }
        else { L.cells[0].style.setProperty('display', 'none', 'important'); }
        L.hidden = true;
      }
    });

    /* 2) وسوم الأحجام للأسماء/النتائج/الوحدات (قبل نسخ الصفوف المضافة حتى ترث الوسوم) */
    order.forEach(function (n) {
      var L = loc[n]; if (L.hidden) return;
      if (L.cells[L.li]) L.cells[L.li].setAttribute('data-v242k', 'name');
      if (L.vi >= 0) L.cells[L.vi].setAttribute('data-v242k', 'val');
      if (L.ui >= 0) L.cells[L.ui].setAttribute('data-v242k', 'unit');
    });

    /* 3) باراميترات مضافة: ننسخ صف باراميتر موجود ونستبدل نصوصه */
    (D.extra || []).forEach(function (x) {
      if (!x || !x.l) return;
      var an = (x.a && loc[x.a] && !loc[x.a].hidden && loc[x.a].row) ? x.a : null, i;
      if (!an) {   /* آخر باراميتر ظاهر بترتيب الصفحة */
        var best = null;
        order.forEach(function (n) { var Q = loc[n]; if (!Q || Q.hidden || !Q.row || Q.vi < 0) return; if (!best || (loc[best].tn.compareDocumentPosition(Q.tn) & 4)) best = n; });
        an = best;
      }
      var L = an ? loc[an] : null;
      if (L) {
        var cl = L.row.cloneNode(true);
        cl.removeAttribute('id'); cl.style.removeProperty('display'); cl.setAttribute('data-v242x', '1');
        Array.prototype.forEach.call(cl.querySelectorAll('[id]'), function (e) { e.removeAttribute('id'); });
        Array.prototype.forEach.call(cl.querySelectorAll('button,.no-print,.rs-t,.edit-pencil'), function (e) { e.remove(); });
        var cc = L.row.tagName === 'TR' ? Array.prototype.filter.call(cl.children, function (c) { return /^(TD|TH)$/.test(c.tagName); }) : Array.prototype.slice.call(cl.children);
        cc.forEach(function (c, j) {
          if (j === L.li) c.innerHTML = esc(x.l) + (/:\s*$/.test(L.tn.nodeValue) ? ' :' : '');
          else if (j === L.vi) c.innerHTML = esc(x.v || '');
          else if (j === L.ui) c.innerHTML = unitHtml(x.u || '');
          else c.innerHTML = '';
        });
        if (L.ui < 0 && x.u && L.vi >= 0 && cc[L.vi]) {   /* الصف المنسوخ بلا خلية وحدة: نضيفها بجانب النتيجة */
          var us = document.createElement('span'); us.className = 'v242u'; us.style.marginInlineStart = '6px'; us.innerHTML = unitHtml(x.u); cc[L.vi].appendChild(us);
        }
        L.row.parentNode.insertBefore(cl, L.row.nextSibling);
        L.row = cl;   /* الإضافة التالية بنفس الموضع تأتي بعدها */
      } else {
        var d = document.createElement('div');
        d.setAttribute('data-v242x', '1');
        d.style.cssText = 'display:flex;gap:24px;padding:4px 8px;direction:ltr;align-items:baseline';
        d.innerHTML = '<b data-v242k="name" style="min-width:30%">' + esc(x.l) + ' :</b><span data-v242k="val" style="min-width:15%;text-align:center">' + esc(x.v || '') + '</span><span data-v242k="unit">' + unitHtml(x.u || '') + '</span>';
        ROOT.appendChild(d);
      }
    });

    /* 4) الأحجام: الافتراضي يسري على الأسماء/النتائج/الوحدات بكل قالب، وعلى العناوين والنصوص بقوالب معروفة؛ المحدَّد صراحةً يسري أوسع */
    var NARROW = {
      sec: 'table.bf-box td.sec, .lt-title, .lt-cbc .sec-t',
      txt: 'table.bf-box td[colspan="5"], table.bf-box tr.concl td:not(.cap), .box-field',
      ttl: '.report-heading, .report-title', hdr: 'table th, table thead td',
      name: 'table.bf-box td.l, table.bf-box td.cap', val: 'table.bf-box td.v', unit: 'table.bf-box td.u'
    };
    var BROAD = {
      sec: ', h1, h2, h3, h4, h5, h6, td.sec, th.sec, .sec, [class*="section-title"], [class*="group-title"]',
      txt: ', .rich-note, [class*="rich"], .conclusion'
    };
    ['name', 'val', 'unit', 'sec', 'txt', 'ttl', 'hdr'].forEach(function (k) {
      var px = F[k] ? Math.round(F[k] * (D.k || 1)) : DF[k]; if (!px) return;   /* v471: الرقم المكتوب = pt إذا الخيار شغال */
      var sel = NARROW[k] + (F[k] ? (BROAD[k] || '') : '');
      if (k === 'name' || k === 'val' || k === 'unit') sel = '[data-v242k="' + k + '"], ' + sel;
      Array.prototype.forEach.call(ROOT.querySelectorAll(sel), function (el) {
        if (!el.closest('.no-print,.rs-np')) setSize(el, px);
      });
    });
    /* Conclusion بنفس خط وسماكة RBC/WBC/Platelet (بدون تغميق إضافي) */
    Array.prototype.forEach.call(ROOT.querySelectorAll('table.bf-box tr.concl td:not(.cap), table.bf-box tr.concl td:not(.cap) *:not(b):not(strong):not(.conclusion-marker)'), function (el) {
      el.style.setProperty('font-weight', '400', 'important');
    });
    var font = F.font || DF.font;
    if (font) {
      var ff = fam(font);
      ROOT.style.setProperty('font-family', ff, 'important');
      Array.prototype.forEach.call(ROOT.querySelectorAll('*'), function (el) {
        if (/^(BUTTON|INPUT|SELECT|TEXTAREA|SVG|PATH|SCRIPT|STYLE|IMG)$/i.test(el.tagName) || skipEl(el)) return;
        el.style.setProperty('font-family', ff, 'important');
      });
    }
  }
  try { run(); } catch (e) { if (window.console) console.warn('v242 engine', e); }
})();
'''

_V234_EDIT_JS = r"""
<script id="lis-v234-edit">(function(){
if(window.__v234)return;window.__v234=1;
var OT=__OT__;
var st=document.createElement('style');st.textContent='@media print{#v234Btn,#v234Cm,#v234Ov{display:none!important}}#v234Cm{position:fixed;top:84px;left:8px;z-index:99990;color:#fff;border:0;border-radius:9px;padding:8px 14px;font:700 13px Tahoma,Arial;cursor:pointer;box-shadow:0 3px 12px rgba(0,0,0,.3)}#v234Ov textarea{width:100%;box-sizing:border-box;padding:6px 8px;border:1px solid #cbd5e1;border-radius:7px;font:14px Tahoma,Arial;min-height:96px;resize:vertical;white-space:pre-wrap}#v234Ov textarea.ed{background:#fffbe6;border-color:#f59e0b}#v234Ov .g .full{grid-column:1/-1}#v234Btn{position:fixed;top:46px;left:8px;z-index:99990;background:#0f766e;color:#fff;border:0;border-radius:9px;padding:8px 14px;font:700 13px Tahoma,Arial;cursor:pointer;box-shadow:0 3px 12px rgba(0,0,0,.3)}#v234Ov{position:fixed;inset:0;z-index:99995;background:rgba(15,23,42,.6);display:flex;align-items:center;justify-content:center;padding:14px;direction:rtl;font:14px Tahoma,Arial}#v234Ov .bx{background:#fff;border-radius:12px;width:min(760px,100%);max-height:94vh;display:flex;flex-direction:column;overflow:hidden}#v234Ov .hd{background:#0f172a;color:#fff;padding:10px 14px;font-weight:700;display:flex;justify-content:space-between}#v234Ov .bd{padding:12px 14px;overflow:auto}#v234Ov label{display:block;font-size:12px;color:#475569;margin:6px 0 2px}#v234Ov input,#v234Ov select{width:100%;box-sizing:border-box;padding:6px 8px;border:1px solid #cbd5e1;border-radius:7px;font:14px Tahoma,Arial}#v234Ov .g{display:grid;grid-template-columns:1fr 1fr;gap:8px 12px}#v234Ov .ed{background:#fffbe6;border-color:#f59e0b}#v234Ov h4{margin:14px 0 4px;color:#0f766e}#v234Ov .ft{padding:10px 14px;border-top:1px solid #e2e8f0;display:flex;gap:8px;justify-content:flex-start}#v234Ov button{border:0;border-radius:8px;padding:8px 16px;font:700 13px Tahoma,Arial;cursor:pointer}';
st.textContent+='#v234Ov .pr{border-bottom:1px dashed #e2e8f0;padding:4px 0}#v234Ov .g4{display:grid;grid-template-columns:1.3fr 1.1fr .7fr auto;gap:4px 8px;align-items:end}#v234Ov .g4 label{margin:2px 0}#v234Ov .dl{display:flex!important;gap:4px;align-items:center;font-size:13px;color:#991b1b;white-space:nowrap;padding-bottom:6px}#v234Ov .dl input{width:auto}#v234Ov .pr.gone{opacity:.45;background:#fef2f2}#v234Ov .pex{display:grid;grid-template-columns:1.2fr 1fr .6fr 1fr auto;gap:6px;align-items:end;margin-bottom:6px;background:#f0fdf4;padding:6px;border-radius:8px}#v234Ov .pex button{padding:6px 10px}#v234Ov input.ed{background:#fffbe6;border-color:#f59e0b}';
document.head.appendChild(st);
var b=document.createElement('button');b.id='v234Btn';b.type='button';b.textContent='✏️ تعديل بيانات التقرير';document.body.appendChild(b);
fetch('/api/report-edit/'+OT,{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){if(true)return;
var c=document.createElement('button');c.id='v234Cm';c.type='button';var sh=!!d.show_comment;
function paint(){c.textContent=sh?'💬 التعليق ظاهر — اضغط لإخفائه':'💬 التعليق مخفي — اضغط لإظهاره';c.style.background=sh?'#b45309':'#475569'}
paint();c.onclick=function(){c.disabled=true;fetch('/api/report-edit/'+OT+'/comment',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({show:!sh})}).then(function(r){return r.json()}).then(function(j){if(j.ok)reload();else{c.disabled=false;alert(j.error||'تعذّر الحفظ')}}).catch(function(e){c.disabled=false;alert('تعذّر الحفظ: '+((e&&e.message)||''))})};
document.body.appendChild(c)}).catch(function(){});
var LBL={patient_name:'اسم المريض',patient_name_en:'الاسم بالإنكليزي',age:'العمر (مثل 7 Years)',sex:'الجنس',sample_no:'رقم العينة',patient_id:'رقم المريض',visit_date:'تاريخ العينة',sample_time:'وقت العينة',referring_doctor_name:'الطبيب المُحيل'};
function esc(x){return String(x==null?'':x).replace(/[&<>"]/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}
function reload(){var u=new URL(location.href);u.searchParams.delete('auto');u.searchParams.delete('topdf');u.searchParams.set('_ts',Date.now());location.replace(u.toString())}
b.onclick=function(){fetch('/api/report-edit/'+OT,{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
if(!d.ok){alert(d.error||'تعذّر');return}
var h='<div class="hd"><span>✏️ تعديل التقرير — '+esc(d.test_name)+'</span><span id="v234x" style="cursor:pointer">✕</span></div><div class="bd"><div style="font-size:12px;color:#64748b">التعديل يخص هذا التقرير المطبوع فقط (لا يغيّر النتيجة المخزّنة ولا باقي المرضى) ويُطبَّق على المعاينة والـPDF المؤرشف.</div><h4>بيانات المريض</h4><div class="g">';
Object.keys(LBL).forEach(function(k){h+='<div><label>'+LBL[k]+'</label><input dir="auto" data-f="'+k+'" class="'+(d.edited[k]?'ed':'')+'" value="'+esc(d.fields[k])+'"></div>'});
h+='</div><h4>النتائج والباراميترات</h4><div style="font-size:12px;color:#64748b">لكل باراميتر: غيّر الاسم أو النتيجة أو الوحدة (امسح الوحدة لحذفها، أو اكتب وحدة لباراميتر ما عنده)، أو علّم «حذف» لإخفائه من الطباعة.</div>';
d.params.forEach(function(p){var ml=(p.name==='Comment'||String(p.value).indexOf('\n')>=0||String(p.value).length>60);var rw=p.row||{};var ln=(rw.l||p.label||p.name),un=(rw.u!==undefined?rw.u:p.unit);
h+='<div class="pr'+(rw.h?' gone':'')+'" data-n="'+esc(p.name)+'" data-ol="'+esc(p.label||p.name)+'"><div class="g4"><div><label>الاسم'+(p.name==='Comment'?' — كل تعليق بسطر. امسح النص كله لحذفه':'')+'</label><input dir="auto" data-rl class="'+(ln!==(p.label||p.name)?'ed':'')+'" value="'+esc(ln)+'"></div>';
if(ml){h+='<div></div>'}else{h+='<div><label>النتيجة</label><input dir="auto" data-p="'+esc(p.name)+'" class="'+(p.edited?'ed':'')+'" value="'+esc(p.value)+'"></div>'}
h+='<div><label>الوحدة</label><input dir="auto" data-ru class="'+(un!==p.unit?'ed':'')+'" value="'+esc(un)+'"></div><div><label class="dl"><input type="checkbox" data-rh'+(rw.h?' checked':'')+'> حذف</label></div></div>';
if(ml){h+='<textarea dir="auto" data-p="'+esc(p.name)+'" class="'+(p.edited?'ed':'')+'">'+esc(p.value)+'</textarea>'}
h+='</div>'});
h+='<h4>➕ باراميترات مضافة لهذا التقرير</h4><div id="v242ex"></div><button type="button" id="v242add" style="background:#dcfce7;color:#166534;border:1px solid #16a34a">➕ إضافة باراميتر</button><div class="g" style="margin-top:8px">';
var hasC=false;
if(hasC){h+='<div class="full" style="margin-top:6px"><label style="display:flex;gap:8px;align-items:center;font-size:13px;color:#0f172a"><input type="checkbox" id="v234sc" style="width:auto"'+(d.show_comment?' checked':'')+'> إظهار حقل Comment في هذا التقرير المطبوع (الافتراضي: مخفي)</label></div>'}
h+='<div class="full" style="margin-top:6px"><label style="display:flex;gap:8px;align-items:center;font-size:13px;color:#0f172a"><input type="checkbox" id="v241rl" style="width:auto"'+(d.show_ref_lab?' checked':'')+'> إظهار اسم المختبر المرسل بحقل Referred from (الافتراضي: يظهر)</label></div>';
var FM=d.fmt||{};var FL=[['name','حجم أسماء الباراميترات'],['val','حجم النتائج'],['unit','حجم الوحدات'],['sec','حجم عناوين الأقسام'],['txt','حجم نصوص الوصف/Conclusion'],['ttl','حجم عنوان التقرير (مثل Complete Blood Count)'],['hdr','حجم عناوين الأعمدة (Investigation / Result / Unit / Reference Range)']];
h+='</div><h4>\uD83D\uDD20 الأحجام ونوع الخط (لهذا التقرير فقط — اتركها فارغة للافتراضي)</h4><div class="g">';
var DEF=d.def_fmt||{};FL.forEach(function(x){h+='<div><label>'+x[1]+' <span style="color:#94a3b8">(الافتراضي '+(DEF[x[0]]||'')+')</span></label><input type="number" min="6" max="40" data-fm="'+x[0]+'" placeholder="'+(DEF[x[0]]||'')+'" value="'+(FM[x[0]]||'')+'"></div>'});
h+='<div><label>نوع الخط</label><select data-fm="font"><option value="">الافتراضي (Cambria)</option>'+['Cambria','Arial','Tahoma','Times New Roman','Calibri','Segoe UI'].map(function(f){return '<option'+(FM.font===f?' selected':'')+'>'+f+'</option>'}).join('')+'</select></div>';
h+='<div class="full" style="margin-top:6px;background:#eff6ff;border:1px solid #93c5fd;border-radius:8px;padding:8px"><label style="display:flex;gap:8px;align-items:center;font-size:13px;color:#0f172a;margin:0"><input type="checkbox" id="v242sc" style="width:auto"><span>طبّق الأحجام والخط وتعديلات الأسماء والوحدات والحذف على <b>كل التقارير من هذا النوع</b> (النتائج والباراميترات المضافة تبقى لهذا التقرير فقط)</span></label>'+(d.type_has?'<div style="margin-top:6px;font-size:12px;color:#1e40af">✓ هذا النوع له إعدادات محفوظة تُطبَّق على كل تقاريره. <button type="button" id="v242tc" style="background:#fee2e2;color:#991b1b;border:1px solid #fca5a5;border-radius:8px;padding:4px 8px;cursor:pointer">مسح إعدادات النوع</button> <span id="v242tcm"></span></div>':'')+'</div>';
h+='<div class="full"><button type="button" id="v241rt" style="background:#fef3c7;color:#92400e;border:1px solid #f59e0b;border-radius:8px;padding:6px 10px;cursor:pointer">🧹 مسح تعديلات «🔠 تعديل الأحجام» المحفوظة لهذا النوع من التقارير</button> <span id="v241rtm" style="font-size:12px;color:#475569"></span></div>';
h+='</div><h4>\uD83C\uDFA8 ستايل التقرير (يسري على كل التقارير)</h4><div class="g"><div><label>ستايل الترويسة</label><select id="v234hs"><option value="default">الحالي</option><option value="h1">H1</option><option value="h2">H2</option><option value="h3">H3</option><option value="h4">H4</option><option value="h5">H5 (مختبر أمراض الدم)</option></select></div><div><label>أسلوب جدول النتائج</label><select id="v234rs"></select></div></div></div><div class="ft"><button id="v234s" style="background:#0f766e;color:#fff">💾 حفظ وتحديث التقرير</button><button id="v234r" style="background:#fee2e2;color:#991b1b">إرجاع الأصل</button><button id="v234c" style="background:#e2e8f0">إلغاء</button></div>';
var ov=document.createElement('div');ov.id='v234Ov';ov.innerHTML='<div class="bx">'+h+'</div>';document.body.appendChild(ov);
fetch('/api/report-header-style',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(z){if(!z.ok)return;var a=ov.querySelector('#v234hs'),c=ov.querySelector('#v234rs');a.value=z.style||'default';c.innerHTML=(z.result_styles||[]).map(function(x){return '<option value="'+x+'">'+x+'</option>'}).join('');c.value=z.result_style;ov.__st={h:a.value,r:c.value}}).catch(function(){});
function close(){ov.remove()}
var exBox=ov.querySelector('#v242ex'),pnames=d.params.map(function(p){return p.name});
function addEx(x){x=x||{};var w=document.createElement('div');w.className='pex';var opt='<option value="">بعد آخر باراميتر</option>'+pnames.map(function(n){return '<option value="'+esc(n)+'"'+(x.a===n?' selected':'')+'>بعد: '+esc(n)+'</option>'}).join('');
w.innerHTML='<div><label>الاسم</label><input dir="auto" data-el value="'+esc(x.l||'')+'"></div><div><label>النتيجة</label><input dir="auto" data-ev value="'+esc(x.v||'')+'"></div><div><label>الوحدة</label><input dir="auto" data-eu value="'+esc(x.u||'')+'"></div><div><label>الموضع</label><select data-ea>'+opt+'</select></div><div><button type="button" style="background:#fee2e2;color:#991b1b" data-ex-del>✕</button></div>';
w.querySelector('[data-ex-del]').onclick=function(){w.remove()};exBox.appendChild(w)}
(d.extra||[]).forEach(addEx);
ov.querySelector('#v242add').onclick=function(){addEx({})};
ov.querySelectorAll('[data-rh]').forEach(function(c){c.onchange=function(){c.closest('.pr').classList.toggle('gone',c.checked)}});
var tcb=ov.querySelector('#v242tc');if(tcb)tcb.onclick=function(){var m=ov.querySelector('#v242tcm');if(!confirm('مسح الأحجام والخط وتعديلات الأسماء/الوحدات/الحذف المطبّقة على كل تقارير هذا النوع؟'))return;fetch('/api/report-edit/'+OT+'/type',{method:'DELETE',credentials:'same-origin'}).then(function(r){return r.json()}).then(function(j){if(j.ok)reload();else m.textContent=j.error||'تعذّر'}).catch(function(){m.textContent='تعذّر الاتصال'})};
ov.querySelector('#v234x').onclick=close;ov.querySelector('#v234c').onclick=close;
ov.querySelector('#v241rt').onclick=function(){var m=ov.querySelector('#v241rtm');if(!confirm('مسح كل تعديلات «تعديل الأحجام» المحفوظة لهذا النوع من التقارير (تسري على كل المرضى)؟'))return;fetch('/api/report-tweaks',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({key:d.test_name,rules:{}})}).then(function(r){return r.json()}).then(function(j){m.textContent=j.ok?'✓ تم المسح — اضغط «حفظ وتحديث التقرير» أو أعد تحميل الصفحة':(j.error||'تعذّر')}).catch(function(){m.textContent='تعذّر الاتصال'})};
ov.querySelector('#v234r').onclick=function(){if(!confirm('إرجاع كل بيانات ونتائج هذا التقرير للأصل؟'))return;fetch('/api/report-edit/'+OT,{method:'DELETE',credentials:'same-origin'}).then(function(){reload()})};
ov.querySelector('#v234s').onclick=function(){var o={values:{}};ov.querySelectorAll('[data-f]').forEach(function(i){o[i.dataset.f]=i.value});ov.querySelectorAll('[data-p]').forEach(function(i){o.values[i.dataset.p]=i.value});var scb=ov.querySelector('#v234sc');if(scb)o.show_comment=!!scb.checked;var rl=ov.querySelector('#v241rl');if(rl)o.show_ref_lab=!!rl.checked;var fm={};ov.querySelectorAll('[data-fm]').forEach(function(i){if(i.value!=='')fm[i.dataset.fm]=i.value});o.fmt=fm;var rws={};ov.querySelectorAll('.pr').forEach(function(r){rws[r.dataset.n]={l:r.querySelector('[data-rl]').value,u:r.querySelector('[data-ru]').value,h:r.querySelector('[data-rh]').checked}});o.rows=rws;var exl=[];ov.querySelectorAll('.pex').forEach(function(r){var l=r.querySelector('[data-el]').value.trim();if(l)exl.push({l:l,v:r.querySelector('[data-ev]').value,u:r.querySelector('[data-eu]').value,a:r.querySelector('[data-ea]').value})});o.extra=exl;var sct=ov.querySelector('#v242sc');o.scope_type=!!(sct&&sct.checked);
var hs=ov.querySelector('#v234hs'),rs=ov.querySelector('#v234rs'),P=Promise.resolve();if(ov.__st&&(hs.value!==ov.__st.h||rs.value!==ov.__st.r)){P=fetch('/api/report-header-style',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({style:hs.value,result_style:rs.value})})}
P.then(function(){return fetch('/api/report-edit/'+OT,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify(o)})}).then(function(r){return r.text().then(function(t){var j;try{j=JSON.parse(t)}catch(e){throw new Error('رد غير متوقع من البرنامج (HTTP '+r.status+')')}return j})}).then(function(j){if(j.ok)reload();else alert(j.error||'تعذّر الحفظ')}).catch(function(e){alert('تعذّر الحفظ: '+((e&&e.message)||'لا يوجد اتصال بالبرنامج — تأكد أن البرنامج يعمل ثم أعد المحاولة'))})}
})};
})();</script>
"""

_V246_NO_TABLE_LINE = r'''<script id="v247-noline">(function () {
  try {
    var RES = document.querySelectorAll('[id=rptResults]'); if (!RES.length) RES = [document.body];
    function px(v) { v = parseFloat(v); return isNaN(v) ? 0 : v; }
    function dark(c) {
      var m = /rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?/.exec(c || ''); if (!m) return false;
      if (m[4] !== undefined && +m[4] === 0) return false; return (+m[1] + +m[2] + +m[3]) / 3 < 120;
    }
    function thick(cs, side) {
      var st = cs.getPropertyValue('border-' + side + '-style');
      return px(cs.getPropertyValue('border-' + side + '-width')) >= 1.5 && (st === 'solid' || st === 'double') && dark(cs.getPropertyValue('border-' + side + '-color'));
    }
    function kill(e, side) { e.style.setProperty('border-' + side, '0', 'important'); e.style.setProperty('box-shadow', 'none', 'important'); }
    function hasBorder(e, side) { return px(getComputedStyle(e).getPropertyValue('border-' + side + '-width')) >= 0.5 && getComputedStyle(e).getPropertyValue('border-' + side + '-style') !== 'none'; }
    function inLetterhead(e) { return !!e.closest('.lh,.letterhead,.doctors-row,.footer-address,.v187-foot,thead'); }
    function hideLine(n) {
      var cs = getComputedStyle(n), h = n.getBoundingClientRect().height;
      if (n.tagName === 'HR') { n.style.setProperty('display', 'none', 'important'); return true; }
      if (!(n.textContent || '').trim() && !n.querySelector('img,svg,canvas,input,table')) {
        if (h <= 8 && (dark(cs.backgroundColor) || thick(cs, 'top') || thick(cs, 'bottom'))) { n.style.setProperty('display', 'none', 'important'); return true; }
      }
      return false;
    }
    Array.prototype.forEach.call(RES, function (root) {
      Array.prototype.forEach.call(root.querySelectorAll('table'), function (t) {
        if (inLetterhead(t) || t.closest('.bf-box') || t.classList.contains('bf-box')) return;
        var rows = Array.prototype.filter.call(t.rows, function (r) { return r.getClientRects().length && (r.textContent || '').trim(); });
        if (rows.length < 3) return;
        var last = rows[rows.length - 1], cells = Array.prototype.slice.call(last.cells);
        /* جدول مؤطَّر بحدود لكل الخلايا = تصميم؛ نلمس فقط الجداول المفتوحة (آخر صف بلا حدود جانبية/علوية) */
        if (cells.some(function (c) { return hasBorder(c, 'top') && hasBorder(c, 'left'); })) return;
        var cands = [t, last].concat(cells);
        Array.prototype.forEach.call(t.querySelectorAll('tfoot,tfoot tr,tfoot td,tfoot th'), function (e) { cands.push(e); });
        var tbs = t.tBodies; if (tbs && tbs.length) cands.push(tbs[tbs.length - 1]);
        cands.forEach(function (e) { var cs = getComputedStyle(e); if (thick(cs, 'bottom')) kill(e, 'bottom'); if (e.matches('tfoot td,tfoot th,tfoot tr,tfoot') && thick(cs, 'top')) kill(e, 'top'); });
        /* ما يلي الجدول مباشرة: hr أو div رفيع أسود */
        var n = t.nextElementSibling, guard = 0;
        while (n && guard++ < 3) { if (!hideLine(n)) { if (!(n.textContent || '').trim()) { n = n.nextElementSibling; continue; } break; } n = n.nextElementSibling; }
        /* غلاف الجدول بحدّ سفلي سميك وهو آخر عنصر ظاهر */
        var p = t.parentElement, d = 0;
        while (p && p !== root && d++ < 3) {
          var le = p.lastElementChild; while (le && /^(SCRIPT|STYLE)$/.test(le.tagName)) le = le.previousElementSibling;
          if (le && (le === t || le.contains(t)) && thick(getComputedStyle(p), 'bottom')) kill(p, 'bottom');
          p = p.parentElement;
        }
      });
    });
  } catch (e) { }
})();
</script>'''   # v247: يعمل على أي جدول (كان v246 يطابق فقط ترويسة Investigation/Reference فلا يمسّ جدول CBC: Test/result/units)

_V86_ESR_PAGE = """<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><title>تنسيق سطر ESR</title>
<style>body{font:15px Tahoma,Arial,sans-serif;background:#EEF3F8;margin:0;padding:18px;color:#1E293B}
.card{background:#fff;border-radius:14px;padding:18px 22px;max-width:760px;margin:0 auto 16px;box-shadow:0 2px 10px rgba(0,0,0,.08)}
h2{margin:0 0 12px;color:#205072}label{display:block;margin:12px 0 4px;font-weight:700}
input[type=number],select{width:140px;padding:8px;border:1px solid #94A3B8;border-radius:8px;font-size:15px}
.row{display:flex;gap:26px;flex-wrap:wrap}small{color:#64748B;display:block;margin-top:2px}
button{background:#205072;color:#fff;border:0;border-radius:9px;padding:10px 22px;font:700 15px Tahoma;cursor:pointer;margin-top:16px}
.prev{border:1px dashed #94A3B8;padding:14px;border-radius:10px;background:#fff;direction:ltr}.ok{color:#15803D;font-weight:700}</style></head><body>
<div class="card"><h2>تنسيق سطر ESR (تحت جدول CBC)</h2>
<form method="post">
<div class="row">
<div><label>حجم الخط (px)</label><input type="number" name="esr_font" value="{{ c.esr_font }}" min="9" max="24"></div>
<div><label>موضع النتيجة من اليسار (%)</label><input type="number" name="esr_val_x" value="{{ c.esr_val_x }}" min="0" max="90"><small>كبّره = النتيجة تبتعد عن اسم ESR</small></div>
<div><label>المسافة بين النتيجة والوحدة (px)</label><input type="number" name="esr_unit_gap" value="{{ c.esr_unit_gap }}" min="0" max="80"></div>
</div><div class="row">
<div><label>مكان «Normal»</label><select name="esr_range_mode">
<option value="right" {{ 'selected' if c.esr_range_mode=='right' }}>بأقصى اليمين</option>
<option value="near" {{ 'selected' if c.esr_range_mode=='near' }}>قريب من النتيجة</option></select></div>
<div><label>بُعد «Normal» عن الوحدة (px) — للخيار «قريب»</label><input type="number" name="esr_range_gap" value="{{ c.esr_range_gap }}" min="0" max="400"></div>
<div><label>الفراغ فوق السطر (px)</label><input type="number" name="esr_top" value="{{ c.esr_top }}" min="0" max="60"></div>
<div><label>الخط العلوي</label><select name="esr_line"><option value="1" {{ 'selected' if c.esr_line }}>يظهر</option><option value="0" {{ 'selected' if not c.esr_line }}>بدون</option></select></div>
</div>
<button type="submit">💾 حفظ</button> {% if saved %}<span class="ok">✔ انحفظ — يطبّق على الطباعة والـPDF والواتساب</span>{% endif %}
</form></div>
<div class="card"><h2>معاينة</h2><div class="prev">{{ preview|safe }}</div></div></body></html>"""

_V86_LIVE_JS = r"""<script id="lis-v86-live">
(function(){
  var CFG = __CFG__;
  function norm(s){return (s||'').replace(/\s+/g,' ').trim();}
  function first(tr){var c=tr.querySelector('td,th');return c?norm(c.textContent):'';}
  function rowsIn(el){return Array.prototype.slice.call(el.querySelectorAll('tr'));}
  function inp(tr){return tr?tr.querySelector('input[name*="param_"]:not([type=hidden]):not([type=checkbox]):not([type=radio])'):null;}
  function findRow(scope,name){var r=rowsIn(scope);for(var i=0;i<r.length;i++){if(first(r[i])===name)return r[i];}return null;}
  function num(v){var x=parseFloat(String(v==null?'':v).replace(',','.'));return isFinite(x)?x:null;}
  function r1(x){return Math.round(x*10)/10;}
  function put(el,val){
    var s=String(val); if(el.value===s) return;
    el.value=s;
    el.dispatchEvent(new Event('input',{bubbles:true}));
    el.dispatchEvent(new Event('change',{bubbles:true}));
  }
  function cards(names){            /* أصغر حاوية فيها كل الصفوف المطلوبة (لكل بطاقة) */
    var out=[],seen=[];
    rowsIn(document).forEach(function(tr){
      if(first(tr)!==names[0]) return;
      var p=tr.parentElement;
      for(var i=0;i<14&&p;i++,p=p.parentElement){
        var rs=rowsIn(p).map(first), ok=names.every(function(n){return rs.indexOf(n)>=0;});
        if(ok){ if(seen.indexOf(p)<0){seen.push(p);out.push(p);} break; }
      }
    });
    return out;
  }
  function tint(el,on){ el.style.backgroundColor=on?'#ECFDF5':''; el.title=on?'محسوب تلقائيًا — اكتب قيمة لتغييره':''; }
  function hasAuto(el,computed){
    if(el.dataset.lisAuto!==undefined) return;
    var cur=num(el.value);
    el.dataset.lisAuto=(el.value===''||(computed!=null&&cur!=null&&Math.abs(cur-computed)<0.06))?'1':'0';
  }
  function cbcHct(){                 /* قيمة HCT الحية من بطاقة CBC بالصفحة */
    var cs=cards(['RBC','MCV','HCT']);
    for(var i=0;i<cs.length;i++){var e=inp(findRow(cs[i],'HCT')); if(e&&num(e.value)!=null&&num(e.value)>0) return num(e.value);}
    return null;
  }
  function calcHct(){
    cards(['RBC','MCV','HCT']).forEach(function(c){
      var rbc=inp(findRow(c,'RBC')), mcv=inp(findRow(c,'MCV')), h=inp(findRow(c,'HCT'));
      if(!rbc||!mcv||!h) return;
      var r=num(rbc.value), m=num(mcv.value), comp=(r>0&&m>0)?r1(r*m/10):null;
      hasAuto(h,comp);
      if(h.dataset.lisAuto==='1'){ if(comp!=null){ put(h,comp); tint(h,true);} }
      else tint(h,false);
    });
  }
  function calcCor(){
    cards(['Reticulocyte count','Corrected Retic count']).forEach(function(c){
      var rt=inp(findRow(c,'Reticulocyte count')), co=inp(findRow(c,'Corrected Retic count'));
      if(!rt||!co||co.disabled) return;
      var h=cbcHct();
      if(h==null && CFG.hct) h=CFG.hct;
      if(h==null){ var hr=inp(findRow(c,'HCT')); if(hr) h=num(hr.value); }
      var n=CFG.hctNormal, r=num(rt.value);
      var comp=(r!=null&&h&&n)?r1(r*(h/n)):null;
      hasAuto(co,comp);
      if(co.dataset.lisAuto==='1'){ if(comp!=null){ put(co,comp); tint(co,true);} else if(r==null && co.value!==''){ /* مسحت Retic: امسح المحسوب */ put(co,''); tint(co,false);} }
      else tint(co,false);
    });
  }
  function all(){ calcHct(); calcCor(); }
  document.addEventListener('input',function(e){
    var t=e.target;
    if(e.isTrusted && t && t.dataset && t.dataset.lisAuto!==undefined){ t.dataset.lisAuto=(t.value===''?'1':'0'); }
    all();
  },true);
  function boot(){ all(); }
  if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',boot); else boot();
  setTimeout(boot,600);
  var b=document.createElement('a'); b.href='/management/esr-layout'; b.target='lisEsrCfg';
  b.textContent='⚙ تنسيق ESR';
  b.style.cssText='position:fixed;bottom:14px;left:14px;z-index:9998;background:#205072;color:#fff;border-radius:9px;padding:7px 12px;font:700 12px Tahoma;text-decoration:none;opacity:.85';
  b.onclick=function(ev){ev.preventDefault();window.open('/management/esr-layout','lisEsrCfg','width=820,height=640,resizable=yes,scrollbars=yes');};
  document.addEventListener('DOMContentLoaded',function(){document.body.appendChild(b);});
  if(document.readyState!=='loading') document.body.appendChild(b);
})();
</script>"""

_V91_FWD_HTML = """<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><title>إرسال تحاليل لمختبر آخر</title>
<style>body{font:14px Tahoma,Arial,sans-serif;background:#EEF3F8;margin:0;padding:16px;color:#1E293B}
.c{background:#fff;border-radius:12px;padding:16px 18px;max-width:760px;margin:0 auto;box-shadow:0 2px 10px rgba(0,0,0,.08)}
h2{margin:0 0 12px;color:#205072}.row{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:10px}
input{padding:9px 10px;border:1px solid #94A3B8;border-radius:8px;font:inherit}
.l{flex:1;min-width:200px}table{width:100%;border-collapse:collapse;margin-top:8px}th{background:#205072;color:#fff;padding:7px;text-align:right}
td{border-bottom:1px solid #E2E8F0;padding:6px 8px}.warn{color:#B91C1C;font-size:12px}.ok{color:#15803D}
button{background:#205072;color:#fff;border:0;border-radius:8px;padding:9px 18px;font:700 14px Tahoma;cursor:pointer}
.x{background:#B91C1C;padding:3px 9px}.tot{font-size:17px;font-weight:700;margin:12px 0;color:#205072}</style></head><body>
<div class="c"><h2>📤 إرسال تحاليل لمختبر آخر</h2>
<div class="row"><input id="lab" class="l" list="labs" placeholder="اسم المختبر (اختر أو اكتب اسمًا جديدًا)" autocomplete="off">
<input id="tst" class="l" list="tl" placeholder="اكتب اسم/رمز التحليل ثم Enter" autocomplete="off"></div>
<datalist id="labs"></datalist><datalist id="tl"></datalist>
<table><thead><tr><th>التحليل</th><th style="width:230px">الكلفة عند المختبر</th><th style="width:40px"></th></tr></thead><tbody id="rows"></tbody></table>
<div class="tot">المجموع: <span id="tot">0</span></div><div id="msg" class="warn"></div>
<div style="display:flex;gap:8px"><button onclick="save()">💾 حفظ الإرسال</button><button style="background:#64748B" onclick="window.close();parent.postMessage({lisCard:'close'},'*')">إغلاق</button></div></div>
<script>
var D=__DATA__, sel=[], $=function(i){return document.getElementById(i);};
D.labs.forEach(function(n){var o=document.createElement('option');o.value=n;$('labs').appendChild(o);});
D.tests.forEach(function(t){var o=document.createElement('option');o.value=t.name;o.label=t.code;$('tl').appendChild(o);});
D.tests.forEach(function(t){if(t.lab){ if(!$('lab').value)$('lab').value=t.lab; sel.push({t:t,cost:t.cost||''}); }});
function known(t){var p=D.prices[$('lab').value.trim()]; return p&&p[String(t.td)]!==undefined?p[String(t.td)]:null;}
function find(q){q=q.trim().toLowerCase();return D.tests.filter(function(t){return t.name.toLowerCase()===q||(t.code||'').toLowerCase()===q;})[0];}
function add(){var t=find($('tst').value); if(!t){ if($('tst').value.trim()) $('msg').textContent='هذا التحليل غير مطلوب بهذه الزيارة — أضفه للزيارة أولًا.'; return;}
 $('msg').textContent=''; if(!sel.some(function(s){return s.t.ot_id===t.ot_id;})){var k=known(t); sel.push({t:t,cost:k!==null?k:''});} $('tst').value=''; draw();}
function draw(){var h='';sel.forEach(function(s,i){var k=known(s.t); var miss=(k===null);
 h+='<tr><td>'+s.t.name+'</td><td><input type="number" min="0" step="any" value="'+(s.cost===''?'':s.cost)+'" oninput="sel['+i+'].cost=this.value;tot()" style="width:110px"> '+
 (miss&&(s.cost===''||+s.cost===0)?'<span class="warn">⚠ اذكر سعره — لم يُضف بصفحة التحاليل المرسلة لمختبر آخر</span>':'')+'</td><td><button class="x" onclick="sel.splice('+i+',1);draw()">×</button></td></tr>';});
 $('rows').innerHTML=h||'<tr><td colspan=3 style="color:#64748B;text-align:center">لم تُضف تحاليل بعد</td></tr>'; tot();}
function tot(){var s=0;sel.forEach(function(x){s+=parseFloat(x.cost)||0;});$('tot').textContent=s.toLocaleString();}
$('tst').addEventListener('keydown',function(e){if(e.key==='Enter'){e.preventDefault();add();}});
$('tst').addEventListener('change',add);
$('lab').addEventListener('change',function(){sel.forEach(function(s){var k=known(s.t);if(k!==null&&(s.cost===''||+s.cost===0))s.cost=k;});draw();});
function save(){var lab=$('lab').value.trim(); if(!lab){$('msg').textContent='اكتب اسم المختبر';return;} if(!sel.length){$('msg').textContent='أضف تحليلًا واحدًا على الأقل';return;}
 fetch('/api/patient-card/'+D.vid+'/forward-save',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},
 body:JSON.stringify({lab:lab,items:sel.map(function(s){return {ot_id:s.t.ot_id,cost:s.cost};})})}).then(function(r){return r.json();}).then(function(d){
  if(d.ok){$('msg').className='ok';$('msg').textContent='✅ تم الحفظ ('+d.n+' تحليل — المجموع '+d.total+')';setTimeout(function(){try{parent.postMessage({lisCard:'close'},'*');}catch(e){}if(window.opener)window.close();else location.reload();},900);}
  else $('msg').textContent=d.error||'فشل';}).catch(function(){$('msg').textContent='تعذّر الاتصال';});}
draw();
</script></body></html>"""

_V91_NV_JS = r"""<script id="lis-v91-fwd">(function(){
var sel=document.querySelector('select[name="forward_lab_id"]'); if(!sel||document.getElementById('v91Lab'))return;
var form=sel.form||document.querySelector('form'); var box=sel.parentNode; var D={tests:[],prices:{},labs:[]}, rows=[];
sel.style.display='none'; var lb=box.querySelector('label'); if(lb) lb.style.display='none';
var w=document.createElement('div'); w.style.cssText='display:flex;gap:10px;flex-wrap:wrap;align-items:flex-start;margin-top:4px';
w.innerHTML='<div style="flex:1;min-width:230px"><input id="v91Lab" list="v91Labs" autocomplete="off" placeholder="اسم المختبر (اختر أو اكتب اسمًا جديدًا)" style="width:100%;padding:9px 10px;border:1px solid #94A3B8;border-radius:8px">'+
'<datalist id="v91Labs"></datalist></div><div style="flex:1;min-width:230px"><input id="v91Tst" list="v91Tl" autocomplete="off" placeholder="التحليل — اكتب الاسم/الرمز ثم Enter" style="width:100%;padding:9px 10px;border:1px solid #94A3B8;border-radius:8px">'+
'<datalist id="v91Tl"></datalist></div><div id="v91Rows" style="flex-basis:100%"></div><div id="v91Tot" style="flex-basis:100%;font-weight:700;color:#205072"></div>';
box.appendChild(w);
var h1=document.createElement('input');h1.type='hidden';h1.name='fwd2_lab';var h2=document.createElement('input');h2.type='hidden';h2.name='fwd2_tests';box.appendChild(h1);box.appendChild(h2);
function $(i){return document.getElementById(i);}
function known(t){var p=D.prices[$('v91Lab').value.trim()];return p&&p[String(t.id)]!==undefined?p[String(t.id)]:null;}
function sync(){h1.value=$('v91Lab').value.trim();h2.value=JSON.stringify(rows.map(function(r){return {td:r.t.id,cost:r.cost};}));sel.value='';}
function tot(){var s=0;rows.forEach(function(r){s+=parseFloat(r.cost)||0;});$('v91Tot').textContent=rows.length?('المجموع: '+s.toLocaleString()):'';sync();}
function draw(){var c=$('v91Rows');c.innerHTML='';rows.forEach(function(r,i){var d=document.createElement('div');d.style.cssText='display:flex;gap:8px;align-items:center;margin:4px 0;flex-wrap:wrap';
 var n=document.createElement('b');n.textContent=r.t.name;n.style.minWidth='140px';var inp=document.createElement('input');inp.type='number';inp.min='0';inp.step='any';inp.placeholder='الكلفة';inp.value=r.cost;inp.style.cssText='width:110px;padding:6px 8px;border:1px solid #94A3B8;border-radius:8px';
 var wn=document.createElement('span');wn.style.cssText='color:#B91C1C;font-size:12px';
 function chk(){wn.textContent=(known(r.t)===null&&!(parseFloat(r.cost)>0))?'⚠ اذكر سعر هذا التحليل — لم يُضف بصفحة «التحاليل المرسلة لمختبرات أخرى»':'';}
 inp.oninput=function(){r.cost=this.value;chk();tot();};chk();var x=document.createElement('button');x.type='button';x.textContent='×';x.style.cssText='background:#B91C1C;color:#fff;border:0;border-radius:6px;padding:2px 9px;cursor:pointer';x.onclick=function(){rows.splice(i,1);draw();};
 d.appendChild(n);d.appendChild(inp);d.appendChild(wn);d.appendChild(x);c.appendChild(d);});tot();}
function add(){var q=$('v91Tst').value.trim().toLowerCase();if(!q)return;var t=D.tests.filter(function(x){return x.name.toLowerCase()===q||(x.code||'').toLowerCase()===q;})[0];if(!t)return;
 if(!rows.some(function(r){return r.t.id===t.id;})){var k=known(t);rows.push({t:t,cost:k!==null?k:''});}$('v91Tst').value='';draw();}
$('v91Tst').addEventListener('keydown',function(e){if(e.key==='Enter'){e.preventDefault();add();}});$('v91Tst').addEventListener('change',add);
$('v91Lab').addEventListener('input',function(){rows.forEach(function(r){var k=known(r.t);if(k!==null&&!(parseFloat(r.cost)>0))r.cost=k;});draw();});
if(form)form.addEventListener('submit',sync,true);
fetch('/api/v91/forward-catalog',{credentials:'same-origin'}).then(function(r){return r.json();}).then(function(d){D=d;
 d.labs.forEach(function(n){var o=document.createElement('option');o.value=n;$('v91Labs').appendChild(o);});
 d.tests.forEach(function(t){var o=document.createElement('option');o.value=t.name;o.label=t.code;$('v91Tl').appendChild(o);});}).catch(function(){});
})();</script>"""

_V93_NAV_JS = r'''<script id="lis-v93-nav">(function(){
 if(window.__lisV93)return; window.__lisV93=1;
 var P=location.pathname, inFrame=(window.top!==window.self);
 function cid(u){try{var a=document.createElement('a');a.href=u;if(a.host!==location.host)return null;var m=a.pathname.match(/^\/patient-card\/(\d+)\/?$/);return m?m[1]:null;}catch(e){return null;}}
 function openInApp(id){try{if(window.top.lisOpenPatientCard){window.top.lisOpenPatientCard(id);return true;}}catch(e){}return false;}
 var _o=window.open;
 window.open=function(u,n,f){var id=cid(u||'');if(id){if(!openInApp(id)){location.href='/patient-card/'+id;}return null;}return _o.apply(window,arguments);};
 document.addEventListener('click',function(e){var a=(e.target&&e.target.closest)?e.target.closest('a[href]'):null;if(!a||!a.target)return;var id=cid(a.getAttribute('href'));if(id){e.preventDefault();e.stopPropagation();if(!openInApp(id))location.href='/patient-card/'+id;}},true);
 function goBack(){if(window.opener&&!inFrame){try{window.close();return;}catch(e){}}if(history.length>1){history.back();}else{location.href='/';}}
 function hasBack(){var els=document.querySelectorAll('a,button');for(var i=0;i<els.length;i++){var t=(els[i].textContent||'').replace(/\s+/g,' ').trim();if(t.length<26&&(t.indexOf('رجوع')>=0||/^\W*Back$/i.test(t))){var r=els[i].getBoundingClientRect();if(r.width>0&&r.height>0)return true;}}return false;}
 var home=(P==='/'||P==='/dashboard'||P==='/landing'||P==='/login'||P==='/home');
 var mc=P.match(/^\/patient-card\/(\d+)\/?$/);
 function nav(u){try{window.top.location.href=u;}catch(e){location.href=u;}}
 function mk(txt,fn,bg){var b=document.createElement('button');b.type='button';b.textContent=txt;b.style.cssText='cursor:pointer;border:0;border-radius:9px;padding:7px 14px;color:#fff;background:'+bg+';font:600 13px Tahoma,Arial,sans-serif';b.onclick=fn;return b;}
 function init(){
  if(mc&&!document.getElementById('lisPcNav')){
   var bar=document.createElement('div');bar.id='lisPcNav';
   bar.style.cssText='display:flex;gap:8px;align-items:center;direction:rtl;padding:8px 12px;background:#F1F5F9;border-bottom:1px solid #CBD5E1;position:sticky;top:0;z-index:9000';
   bar.appendChild(mk('↩ رجوع إلى صفحة الزيارة',function(){nav('/front-desk/visits/'+mc[1]+'/results');},'#205072'));
   bar.appendChild(mk('🏠 رجوع إلى الشاشة الرئيسية',function(){nav('/');},'#0F766E'));
   document.body.insertBefore(bar,document.body.firstChild);
  }
  if(!mc&&!home&&!inFrame&&!document.getElementById('lisBackBtn')&&!hasBack()){
   var b=mk('↩ رجوع',goBack,'#205072');b.id='lisBackBtn';
   b.style.cssText+=';position:fixed;top:10px;right:12px;z-index:99990;box-shadow:0 3px 10px rgba(0,0,0,.25)';
   document.body.appendChild(b);
  }
  var all=document.querySelectorAll('div,p,span,li');
  for(var i=0;i<all.length;i++){var el=all[i];if(el.children.length<3&&(el.textContent||'').indexOf('بوابة النتائج غير مفعّلة')>=0&&!el.querySelector('a[href="/portal/activate"]')){var a=document.createElement('a');a.href='/portal/activate';a.textContent=' ⚡ تفعيل البوابة تلقائياً';a.style.cssText='font-weight:700;margin-inline-start:10px;color:#0F766E';el.appendChild(a);break;}}
 }
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',function(){setTimeout(init,450);});else setTimeout(init,450);
})();</script>'''

_V94_HEAD_JS = r"""<script id="lis-v94-head">(function(){
 if(window.__lisV94)return; window.__lisV94=1;
 var inFrame=(window.top!==window.self);
 var isCard=/^\/patient-card\/\d+\/?$/.test(location.pathname);
 if(!inFrame && isCard && /[?&]modal=1(&|$)/.test(location.search)){
  // هذي النافذة مخصصة للعرض داخل إطار البرنامج فقط. إذا انفتحت لحالها (متصفح خارجي/نافذة ثانية) نغلقها.
  try{window.close();}catch(e){}
  document.addEventListener('DOMContentLoaded',function(){
   document.body.innerHTML='<div style="font:700 18px Tahoma;padding:40px;text-align:center;direction:rtl">فُتحت بطاقة المريض داخل البرنامج. يمكنك إغلاق هذه النافذة.</div>';
   setTimeout(function(){try{window.close();}catch(e){}},300);
  });
  return;
 }
 function cid(u){try{var a=document.createElement('a');a.href=u;if(a.host!==location.host)return null;var m=a.pathname.match(/^\/patient-card\/(\d+)\/?$/);return m?m[1]:null;}catch(e){return null;}}
 function openIn(id){try{if(window.top.lisOpenPatientCard){window.top.lisOpenPatientCard(id);return true;}}catch(e){}return false;}
 var _o=window.open;
 window.open=function(u,n,f){var id=cid(String(u||''));if(id){if(!openIn(id)){location.href='/patient-card/'+id;}return null;}return _o.apply(window,arguments);};
 document.addEventListener('click',function(e){var a=(e.target&&e.target.closest)?e.target.closest('a[href]'):null;if(!a)return;var id=cid(a.getAttribute('href'));
  if(id&&(a.target&&a.target!=='_self'&&a.target!=='_top')){e.preventDefault();e.stopPropagation();if(!openIn(id))location.href='/patient-card/'+id;}},true);
})();</script>"""

_V95_LINK_HTML = """<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><title>ربط عميل</title>
<style>body{font-family:Tahoma,Arial,sans-serif;background:#F1F5F9;margin:0;padding:24px 20px 60px}.box{max-width:760px;margin:auto;background:#fff;border-radius:14px;padding:22px}
label{display:block;margin:14px 0 4px;font-weight:700}input{width:100%;padding:9px 10px;border:1px solid #CBD5E1;border-radius:9px;font:14px Tahoma;box-sizing:border-box;direction:ltr}
.m{color:#64748B;font-size:13px;line-height:1.9}button{background:#205072;color:#fff;border:0;border-radius:9px;padding:10px 18px;font:700 14px Tahoma;cursor:pointer;margin:14px 6px 0 0}button.g{background:#64748b}
code{background:#eef2f6;padding:2px 6px;border-radius:5px;direction:ltr;display:inline-block}.er{color:#b91c1c}</style></head><body><div class="box">
<h2>ربط عميل تلقائياً (بدون لصق ملفات عنده)</h2>
{% if err %}<p class="er">{{err}}</p>{% endif %}
<p class="m">1) اكتب معرّف جهاز العميل (Hardware ID — يظهر بشاشة الترخيص عنده، أو من لوحة المصمم). 2) اكتب رابط ومفتاح السجل السحابي و/أو بوابة النتائج الخاصة بهذا العميل.
3) اضغط «تنزيل». 4) ضع الملف <code>links_&lt;HWID&gt;.json</code> بنفس مكان <code>update.json</code>: بمجلد <code>updates</code> بمستودع GitHub، و/أو بمجلد <code>lab-ledger-cloud\\public\\updates</code> ثم شغّل <code>نشر-التحديث.bat</code>.
العميل يلتقطه تلقائياً (خلال دقائق من فتح البرنامج، ثم كل 6 ساعات، أو فوراً بزر «تحقق من تحديث الآن»). الملف موقّع بمفتاح تحديثاتك ومشفّر لجهاز هذا العميل فقط، فلا ينفع لجهاز ثاني.</p>
<div style="border:2px solid #205072;border-radius:12px;padding:14px;margin:0 0 18px;background:#F8FAFC">
<h3 style="margin:0 0 6px">⚡ تجهيز عميل جديد (تلقائي كامل)</h3>
<p class="m">يسوي للعميل Worker + قاعدة بيانات مستقلين ومفاتيح خاصة به (لا تداخل ببيانات أي عميل)، ويضع له مفتاح المساعد من المخزن، وينشر ملف الربط. يحتاج على هذا الجهاز: Node + <code>npx wrangler login</code> مرة واحدة. يستغرق 1–3 دقائق.</p>
<label>اسم العميل/المختبر</label><input id="pvName" style="direction:rtl">
<label>HWID العميل</label><input id="pvHw" autocomplete="off">
<label>مجلد lab-ledger-cloud على هذا الجهاز (يُحفظ)</label><input id="pvDir" value="{{pv_dir}}" placeholder="C:\\Users\\...\\lab-ledger-cloud">
<button type="button" onclick="pvGo()" id="pvBtn">⚡ جهّز العميل الآن</button>
<pre id="pvLog" class="m" style="direction:ltr;white-space:pre-wrap;background:#0f172a;color:#e2e8f0;border-radius:9px;padding:10px;display:none;max-height:260px;overflow:auto"></pre>
<button type="button" class="g" onclick="pvRe()" id="pvReBtn" style="margin-top:10px">🔄 تحديث Workers كل العملاء المجهَّزين (نفس الكود، لا يمس بياناتهم)</button>
<div id="pvRes" style="margin-top:8px;font-weight:700"></div></div>
<script>var _pvT=null;function pvGo(){var b=document.getElementById('pvBtn');b.disabled=true;var L=document.getElementById('pvLog');L.style.display='block';L.textContent='بدأ…';
fetch('/designer/client-link/provision',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({name:pvName.value,hw:pvHw.value,dir:pvDir.value})}).then(function(r){return r.json()}).then(function(j){
if(!j.ok){L.textContent=j.error||'فشل';b.disabled=false;return}_pvT=setInterval(function(){fetch('/designer/client-link/provision/status?id='+j.id,{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(s){
L.textContent=(s.log||[]).join('\\n');L.scrollTop=L.scrollHeight;if(s.done){clearInterval(_pvT);b.disabled=false;document.getElementById('pvRes').innerHTML=s.html||''}})},2500)})}
function pvRe(){if(!confirm('سيُعاد نشر كود الـWorker لكل عميل مجهَّز (واحداً بعد الآخر). البيانات والمفاتيح لا تتغير. متابعة؟'))return;var b=document.getElementById('pvReBtn');b.disabled=true;var L=document.getElementById('pvLog');L.style.display='block';L.textContent='بدأ…';
fetch('/designer/client-link/redeploy',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:'{}'}).then(function(r){return r.json()}).then(function(j){
if(!j.ok){L.textContent=j.error||'فشل';b.disabled=false;return}var T=setInterval(function(){fetch('/designer/client-link/provision/status?id='+j.id,{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(s){
L.textContent=(s.log||[]).join('\\n');L.scrollTop=L.scrollHeight;if(s.done){clearInterval(T);b.disabled=false;document.getElementById('pvRes').innerHTML=s.html||''}})},2500)})}
</script>
</div>
<form method="post">
<label>معرّف جهاز العميل (HWID)</label><input name="hw" required value="{{hw}}" id="hwIn" autocomplete="off"><div id="lkst" class="m" style="min-height:22px"></div>
<label>رابط السجل السحابي (https://…)</label><input name="ledger_url" value="{{lu}}">
<label>مفتاح الربط LIS_KEY (لكل عميل مفتاح مختلف)</label><input name="ledger_key" autocomplete="off" value="{{lk}}">
<label>رابط بوابة النتائج</label><input name="portal_url" value="{{pu}}">
<label>مفتاح بوابة النتائج</label><input name="portal_key" autocomplete="off" value="{{pk}}">
<label>مفتاح المساعد الذكي (Gemini API key)</label><input name="ai_key" autocomplete="off" value="{{ak}}">
<input type="hidden" name="ai_provider" value="gemini">
<label>أسلوب جدول النتائج عند العميل (اختياري — اتركه «بدون تغيير» حتى لا تمس إعداده)</label>
<select name="result_style" style="width:100%;padding:9px 10px;border:1px solid #CBD5E1;border-radius:9px;font:14px Tahoma"><option value="">بدون تغيير</option><option value="a1">Style A — set 1</option><option value="a2">Style A — set 2</option><option value="b_grid">Style B — Conventional/SI grid</option><option value="b_compact">Style B — compact</option><option value="r1">R1</option><option value="r2">R2</option><option value="r3">R3</option></select>
<label>مفتاح قراءة الصور (اختياري — اتركه فاضي إذا نفس المزوّد)</label><input name="ai_vision_key" autocomplete="off" value="{{avk}}">
<button type="button" class="g" onclick="fillMine()">تعبئة من الإعدادات المحفوظة بهذا الجهاز</button><button type="submit">تنزيل links_&lt;HWID&gt;.json</button></form>
<p class="m">ملاحظة: بوابة النتائج لها Worker/Render ومفتاح مستقل عن السجل السحابي؛ لا تستعمل LIS_KEY هناك. إذا مفتاح البوابة ضاع من هذا الجهاز: ادخل لوحة Render/Cloudflare الخاصة بالبوابة وانسخ المفتاح (أو ولّد مفتاحاً جديداً هناك) ثم الصقه هنا.</p>
<details style="margin-top:14px"><summary style="cursor:pointer;font-weight:700">🔑 مخزن مفاتيح المساعد الذكي (يُوزَّع تلقائياً على كل HWID جديد)</summary>
<p class="m">الصق مفاتيح Gemini، مفتاح بكل سطر. عند كتابة HWID لعميل جديد يُعبَّأ له مفتاح غير مستعمل تلقائياً، ويُحفظ له (نفس العميل يرجع له نفس المفتاح دائماً). المستعمل الآن: <b>{{pool_used}}</b> من <b>{{pool_total}}</b>.</p>
<textarea id="poolTa" rows="5" style="width:100%;direction:ltr;font:13px monospace;box-sizing:border-box" placeholder="AIza...&#10;AIza...">{{pool_text}}</textarea>
<button type="button" class="g" onclick="savePool()">حفظ المخزن</button> <span id="poolMsg" class="m"></span></details>
<p class="m"><a href="/">رجوع للشاشة الرئيسية</a></p></div>
<script>function fillMine(){fetch('/designer/client-link/mine',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(j){
var f=document.forms[0];f.ledger_url.value=j.ledger_url||'';f.ledger_key.value=j.ledger_key||'';f.portal_url.value=j.portal_url||'';f.portal_key.value=j.portal_key||'';f.ai_key.value=j.ai_key||'';f.ai_vision_key.value=j.ai_vision_key||'';})}
var _lkT=null;
function lkLookup(){var f=document.forms[0],hw=(f.hw.value||'').replace(/[^A-Za-z0-9_-]/g,'').toUpperCase(),st=document.getElementById('lkst');
if(hw.length<8){st.textContent='';return}
st.textContent='...جاري جلب بيانات هذا العميل';
fetch('/designer/client-link/lookup?hw='+encodeURIComponent(hw),{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(j){
if(j.error){st.textContent=j.error;return}
['ledger_url','ledger_key','portal_url','portal_key','ai_key','ai_vision_key'].forEach(function(k){if(j[k]){f[k].value=j[k]}});
var m=[];if(j.saved)m.push('✅ بيانات العميل المحفوظة سابقاً عُبّئت');
if(j.ai_from_pool)m.push('🔑 مفتاح المساعد: جديد من المخزن (يُحفظ عند التنزيل)');else if(j.ai_key)m.push('🔑 مفتاح المساعد الخاص بهذا العميل');
if(!j.ai_key)m.push('⚠️ لا يوجد مفتاح مساعد لهذا العميل ولا مفتاح حر بالمخزن — أضف مفاتيح للمخزن أدناه');
st.textContent=m.join(' · ')||'عميل جديد: عبّي الحقول ثم نزّل الملف (تُحفظ له للمرة القادمة)';
}).catch(function(){st.textContent='تعذّر جلب بيانات العميل'})}
document.getElementById('hwIn').addEventListener('input',function(){clearTimeout(_lkT);_lkT=setTimeout(lkLookup,450)});
function savePool(){fetch('/designer/client-link/pool',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:document.getElementById('poolTa').value})}).then(function(r){return r.json()}).then(function(j){document.getElementById('poolMsg').textContent=j.ok?('تم الحفظ ✓ ('+j.total+' مفتاح، الحر: '+j.free+')'):(j.error||'فشل')})}
if(document.getElementById('hwIn').value)lkLookup();</script></body></html>"""

_V221_PAGE = """<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>قاموس الاختصارات</title><style>
body{font:15px Tahoma,Arial,sans-serif;background:#f1f5f9;margin:0;padding:16px;color:#14213D}
.c{max-width:900px;margin:0 auto 14px;background:#fff;border-radius:12px;padding:14px}
h2{margin:0 0 10px;font-size:18px;color:#26529C}
input,textarea,select{font:14px Arial;padding:7px;border:1px solid #94a3b8;border-radius:8px;box-sizing:border-box}
.r{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px;align-items:flex-start}
button{padding:7px 14px;border:0;border-radius:8px;background:#26529C;color:#fff;cursor:pointer;font-weight:700}
button.g{background:#e2e8f0;color:#14213D}button.x{background:#b91c1c}
.pal button{font-size:20px;padding:4px 10px;background:#f1f5f9;color:#14213D;border:1px solid #cbd5e1}
table{width:100%;border-collapse:collapse}td,th{border-bottom:1px solid #e2e8f0;padding:6px;text-align:right;vertical-align:top;font-size:13px}
td img{height:34px;border:1px solid #cbd5e1;border-radius:4px}
#cv{touch-action:none;background:#fff;max-width:100%;border:1px dashed #64748b;cursor:crosshair;display:none}
</style></head><body>
<div class="c"><button type="button" id="bk">↩ رجوع للصفحة السابقة</button> &nbsp; <a href="/" style="text-decoration:none">🏠 الرئيسية</a></div>
<div class="c"><h2>إضافة / تعديل</h2>
<div class="r"><input id="f" placeholder="الحقل: RBC أو WBC أو Conclusion أو * للكل" style="width:260px" value="*">
<input id="c" placeholder="كود قصير (مثلاً tc)" dir="ltr" style="width:170px">
<input id="g" placeholder="الرمز" style="width:90px;font-size:18px;text-align:center">
<textarea id="m" rows="2" placeholder="المعنى الكامل (يقبل عدة أسطر)" dir="ltr" style="flex:1;min-width:240px"></textarea></div>
<div class="pal r" id="pal"></div>
<div class="r"><label>📁 صورة: <input type="file" id="fi" accept="image/*"></label>
<button type="button" class="g" id="cam">📷 الكاميرا</button><button type="button" class="g" id="drw">✏️ رسم باليد</button>
<button type="button" class="g" id="full">استعمال الصورة كاملة</button><button type="button" id="ai">🤖 اقرأ المختصرات من الصورة</button></div>
<div style="color:#64748b">حدّد بالماوس أو الإصبع الجزء المطلوب. الصورة تبقى ظاهرة بعد الحفظ حتى تقص منها مختصر ثاني.</div>
<div id="vb" style="display:none"><video id="vd" autoplay playsinline style="max-width:100%"></video><br><button type="button" id="snap">التقاط</button></div>
<div id="ail"></div>
<canvas id="cv"></canvas><div class="r"><img id="pv" style="height:50px;display:none;border:1px solid #cbd5e1">
<button id="sv">حفظ</button><button class="g" id="cl">جديد</button></div><div id="msg" style="color:#b91c1c"></div></div>
<div class="c"><h2>القاموس</h2><table><thead><tr><th>الحقل</th><th>الكود</th><th>الرمز</th><th>المعنى</th><th>صورة</th><th>الاستعمال</th><th></th></tr></thead><tbody id="tb"></tbody></table></div>
<script>
var items=[],cur=0,img='';
var SY=[];
function syms(){fetch('/api/abbr/symbols',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(j){SY=j.items||[];var P=document.getElementById('pal');P.innerHTML='';SY.forEach(function(x){var b=document.createElement('button');b.type='button';b.textContent=x.glyph;b.title=x.name;b.onclick=function(){g.value=x.glyph;msg.textContent=x.glyph+' : '+x.name};P.appendChild(b)});[['➕ رمز',0],['✏️ تعديل رمز',1],['🗑 حذف رمز',2]].forEach(function(o){var b=document.createElement('button');b.type='button';b.textContent=o[0];b.style.fontSize='13px';b.onclick=function(){symEdit(o[1])};P.appendChild(b)});load()})}
function symEdit(mode){var gl=g.value.trim()||(prompt('الرمز:')||'').trim();if(!gl)return;var old=SY.filter(function(x){return x.glyph===gl})[0],nm='';if(mode===2){if(!old||!confirm('حذف الرمز '+gl+' من الأزرار؟'))return}else{nm=prompt('اسم الرمز '+gl+':',old?old.name:'');if(!nm)return}post('/api/abbr/symbols',{glyph:gl,name:nm,delete:mode===2}).then(syms)}
function post(u,o){return fetch(u,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify(o)}).then(function(r){return r.json()})}
function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}
function load(){fetch('/api/abbr',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(j){items=j.items||[];var h='';items.forEach(function(e,i){h+='<tr><td>'+esc(e.field)+'</td><td dir="ltr">'+esc(e.code)+'</td><td style="font-size:20px" title="'+esc(symName(e.glyph))+'">'+esc(e.glyph)+'</td><td dir="ltr" style="white-space:pre-line">'+esc(e.meaning)+'</td><td>'+(e.image?'<img src="'+e.image+'">':'')+'</td><td>'+e.uses+'</td><td><button class="g" onclick="ed('+i+')">تعديل</button> <button class="x" onclick="del('+e.id+')">حذف</button></td></tr>'});document.getElementById('tb').innerHTML=h})}
function ed(i){var e=items[i];cur=e.id;img=e.image||'';f.value=e.field;c.value=e.code;g.value=e.glyph;m.value=e.meaning;pv.src=img;pv.style.display=img?'':'none';scrollTo(0,0)}
function del(id){if(!confirm('حذف هذا السطر؟'))return;fetch('/api/abbr/delete',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:id})}).then(load)}
function clr(){cur=0;img='';f.value='*';c.value='';g.value='';m.value='';pv.style.display='none';msg.textContent=''}
document.getElementById('cl').onclick=clr;
document.getElementById('sv').onclick=function(){fetch('/api/abbr/save',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:cur||null,field:f.value,code:c.value,glyph:g.value,meaning:m.value,image:img})}).then(function(r){return r.json()}).then(function(j){if(j.ok){clr();load()}else msg.textContent=j.error||'تعذر الحفظ'})};
function symName(k){var x=SY.filter(function(y){return y.glyph===k})[0];return x?x.name:''}
var im0=null,sx=0,sy=0,dr=false,draw=false,stream=null,ctx=cv.getContext('2d');
function show(u){draw=false;im0=new Image();im0.onload=function(){var k=Math.min(1,900/Math.max(im0.width,im0.height));cv.width=im0.width*k;cv.height=im0.height*k;ctx.drawImage(im0,0,0,cv.width,cv.height);cv.style.display='block';whole()};im0.src=u}
function shrink(src,x,y,w,h,max,type){var o=document.createElement('canvas'),k=Math.min(1,max/Math.max(w,h));o.width=w*k;o.height=h*k;var c2=o.getContext('2d');c2.fillStyle='#fff';c2.fillRect(0,0,o.width,o.height);c2.drawImage(src,x,y,w,h,0,0,o.width,o.height);return o.toDataURL(type,0.85)}
function setimg(u){img=u;pv.src=u;pv.style.display=''}
function whole(){if(cv.style.display!=='none')setimg(shrink(cv,0,0,cv.width,cv.height,360,'image/jpeg'))}
full.onclick=function(){if(im0&&!draw)ctx.drawImage(im0,0,0,cv.width,cv.height);whole()};
fi.onchange=function(){if(fi.files[0])show(URL.createObjectURL(fi.files[0]))};
function stop(){if(stream)stream.getTracks().forEach(function(t){t.stop()});stream=null;vb.style.display='none'}
cam.onclick=function(){if(stream){stop();return}function fb(){fi.setAttribute('capture','environment');fi.click();fi.removeAttribute('capture');msg.textContent='تعذر فتح الكاميرا المباشرة، اختر الصورة من الملفات.'}if(!navigator.mediaDevices){fb();return}navigator.mediaDevices.getUserMedia({video:{facingMode:'environment'}}).then(function(st){stream=st;vd.srcObject=st;vb.style.display=''}).catch(fb)};
snap.onclick=function(){var o=document.createElement('canvas');o.width=vd.videoWidth;o.height=vd.videoHeight;if(!o.width)return;o.getContext('2d').drawImage(vd,0,0);show(o.toDataURL('image/jpeg',0.92));stop()};
drw.onclick=function(){stop();draw=true;im0=null;img='';pv.style.display='none';cv.width=360;cv.height=240;cv.style.display='block';ctx.fillStyle='#fff';ctx.fillRect(0,0,360,240)};
function pos(e){var r=cv.getBoundingClientRect();return[(e.clientX-r.left)*cv.width/r.width,(e.clientY-r.top)*cv.height/r.height]}
cv.onpointerdown=function(e){var p=pos(e);sx=p[0];sy=p[1];dr=true;cv.setPointerCapture(e.pointerId);if(draw){ctx.strokeStyle='#111';ctx.lineWidth=3;ctx.lineCap='round';ctx.beginPath();ctx.moveTo(sx,sy)}};
cv.onpointermove=function(e){if(!dr)return;var p=pos(e);if(draw){ctx.lineTo(p[0],p[1]);ctx.stroke();return}ctx.drawImage(im0,0,0,cv.width,cv.height);ctx.strokeStyle='#dc2626';ctx.lineWidth=2;ctx.strokeRect(sx,sy,p[0]-sx,p[1]-sy)};
cv.onpointerup=function(e){if(!dr)return;dr=false;if(draw){whole();return}var p=pos(e),x=Math.min(sx,p[0]),y=Math.min(sy,p[1]),w=Math.abs(p[0]-sx),h=Math.abs(p[1]-sy);ctx.drawImage(im0,0,0,cv.width,cv.height);if(w<8||h<8)return;setimg(shrink(cv,x,y,w,h,360,'image/png'))};
ai.onclick=function(){if(cv.style.display==='none'){msg.textContent='اختر أو صوّر صورة أولاً.';return}if(im0&&!draw)ctx.drawImage(im0,0,0,cv.width,cv.height);ail.textContent='جاري قراءة الصورة...';post('/ai/api/extract-abbr',{image:cv.toDataURL('image/jpeg',0.9).split(',')[1]}).then(function(j){ail.textContent=j.ok?'راجع ثم اضغط «نقل» واضغط حفظ:':(j.error||'تعذرت القراءة');(j.items||[]).forEach(function(x){var d=document.createElement('div'),b=document.createElement('button');b.type='button';b.className='g';b.textContent='نقل';b.onclick=function(){c.value=x.code;g.value=x.glyph;m.value=x.meaning;f.value=x.field||'*';cur=0;scrollTo(0,0)};d.textContent=[x.field,x.code,x.glyph,x.meaning].filter(Boolean).join(' | ')+'  ';d.appendChild(b);ail.appendChild(d)})}).catch(function(){ail.textContent='تعذرت القراءة.'})};
bk.onclick=function(){stop();var u=new URLSearchParams(location.search).get('back');if(!u||u.charAt(0)!=='/'||u.charAt(1)==='/'||u.indexOf(String.fromCharCode(92))>=0)u='';if(window.opener){window.close();setTimeout(function(){location.href=u||'/'},600)}else if(u)location.href=u;else history.back()};
syms();
load();
</script></body></html>"""

_V412_CURVES_PAGE = """<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>منحنيات CBC</title>
<style>body{font:15px Tahoma,sans-serif;background:#f1f5f9;margin:0;padding:14px}button{padding:8px 14px;border:0;border-radius:8px;background:#26529C;color:#fff;margin:4px;cursor:pointer}canvas,img{max-width:100%;background:#fff}#cv{touch-action:none;cursor:crosshair}</style></head><body>
<button id="bk">↩ رجوع</button> <b id="nm"></b><p><select id="ot"></select> <label>صورة شاشة الجهاز: <input type="file" id="fi" accept="image/*"></label></p>
<p>اضغط «اقرأ المنحنيات». إذا أي مربع غير دقيق، اختر اسم المنحنى واسحب مربعاً حوله.</p><button id="ai">🤖 اقرأ المنحنيات من الصورة</button><button id="dx">ترتيب شاشة DxH 520</button><br>
<select id="wh"><option value="WBC">WBC</option><option value="RBC">RBC</option><option value="PLT">PLT</option><option value="DIFF">Scattergram</option></select><button id="del">إلغاء هذا المنحنى</button><br><canvas id="cv"></canvas>
<h3>الذي سيطبع أسفل النتائج</h3><img id="pv"><br><br><button id="sv">حفظ</button><button id="pr">👁 معاينة التقرير</button><button id="rm">حذف المنحنيات</button><div id="msg"></div>
<script>
var L=__DATA__,im=null,x=cv.getContext('2d'),R={},K=['WBC','RBC','PLT','DIFF'],out='',sx,sy,dr=false;
L.forEach(function(o){ot.add(new Option(o.name,o.id))});if(!L.length)msg.textContent='لا يوجد CBC بهذه الزيارة.';
function open_(u){var n=new Image();n.onload=function(){im=n;R={};out='';var k=Math.min(1,900/im.width);cv.width=im.width*k;cv.height=im.height*k;base();make()};n.src=u}
function saved(){var o=L[ot.selectedIndex];out='';im=null;R={};cv.width=cv.height=0;pv.src=o&&o.data||'';if(o)open0('/api/cbc-curves/'+o.id+'/source')}ot.onchange=saved;
function open0(u){var o=L[ot.selectedIndex],n=new Image();n.onload=function(){im=n;var k=Math.min(1,900/im.width);cv.width=im.width*k;cv.height=im.height*k;base();if(o.data)pv.src=o.data};n.src=u}
function base(){x.drawImage(im,0,0,cv.width,cv.height);x.strokeStyle=x.fillStyle='#dc2626';x.lineWidth=2;x.font='bold 14px Arial';K.forEach(function(k){var r=R[k];if(!r)return;x.strokeRect(r[0]*cv.width,r[1]*cv.height,r[2]*cv.width,r[3]*cv.height);x.fillText(k,r[0]*cv.width+3,r[1]*cv.height+15)})}
function make(){var have=K.filter(function(k){return R[k]});if(!have.length){out='';pv.removeAttribute('src');return}var H=260,T=22,W=have.map(function(k){var r=R[k];return r[2]*im.width/(r[3]*im.height)*H}),o=document.createElement('canvas');o.width=W.reduce(function(a,b){return a+b},0)+20*(have.length-1);o.height=H+T;var c=o.getContext('2d'),p=0;c.fillStyle='#fff';c.fillRect(0,0,o.width,o.height);c.font='bold 18px Arial';c.textAlign='center';have.forEach(function(k,i){var r=R[k];c.fillStyle='#000';c.fillText(k,p+W[i]/2,17);c.drawImage(im,r[0]*im.width,r[1]*im.height,r[2]*im.width,r[3]*im.height,p,T,W[i],H);p+=W[i]+20});out=o.toDataURL('image/jpeg',.9);pv.src=out}
ai.onclick=function(){if(!im){msg.textContent='اختر صورة أولاً.';return}if(!confirm('ستُرسل الصورة لخدمة الذكاء الاصطناعي لتحديد المنحنيات (قد يظهر فيها اسم المريض). متابعة؟'))return;var o=document.createElement('canvas'),k=Math.min(1,1600/Math.max(im.width,im.height)),src=im;o.width=im.width*k;o.height=im.height*k;o.getContext('2d').drawImage(im,0,0,o.width,o.height);ai.disabled=true;msg.textContent='جاري القراءة...';fetch('/ai/api/cbc-curve-boxes',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({image:o.toDataURL('image/jpeg',.9).split(',')[1]})}).then(function(r){return r.json()}).then(function(j){if(src!==im)return;if(!j.ok){msg.textContent=j.error;return}R=j.boxes;base();make();msg.textContent='تأكد من المربعات والأسماء ثم اضغط حفظ.'}).catch(function(){msg.textContent='تعذرت القراءة.'}).then(function(){ai.disabled=false})};
dx.onclick=function(){if(!im)return;R={RBC:[.44,.662,.2,.14],PLT:[.742,.478,.202,.14],DIFF:[.16,.748,.145,.207]};base();make()};
del.onclick=function(){if(!im)return;delete R[wh.value];base();make()};
pr.onclick=function(){var o=L[ot.selectedIndex];if(o)window.open('/reports/print/'+o.id,'_blank')};
fi.onchange=function(){if(fi.files[0])open_(URL.createObjectURL(fi.files[0]))};
function pos(e){var r=cv.getBoundingClientRect();return[(e.clientX-r.left)/r.width,(e.clientY-r.top)/r.height]}
cv.onpointerdown=function(e){if(!im)return;var p=pos(e);sx=p[0];sy=p[1];dr=true;cv.setPointerCapture(e.pointerId)};
cv.onpointerup=function(e){if(!dr)return;dr=false;var p=pos(e),w=Math.abs(p[0]-sx),h=Math.abs(p[1]-sy);if(w<.02||h<.02)return;R[wh.value]=[Math.max(0,Math.min(sx,p[0])),Math.max(0,Math.min(sy,p[1])),w,h];base();make()};
function send(d){var o=L[ot.selectedIndex];if(!o)return;fetch('/api/cbc-curves/'+o.id,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({image:d})}).then(function(r){return r.json()}).then(function(j){msg.textContent=j.ok?'تم ✔':j.error;if(j.ok){o.data=d;saved()}})}
saved();
sv.onclick=function(){if(out)send(out);else msg.textContent='اختر صورة أولاً.'};rm.onclick=function(){if(confirm('حذف؟'))send('')};
bk.onclick=function(){if(window.opener){window.close()}else history.back()};
</script></body></html>"""

_V440_CSS = r"""
*{-webkit-print-color-adjust:exact!important;print-color-adjust:exact!important}
.items tr,.totals,.meta{break-inside:avoid}
.meta{background:#f8fafc;border-radius:8px;padding:8px 11px}.items .nm{font-weight:600}
.totals .r.rem{background:#fee2e2;color:#b91c1c;border-radius:8px;padding:6px 10px;font-weight:800}
.totals.lisPaid .r.rem{background:#dcfce7;color:#166534}.foot{border-top:1px dashed #94a3b8;padding-top:7px;font-weight:700}
.s1 .items th{background:#17365c!important;color:#fff!important}.s1 .meta{border:1px solid #cbd5e1;border-radius:8px;padding:6px 10px}
.s2 .sheet,.s2 .sheet *{color:#000!important;background:transparent!important}.s2 .totals .r.rem{border:2px solid #000}.s2 .meta{border:1px solid #000}.s2 .items th{border-top:2px solid #000!important;border-bottom:2px solid #000!important}
.s3 .items th,.s3 .items td{border:1px solid #334155!important}.s3 .items th{background:#e2e8f0!important;color:#000!important}.s3 .meta,.s3 .totals{border:1px solid #334155;padding:6px 10px}
.s4 .items th{background:#ccfbf1!important;color:#115e59!important;border-bottom:3px solid #0d9488!important}.s4 .meta{border-right:5px solid #0d9488;background:#f0fdfa;padding:6px 12px}.s4 .inv-title h1{color:#0f766e!important}
.s5 .items th,.s5 .items td{padding-top:1px!important;padding-bottom:1px!important;font-size:.9em}.s5 .meta{line-height:1.25}
.s6 .inv-head{background:var(--brand);border-radius:12px;padding:10px 14px;margin-bottom:8px}.s6 .inv-head,.s6 .inv-head *{color:#fff!important}.s6 .inv-head{border:0!important}
.s6 .meta{background:#f1f5f9;border-radius:10px;padding:9px 11px}
.s6 .items th{background:transparent!important;color:var(--brand)!important;border-bottom:2.5px solid var(--brand)!important}.s6 .items tbody tr:nth-child(even) td{background:#f8fafc!important}.s6 .items td.nm{font-weight:600}
.s6 .totals .r.rem{background:#fee2e2;color:#b91c1c;border-radius:8px;padding:6px 10px;font-weight:800}.s6 .totals.lisPaid .r.rem{background:#dcfce7;color:#166534}
.s6 .foot{border-top:1px dashed #94a3b8;padding-top:8px;color:var(--brand);font-weight:700}
.lisFlex{display:flex;gap:7mm;align-items:center;break-inside:avoid}.lisFlex>.totals{flex:1}
@media print{#lisStyles{display:none!important}}
"""

_V440_JS = r"""
function all(q,r){return [].slice.call((r||document).querySelectorAll(q))}
document.body.classList.add('s'+D.s);
all('.sheet').forEach(function(sh){
 var f=sh.querySelector('.foot'),tot=sh.querySelector('.totals'),q=sh.querySelector('.portal-qr'),meta=sh.querySelector('.meta');
 var rem=tot&&tot.querySelector('.rem bdi');if(rem&&!/[1-9]/.test(rem.textContent))tot.classList.add('lisPaid');
 if(D.rdy&&D.ready&&meta){var c=meta.querySelectorAll('.col'),d=document.createElement('div'),b=document.createElement('b');b.textContent='استلام النتيجة: ';d.appendChild(b);d.appendChild(document.createTextNode(D.ready));(c[c.length-1]||meta).appendChild(d)}
 if(!q)return;q.style.margin='0';q.style.textAlign='center';q.style.flex='0 0 auto';
 function after(n){n.parentNode.insertBefore(q,n.nextSibling)}
 function end(){if(f)after(f);else sh.appendChild(q)}
 if(D.p===1&&tot){var w=document.createElement('div');w.className='lisFlex';tot.parentNode.insertBefore(w,tot);w.appendChild(tot);w.appendChild(q)}
 else if(D.p===2){q.style.margin='8px auto';q.style.width='30mm';if(f)f.parentNode.insertBefore(q,f);else sh.appendChild(q)}
 else if(D.p===3){var h=sh.querySelector('.inv-title');if(h){q.style.cssText+=';float:left;margin:0 0 4px 8px';h.parentNode.insertBefore(q,h)}}
 else{end();q.style.width='30mm';q.style.margin=D.p===4?'8px auto 0 0':'8px 0 0 auto'}
});
var css=D.css,i;
for(i=160;i<541;i+=8)css+='@media print and (min-width:'+i+'px) and (max-width:'+(i+7.99)+'px){body{zoom:'+(i/559).toFixed(3)+'}}';
var st=document.createElement('style');st.textContent=css;document.head.appendChild(st);
if(D.bar){var bar=document.createElement('div');bar.id='lisStyles';bar.dir='rtl';
 bar.style.cssText='position:fixed;bottom:8px;right:8px;z-index:99999;background:#fff;border:1px solid #94a3b8;border-radius:10px;padding:6px;box-shadow:0 4px 14px #0003;font:13px Tahoma';
 bar.appendChild(document.createTextNode('ستايل الفاتورة: '));
 function row(list,cur,key){list.forEach(function(n,k){var b=document.createElement('button');b.type='button';b.textContent=(k+1)+'. '+n;
  b.style.cssText='margin:2px;padding:4px 9px;border-radius:6px;border:1px solid #17365c;cursor:pointer;'+(k+1===cur?'background:#17365c;color:#fff':'background:#fff;color:#17365c');
  b.onclick=function(){fetch('/api/invoice-style',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.fromEntries([[key,k+1]]))}).then(function(r){if(!r.ok)throw 0;location.reload()}).catch(function(){alert('ما انحفظ الستايل')})};
  bar.appendChild(b)})}
 row(D.names,D.s,'style');bar.appendChild(document.createElement('br'));
 bar.appendChild(document.createTextNode('مكان الباركود: '));row(D.places,D.p,'pos');
 var rb=document.createElement('label');rb.style.cssText='display:block;margin-top:4px;cursor:pointer';
 var cb=document.createElement('input');cb.type='checkbox';cb.checked=!!D.rdy;rb.appendChild(cb);
 rb.appendChild(document.createTextNode(' إظهار تاريخ استلام النتيجة'+(D.ready?'':' (ما محدد لهذا المريض — حدده من صفحة الوصل)')));
 cb.onchange=function(){fetch('/api/invoice-style',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ready:cb.checked?1:0})}).then(function(r){if(!r.ok)throw 0;location.reload()}).catch(function(){alert('ما انحفظ')})};
 bar.appendChild(rb);
 document.body.appendChild(bar)}
"""

_V383_JS = r"""<script id="v383fix">(function(){
var NAME=__NAME__,SUB=__SUB__,SHOWFLAG=__SHOWFLAG__;
function norm(s){return (s||'').replace(/\s+/g,' ').trim()}
function skip(e){return !!e.closest('script,style,.patient-info-v2,.footer-address,.v187-foot')}
function one(n){
  n.querySelectorAll('br').forEach(function(b){b.replaceWith(' ')});
  n.querySelectorAll('*').forEach(function(c){c.style.setProperty('display','inline','important')});
  n.style.setProperty('white-space','nowrap','important');
}
function join(n,s){
  if(!s||s===n||n.contains(s)||s.hasAttribute('data-v383'))return;
  var sp=document.createElement('span');sp.textContent=' '+norm(s.textContent);
  n.appendChild(sp);s.style.setProperty('display','none','important');s.setAttribute('data-v383','1');
}
function fit(n){
  var p=n.parentElement;if(!p||!n.getClientRects().length)return;
  var s=parseFloat(getComputedStyle(n).fontSize);
  while(n.scrollWidth>p.clientWidth+1&&s>11){s-=.5;n.style.setProperty('font-size',s+'px','important')}
}
function lab(){
  var all=[].slice.call(document.body.querySelectorAll('div,h1,h2,h3,h4,p,span,td')).filter(function(e){return !skip(e)&&!e.closest('[data-v383]')});
  var full=norm(NAME+' '+SUB);
  var hit=all.filter(function(e){var t=norm(e.textContent);return NAME&&(t===norm(NAME)||t===full)});
  hit=hit.filter(function(e){return !hit.some(function(o){return o!==e&&e.contains(o)&&norm(o.textContent)===norm(e.textContent)})});
  all.forEach(function(e){
    var t=norm(e.textContent),q=e.previousElementSibling;
    if(t.indexOf('للتحليلات')===0&&t.length<60&&q&&norm(q.textContent).indexOf('مختبر')===0&&hit.indexOf(q)<0)hit.push(q);
  });
  hit.forEach(function(n){
    if(n.closest('.lh-line1'))return;
    one(n);
    var s=n.nextElementSibling,t=s?norm(s.textContent):'';
    if(t&&t.length<60&&((SUB&&t===norm(SUB))||t.indexOf('للتحليلات')===0))join(n,s);
    fit(n);
  });
}
var U={sec:'Sec',secs:'Sec',second:'Sec',seconds:'Sec',min:'Min',mins:'Min',minute:'Min',minutes:'Min',ratio:'Ratio',index:'Index',titer:'Titer'};
function units(){
  var w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT),n;
  while((n=w.nextNode())){
    if(n.parentElement.closest('script,style,th,textarea'))continue;
    var k=norm(n.nodeValue).toLowerCase().replace(/\.$/,'');
    if(U.hasOwnProperty(k)&&norm(n.nodeValue)!==U[k])n.nodeValue=U[k];
  }
}
function flag(){
  document.querySelectorAll('table').forEach(function(t){
    [].forEach.call(t.rows,function(r){
      [].forEach.call(r.cells,function(c){
        if(!/^flags?$/i.test(norm(c.textContent)))return;
        var i=c.cellIndex;
        [].forEach.call(t.rows,function(x){if(x.cells[i]&&x.cells[i].colSpan===1)x.cells[i].style.setProperty('display','none','important')});
      });
    });
  });
}
function run(){try{units();if(!SHOWFLAG)flag();lab()}catch(e){}}
run();addEventListener('load',run);addEventListener('beforeprint',run);
})();</script>"""

_V411_JS = r"""<script id="lis-v411">(function(){
if(window.__lis411)return;window.__lis411=1;
function internal(u){try{var a=new URL(u,location.href);if(a.origin!==location.origin)return null;
 if(/\.(pdf|xlsx|docx|zip|csv)$|export|download|xlsx|\/pdf/i.test(a.pathname))return null;
 if(a.pathname===location.pathname&&a.search===location.search&&a.hash)return null;return a}catch(e){return null}}
function openIn(a){var w=document.createElement('div');w.className='lis411';w.style.cssText='position:fixed;inset:0;z-index:100200;background:#fff;display:flex;flex-direction:column';
 var x=document.createElement('button');x.type='button';x.textContent='✕ إغلاق والرجوع';x.style.cssText='align-self:flex-start;margin:4px 8px;padding:6px 16px;border:0;border-radius:8px;background:#b91c1c;color:#fff;font:700 14px Tahoma;cursor:pointer';
 var f=document.createElement('iframe');f.style.cssText='flex:1;border:0;width:100%';x.onclick=function(){w.remove()};
 var here=location.pathname;f.onload=function(){try{var p=f.contentWindow.location.pathname;if(p===here)w.remove();else if(p==='/'||p==='/dashboard'){location.href=p}}catch(e){}};
 f.src=a.href;w.appendChild(x);w.appendChild(f);document.body.appendChild(w);return f}
var o=window.open;window.open=function(u,n,feat){var a=u&&internal(u);if(!a)return o.apply(window,arguments);return openIn(a).contentWindow};
document.addEventListener('click',function(e){if(e.defaultPrevented)return;var l=e.target.closest&&e.target.closest('a[href]');
 if(!l||!l.target||/^_(self|top|parent)$/.test(l.target)||l.hasAttribute('download'))return;var a=internal(l.getAttribute('href'));if(a){e.preventDefault();openIn(a)}});
document.addEventListener('submit',function(e){var f=e.target;if(f.target==='_blank'&&(f.method||'get').toLowerCase()==='get'&&!e.defaultPrevented){var a=internal(f.action);if(a){e.preventDefault();a.search=new URLSearchParams(new FormData(f));openIn(a)}}});
function tidy(){if(!document.body)return;var H=innerHeight,els=[];
 document.querySelectorAll('body *').forEach(function(el){if(el.hasAttribute('data-lis411')){el.style.bottom=el.getAttribute('data-lis411');el.removeAttribute('data-lis411')}
  var c=getComputedStyle(el);if((c.position!=='fixed'&&c.position!=='sticky')||c.display==='none'||c.visibility==='hidden')return;
  var r=el.getBoundingClientRect();if(!r.width||!r.height||r.width>360||r.height>100||r.bottom<H-260||r.top>=H)return;
  if(el.parentElement.closest('[data-lis411c]'))return;el.setAttribute('data-lis411c','1');els.push(el)});
 els.sort(function(a,b){return b.getBoundingClientRect().bottom-a.getBoundingClientRect().bottom});var done=[];
 els.forEach(function(el){el.removeAttribute('data-lis411c');var r=el.getBoundingClientRect(),t=r.top,b=r.bottom,moved=true;
  while(moved){moved=false;done.forEach(function(d){if(r.left<d.right&&r.right>d.left&&t<d.bottom&&b>d.top){var h=b-t;b=d.top-8;t=b-h;moved=true}})}
  if(b!==r.bottom){var was=el.style.bottom,nb=(parseFloat(getComputedStyle(el).bottom)+r.bottom-b)+'px';el.setAttribute('data-lis411',was);el.style.setProperty('bottom',nb,'important')}
  done.push({left:r.left,right:r.right,top:t,bottom:b})})}
setInterval(tidy,2500);addEventListener('load',tidy);addEventListener('resize',tidy);
})();</script>"""
