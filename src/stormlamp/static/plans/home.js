(function () {
  var SIT = 'stormlamp-situation', PREP = 'stormlamp_prep_v2';
  var sit, prep;
  try { sit = JSON.parse(localStorage.getItem(SIT) || 'null'); } catch (e) { sit = null; }
  try { prep = JSON.parse(localStorage.getItem(PREP) || 'null'); } catch (e) { prep = null; }
  sit = sit || {};
  var msg = document.getElementById('sit-saved');
  function getCounts() {
    var c = sit.counts || {};
    var defAdults = (prep && Number.isInteger(prep.adults)) ? Math.max(1, Math.min(20, prep.adults)) : 2;
    var defKids = (prep && Number.isInteger(prep.children)) ? Math.max(0, Math.min(20, prep.children)) : 0;
    var defDogs = (prep && Number.isInteger(prep.dogs)) ? Math.max(0, Math.min(10, prep.dogs)) : 0;
    return {
      adults: Number.isInteger(c.adults) ? Math.max(1, Math.min(20, c.adults)) : defAdults,
      children: Number.isInteger(c.children) ? Math.max(0, Math.min(20, c.children)) : defKids,
      dogs: Number.isInteger(c.dogs) ? Math.max(0, Math.min(10, c.dogs)) : defDogs
    };
  }
  function saveAll() {
    try { localStorage.setItem(SIT, JSON.stringify(sit)); } catch (e) {}
    try {
      var curPrep = JSON.parse(localStorage.getItem(PREP) || 'null');
      if (curPrep && typeof curPrep === 'object') {
        var c = getCounts();
        curPrep.adults = c.adults;
        curPrep.children = c.children;
        curPrep.dogs = c.dogs;
        if (sit.home === 'apartment' || sit.home === 'highrise') curPrep.dwelling = 'apartment';
        else if (sit.home === 'house') curPrep.dwelling = 'house';
        localStorage.setItem(PREP, JSON.stringify(curPrep));
      }
    } catch (e) {}
    document.dispatchEvent(new CustomEvent('stormlamp-situation', { detail: sit }));
    if (msg) msg.textContent = 'Saved.';
  }
  function paint() {
    document.querySelectorAll('.opt').forEach(function (b) {
      var q = b.getAttribute('data-q'), v = b.getAttribute('data-v');
      var cur = sit[q];
      var on = Array.isArray(cur) ? cur.indexOf(v) !== -1 : cur === v;
      b.setAttribute('aria-pressed', String(!!on));
    });
    var c = getCounts();
    document.querySelectorAll('input[data-cnt]').forEach(function (inp) {
      var k = inp.getAttribute('data-cnt');
      if (document.activeElement !== inp) inp.value = String(c[k]);
    });
    var hotOn = Array.isArray(sit.weather) && sit.weather.indexOf('hot') !== -1;
    document.querySelectorAll('[data-sit-show="hot"]').forEach(function (el) {
      el.classList.toggle('hidden-by-sit', !hotOn);
    });
  }
  document.querySelectorAll('.opt').forEach(function (b) {
    b.addEventListener('click', function () {
      var q = b.getAttribute('data-q'), v = b.getAttribute('data-v');
      var c = getCounts();
      if (b.getAttribute('data-multi') === '1') {
        var arr = Array.isArray(sit[q]) ? sit[q] : [];
        var i = arr.indexOf(v);
        if (i === -1) {
          if (v === 'mild') arr = [];
          else arr = arr.filter(function (x) { return x !== 'mild'; });
          arr.push(v);
          if (q === 'household' && v === 'children' && c.children === 0) c.children = 1;
          if (q === 'household' && v === 'pets' && c.dogs === 0) c.dogs = 1;
        } else {
          arr.splice(i, 1);
          if (q === 'household' && v === 'children') c.children = 0;
          if (q === 'household' && v === 'pets') c.dogs = 0;
        }
        sit[q] = arr;
      } else {
        sit[q] = sit[q] === v ? '' : v;
      }
      sit.counts = c;
      saveAll();
      paint();
    });
  });
  document.querySelectorAll('input[data-cnt]').forEach(function (inp) {
    var syncCnt = function () {
      var k = inp.getAttribute('data-cnt');
      var raw = parseInt(inp.value, 10);
      if (isNaN(raw)) return;
      var minV = k === 'adults' ? 1 : 0;
      var maxV = k === 'dogs' ? 10 : 20;
      var v = Math.max(minV, Math.min(maxV, raw));
      var c = getCounts();
      c[k] = v;
      sit.counts = c;
      var hh = Array.isArray(sit.household) ? sit.household.slice() : [];
      if (k === 'children') {
        if (v > 0 && hh.indexOf('children') === -1) hh.push('children');
        else if (v === 0) hh = hh.filter(function (x) { return x !== 'children'; });
        sit.household = hh;
      } else if (k === 'dogs') {
        if (v > 0 && hh.indexOf('pets') === -1) hh.push('pets');
        else if (v === 0 && !(prep && prep.cats > 0)) hh = hh.filter(function (x) { return x !== 'pets'; });
        sit.household = hh;
      }
      saveAll();
      paint();
    };
    inp.addEventListener('input', syncCnt);
    inp.addEventListener('change', function () {
      syncCnt();
      var c = getCounts();
      inp.value = String(c[inp.getAttribute('data-cnt')]);
    });
  });
  paint();
  // Numbered source notes sit in a folded list: open it when a note number is followed.
  function openNotes(hash) {
    var t = hash && hash.length > 1 && document.getElementById(hash.slice(1));
    var d = t && t.closest('details');
    if (d) d.open = true;
  }
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('sup.fn a');
    if (a) openNotes(a.getAttribute('href'));
  });
  openNotes(location.hash);
})();
