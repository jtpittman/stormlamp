(function () {
  var page = document.body.getAttribute('data-plan');
  var KEY = 'stormlamp-plan-' + page, SIT = 'stormlamp-situation';
  var LABELS = __LABELS__;
  function load(k) { try { return JSON.parse(localStorage.getItem(k) || 'null'); } catch (e) { return null; } }
  // Old plans stored one JSON object. New edits override individual entries so
  // two tabs updating different fields never replace each other's answers.
  var prefix = KEY + '/';
  function readPlan() {
    var old = load(KEY) || {};
    var result = {checks: old.checks || {}, fields: old.fields || {},
      triggers: old.triggers || [], custom: old.custom || []};
    try {
      for (var i = 0; i < localStorage.length; i++) {
        var key = localStorage.key(i);
        if (!key || !key.startsWith(prefix)) continue;
        var path = key.slice(prefix.length).split('/');
        var value = load(key);
        if (path[0] === 'checks' || path[0] === 'fields') result[path[0]][path[1]] = value;
        else if (path[0] === 'triggers' || path[0] === 'custom') result[path[0]] = value;
      }
    } catch (e) {}
    return result;
  }
  var state = readPlan();
  function write(key, value) {
    try { localStorage.setItem(prefix + key, JSON.stringify(value)); } catch (e) {}
  }
  function clearAgreement() {
    state.checks.triggers_agreed = false;
    write('checks/triggers_agreed', false);
    var checkbox = document.querySelector('[data-k="triggers_agreed"]');
    if (checkbox) checkbox.checked = false;
  }
  function saveTriggers(group) {
    write(group, state[group]);
    clearAgreement();
    renderTriggers();
  }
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
  function splitKeys(raw) {
    return (raw || '').split(',').map(function (s) { return s.trim(); }).filter(Boolean);
  }
  function hasSavedAnswer(el) {
    return Array.from(el.querySelectorAll('[data-f], [data-k]')).some(function (input) {
      return input.dataset.f ? !!(state.fields[input.dataset.f] || '').trim() : !!state.checks[input.dataset.k];
    });
  }
  function applySituation() {
    var p = picked();
    document.querySelectorAll('[data-show]').forEach(function (el) {
      var keys = splitKeys(el.getAttribute('data-show'));
      var matched = keys.filter(function (k) { return p.indexOf(k) !== -1; });
      var ok = showAll || matched.length > 0;
      el.classList.toggle('hidden-by-sit', !ok && !hasSavedAnswer(el));
      var pickTag = el.querySelector('.ic > .tag.pick');
      if (pickTag) {
        var labelKeys = matched.length ? matched : keys;
        var names = labelKeys.map(function (k) { return (LABELS[k] || k).toLowerCase(); });
        pickTag.textContent = 'You picked ' + names.join(' or ');
      }
    });
    document.querySelectorAll('[data-hide]').forEach(function (el) {
      if (el.hasAttribute('data-show')) return;
      var keys = splitKeys(el.getAttribute('data-hide'));
      var hide = !showAll && keys.some(function (k) { return p.indexOf(k) !== -1; });
      el.classList.toggle('hidden-by-sit', hide && !hasSavedAnswer(el));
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
    var waterInp = document.getElementById('f-water_amount');
    if (waterInp) {
      var prep = load('stormlamp_prep_v2');
      var c = (sit && sit.counts) || prep;
      if (c && Number.isInteger(c.adults)) {
        var eaters = Math.max(1, c.adults) + (c.children || 0);
        var perDay = eaters * (p.indexOf('hot') !== -1 ? 1.5 : 1.0)
          + (p.indexOf('baby') !== -1 ? 0.25 : 0)
          + ((c.dogs || 0) * 45 + ((prep && prep.cats) || 0) * 10) / 128;
        var gal14 = Math.ceil(perDay * 14);
        waterInp.placeholder = 'For example: ' + gal14 + ' gallons (14 days for us)';
      }
    }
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
      } else if (id !== 'where') {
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
      if (cb.dataset.bound) return;
      cb.dataset.bound = '1';
      cb.addEventListener('change', function () {
        state.checks[k] = cb.checked;
        write('checks/' + k, cb.checked);
        progress();
      });
    });
    root.querySelectorAll('input[data-f]').forEach(function (inp) {
      var k = inp.getAttribute('data-f');
      inp.value = state.fields[k] || '';
      var pv = document.querySelector('[data-pv="' + k + '"]');
      var sync = function () {
        if (pv) { var v = inp.value.trim(); pv.textContent = v || 'Not decided'; pv.classList.toggle('unset', !v); }
      };
      sync();
      if (inp.dataset.bound) return;
      inp.dataset.bound = '1';
      inp.addEventListener('input', function () {
        state.fields[k] = inp.value;
        write('fields/' + k, inp.value);
        if (inp.closest('#our-triggers')) clearAgreement();
        sync();
        progress();
      });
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
      rm.addEventListener('click', function () { state.triggers = state.triggers.filter(function (x) { return x !== id; }); saveTriggers('triggers'); });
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
      rm.addEventListener('click', function () { state.custom.splice(i, 1); saveTriggers('custom'); });
      row.appendChild(t); row.appendChild(rm); li.appendChild(row); list.appendChild(li);
    });
    if (!n) {
      var li0 = document.createElement('li'); li0.className = 'empty screen-only';
      li0.textContent = 'No triggers yet. Add them from the list below, or write your own.';
      list.appendChild(li0);
      var paper = document.createElement('li');
      paper.className = 'print-only write-trigger';
      var lead = document.createElement('p'); lead.className = 'wt-lead';
      lead.textContent = 'We’ll leave when…';
      paper.appendChild(lead);
      [1, 2, 3].forEach(function (num) {
        var ln = document.createElement('div'); ln.className = 'wt-line'; ln.textContent = num + '.';
        paper.appendChild(ln);
      });
      var ex = document.createElement('p'); ex.className = 'wt-ex';
      ex.textContent = 'Examples: officials order evacuation · two days without water or sewer · home below 50°F (10°C) · power out more than two weeks.';
      paper.appendChild(ex);
      list.appendChild(paper);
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
      saveTriggers('triggers');
    });
  });
  var own = document.getElementById('own-trigger'), ownBtn = document.getElementById('own-trigger-add');
  var ownMsg = document.getElementById('own-trigger-msg'), ownTimer = null;
  if (own && ownBtn) {
    var addOwn = function () {
      var v = own.value.trim(); if (!v) return;
      state.custom.push(v); own.value = ''; saveTriggers('custom');
      if (ownMsg) {
        ownMsg.textContent = 'Added to Our triggers above ✓';
        if (ownTimer) clearTimeout(ownTimer);
        ownTimer = setTimeout(function () { ownMsg.textContent = ''; }, 3000);
      }
    };
    ownBtn.addEventListener('click', addOwn);
    own.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); addOwn(); } });
  }
  document.querySelectorAll('.jump a').forEach(function (a) {
    a.addEventListener('click', function () {
      var d = a.closest('details'); if (d) d.open = false;
    });
  });

  // The offline copy has the situation questions on this page; they announce each change.
  document.addEventListener('stormlamp-situation', function (e) { sit = e.detail; applySituation(); });
  var sa = document.getElementById('show-all');
  if (sa) sa.addEventListener('click', function () { showAll = !showAll; applySituation(); });
  document.querySelectorAll('[data-print]').forEach(function (b) {
    b.addEventListener('click', function () { window.print(); });
  });
  var pd = document.getElementById('print-date');
  if (pd) pd.textContent = new Date().toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' });

  window.addEventListener('storage', function (event) {
    if (!event.key || event.key === SIT) sit = load(SIT);
    if (!event.key || event.key === KEY || event.key.startsWith(prefix)) {
      state = readPlan();
      bindInputs(document);
      if (!event.key || event.key === KEY || event.key === prefix + 'triggers' || event.key === prefix + 'custom') {
        renderTriggers();
      }
    }
    applySituation();
  });
  bindInputs(document);
  renderTriggers();
  applySituation();
})();
