(function () {
  var household = window.StormlampHousehold;
  var sit = household.read().sit;
  var msg = document.getElementById('sit-saved');
  var petNote = document.getElementById('pet-count-note');
  function saveAll(clearPets) {
    var ok = household.saveHome(sit);
    petNote.hidden = !(clearPets && sit.household.includes('pets'));
    if (msg) msg.textContent = ok ? 'Saved.' : 'This browser could not save your changes.';
  }
  function paint() {
    document.querySelectorAll('.opt').forEach(function (b) {
      var q = b.getAttribute('data-q'), v = b.getAttribute('data-v');
      var cur = sit[q];
      var on = Array.isArray(cur) ? cur.indexOf(v) !== -1 : cur === v;
      b.setAttribute('aria-pressed', String(!!on));
    });
    var c = sit.counts;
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
      var c = sit.counts;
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
      saveAll(q === 'household' && v === 'pets' && !sit.household.includes('pets'));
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
      var c = sit.counts;
      c[k] = v;
      saveAll();
      paint();
    };
    inp.addEventListener('input', syncCnt);
    inp.addEventListener('change', function () {
      syncCnt();
      var c = sit.counts;
      inp.value = String(c[inp.getAttribute('data-cnt')]);
    });
  });
  household.watch(function () {
    sit = household.read().sit;
    petNote.hidden = true;
    paint();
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
