/* v499: كتابة العمر مباشرة مثل 4M أو 10D أو 2Y أو 3W (أو ٤ شهر) */
(function () {
  var U = {y:'Years',yr:'Years',yrs:'Years',year:'Years',years:'Years','سنة':'Years','سنه':'Years',
           m:'Months',mo:'Months',month:'Months',months:'Months','شهر':'Months','اشهر':'Months','أشهر':'Months',
           w:'Weeks',wk:'Weeks',week:'Weeks',weeks:'Weeks','اسبوع':'Weeks','أسبوع':'Weeks',
           d:'Days',day:'Days',days:'Days','يوم':'Days','ايام':'Days','أيام':'Days'};
  function apply(el) {
    var v = (el.value || '').trim()
      .replace(/[٠-٩]/g, function (c) { return '٠١٢٣٤٥٦٧٨٩'.indexOf(c); })
      .replace('٫', '.');
    el.setCustomValidity('');
    if (!v) return true;
    var m = v.match(/^(\d+(?:\.\d+)?)\s*([^\d\s.]*)$/);
    var unit = m && m[2] ? U[m[2].toLowerCase()] : '';
    if (!m || (m[2] && !unit)) {
      el.setCustomValidity('اكتب العمر مثل: 40 أو 4M أو 10D');
      el.reportValidity();
      return false;
    }
    el.value = m[1];
    if (unit) {
      var sel = (el.form || document).querySelector('[name="age_unit"]');
      if (sel) { sel.value = unit; sel.dispatchEvent(new Event('change', {bubbles: true})); el.dispatchEvent(new Event('input', {bubbles: true})); }
    }
    return true;
  }
  document.addEventListener('change', function (e) {
    if (e.target && e.target.name === 'age') apply(e.target);
  }, true);
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && e.target && e.target.name === 'age' && !apply(e.target)) e.preventDefault();
  }, true);
  document.addEventListener('submit', function (e) {
    var el = e.target.querySelector && e.target.querySelector('[name="age"]');
    if (el && !apply(el)) { e.preventDefault(); e.stopImmediatePropagation(); }
  }, true);
  document.addEventListener('input', function (e) {
    if (e.target && e.target.name === 'age') e.target.setCustomValidity('');
  }, true);
})();
