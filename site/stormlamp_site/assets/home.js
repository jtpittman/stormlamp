(function () {
  var SIT = 'stormlamp-situation';
  var sit;
  try { sit = JSON.parse(localStorage.getItem(SIT) || 'null'); } catch (e) { sit = null; }
  sit = sit || {};
  var msg = document.getElementById('sit-saved');
  function paint() {
    document.querySelectorAll('.opt').forEach(function (b) {
      var q = b.getAttribute('data-q'), v = b.getAttribute('data-v');
      var cur = sit[q];
      var on = Array.isArray(cur) ? cur.indexOf(v) !== -1 : cur === v;
      b.setAttribute('aria-pressed', String(!!on));
    });
  }
  document.querySelectorAll('.opt').forEach(function (b) {
    b.addEventListener('click', function () {
      var q = b.getAttribute('data-q'), v = b.getAttribute('data-v');
      if (b.getAttribute('data-multi') === '1') {
        var arr = Array.isArray(sit[q]) ? sit[q] : [];
        var i = arr.indexOf(v);
        if (i === -1) {
          if (v === 'mild') arr = [];
          else arr = arr.filter(function (x) { return x !== 'mild'; });
          arr.push(v);
        } else arr.splice(i, 1);
        sit[q] = arr;
      } else {
        sit[q] = sit[q] === v ? '' : v;
      }
      try { localStorage.setItem(SIT, JSON.stringify(sit)); } catch (e) {}
      document.dispatchEvent(new CustomEvent('stormlamp-situation', { detail: sit }));
      paint();
      if (msg) msg.textContent = 'Saved. Your stay and leave plans now show the parts for your household.';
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
