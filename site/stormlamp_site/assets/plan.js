(function () {
  var page = document.body.getAttribute('data-plan');
  var KEY = 'stormlamp-plan-' + page, SIT = 'stormlamp-situation';
  var LABELS = __LABELS__;
  function load(k) { try { return JSON.parse(localStorage.getItem(k) || 'null'); } catch (e) { return null; } }
  function save() { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) {} }
  var state = load(KEY) || {};
  state.checks = state.checks || {}; state.fields = state.fields || {};
  state.triggers = state.triggers || []; state.custom = state.custom || [];
  var sit = load(SIT);
  var showAll = false;

  function picked() {
    if (!sit) return [];
    var out = [];
    ['weather', 'home', 'travel', 'household'].forEach(function (q) {
      var v = sit[q];
      if (Array.isArray(v)) v.forEach(function (x) { out.push(x); });
      else if (v) out.push(v);
    });
    return out;
  }
  function applySituation() {
    var p = picked();
    document.querySelectorAll('[data-show]').forEach(function (el) {
      var ok = showAll || p.indexOf(el.getAttribute('data-show')) !== -1;
      el.classList.toggle('hidden-by-sit', !ok);
    });
    var bar = document.getElementById('sitbar');
    var chips = document.getElementById('sit-chips');
    if (bar && chips) {
      bar.classList.toggle('has', p.length > 0);
      chips.textContent = '';
      p.forEach(function (v) {
        if (!LABELS[v]) return;
        var c = document.createElement('span'); c.className = 'chip'; c.textContent = LABELS[v]; chips.appendChild(c);
      });
    }
    var btn = document.getElementById('show-all');
    if (btn) { btn.textContent = showAll ? 'Show only my sections' : 'Show every section'; btn.setAttribute('aria-pressed', String(showAll)); }
    progress();
  }

  function visible(el) { return !el.closest('.hidden-by-sit'); }

  function progress() {
    document.querySelectorAll('[data-status]').forEach(function (st) {
      var id = st.getAttribute('data-status');
      var sec = document.getElementById(id);
      var text = '', done = false;
      if (!sec || !visible(sec)) { st.parentNode.style.display = 'none'; return; }
      st.parentNode.style.display = '';
      if (id === 'when') {
        var n = state.triggers.length + state.custom.length;
        if (!n) text = 'No triggers yet';
        else if (!state.checks.triggers_agreed) text = 'Not agreed yet';
        else { text = 'Agreed'; done = true; }
      } else if (id === 'where') {
        var a = (state.fields.first_who || '').trim(), b = (state.fields.second_who || '').trim();
        if (!a) text = 'No first choice';
        else if (!b) text = 'No backup';
        else { text = 'Both chosen'; done = true; }
      } else {
        var boxes = Array.prototype.filter.call(sec.querySelectorAll('input[data-count]'), visible);
        var on = boxes.filter(function (b) { return b.checked; }).length;
        if (!boxes.length) { text = ''; }
        else if (on === boxes.length) { text = 'All ready'; done = true; }
        else text = on + ' of ' + boxes.length + ' ready';
      }
      st.textContent = text; st.classList.toggle('done', done);
    });
  }

  function bindInputs(root) {
    root.querySelectorAll('input[type=checkbox][data-k]').forEach(function (cb) {
      var k = cb.getAttribute('data-k');
      cb.checked = !!state.checks[k];
      cb.addEventListener('change', function () { state.checks[k] = cb.checked; save(); progress(); });
    });
    root.querySelectorAll('input[data-f]').forEach(function (inp) {
      var k = inp.getAttribute('data-f');
      inp.value = state.fields[k] || '';
      var pv = document.querySelector('[data-pv="' + k + '"]');
      var sync = function () {
        if (pv) { var v = inp.value.trim(); pv.textContent = v || 'Not decided'; pv.classList.toggle('unset', !v); }
      };
      sync();
      inp.addEventListener('input', function () { state.fields[k] = inp.value; save(); sync(); progress(); });
    });
  }

  // Leave plan: chosen triggers
  var list = document.getElementById('our-triggers');
  function renderTriggers() {
    if (!list) return;
    list.textContent = '';
    var n = 0;
    state.triggers.forEach(function (id) {
      var src = document.querySelector('[data-trigger="' + id + '"]');
      if (!src) return;
      n += 1;
      var li = document.createElement('li');
      var row = document.createElement('div'); row.className = 'trow';
      var t = document.createElement('span'); t.textContent = n + '. ' + src.getAttribute('data-title');
      var rm = document.createElement('button'); rm.type = 'button'; rm.className = 'linkbtn screen-only'; rm.textContent = 'Remove';
      rm.addEventListener('click', function () { state.triggers = state.triggers.filter(function (x) { return x !== id; }); save(); renderTriggers(); });
      row.appendChild(t); row.appendChild(rm); li.appendChild(row);
      var tmpl = document.getElementById('field-' + id);
      if (tmpl) { var f = tmpl.content.cloneNode(true); li.appendChild(f); }
      list.appendChild(li);
    });
    state.custom.forEach(function (text, i) {
      n += 1;
      var li = document.createElement('li');
      var row = document.createElement('div'); row.className = 'trow';
      var t = document.createElement('span'); t.textContent = n + '. ' + text;
      var rm = document.createElement('button'); rm.type = 'button'; rm.className = 'linkbtn screen-only'; rm.textContent = 'Remove';
      rm.addEventListener('click', function () { state.custom.splice(i, 1); save(); renderTriggers(); });
      row.appendChild(t); row.appendChild(rm); li.appendChild(row); list.appendChild(li);
    });
    if (!n) {
      var li0 = document.createElement('li'); li0.className = 'empty';
      li0.textContent = 'No triggers yet. Add them from the list below, or write your own.';
      list.appendChild(li0);
    }
    bindInputs(list);
    document.querySelectorAll('[data-trigger]').forEach(function (el) {
      var id = el.getAttribute('data-trigger');
      var b = el.querySelector('button.add');
      var on = state.triggers.indexOf(id) !== -1;
      b.textContent = on ? 'Added ✓' : 'Add';
      b.classList.toggle('added', on);
      b.setAttribute('aria-pressed', String(on));
    });
    progress();
  }
  document.querySelectorAll('[data-trigger] button.add').forEach(function (b) {
    b.addEventListener('click', function () {
      var id = b.closest('[data-trigger]').getAttribute('data-trigger');
      var i = state.triggers.indexOf(id);
      if (i === -1) state.triggers.push(id); else state.triggers.splice(i, 1);
      save(); renderTriggers();
    });
  });
  var own = document.getElementById('own-trigger'), ownBtn = document.getElementById('own-trigger-add');
  if (own && ownBtn) {
    var addOwn = function () {
      var v = own.value.trim(); if (!v) return;
      state.custom.push(v); own.value = ''; save(); renderTriggers();
    };
    ownBtn.addEventListener('click', addOwn);
    own.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); addOwn(); } });
  }

  // The offline copy has the situation questions on this page; they announce each change.
  document.addEventListener('stormlamp-situation', function (e) { sit = e.detail; applySituation(); });
  var sa = document.getElementById('show-all');
  if (sa) sa.addEventListener('click', function () { showAll = !showAll; applySituation(); });
  document.querySelectorAll('[data-print]').forEach(function (b) {
    b.addEventListener('click', function () { window.print(); });
  });
  var pd = document.getElementById('print-date');
  if (pd) pd.textContent = new Date().toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' });

  bindInputs(document);
  renderTriggers();
  applySituation();
})();
