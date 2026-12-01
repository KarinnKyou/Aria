(function () {
  var INK = '#e6e8ec', PINK = '#f0a6c6', LINE = '#1f2227';
  var FONT = '"JetBrains Mono",Consolas,monospace';
  var MIN_SLOTS = 28;
  var FIT_MS = 320;
  var cv = document.getElementById('cv');
  var stat = document.getElementById('stat');
  var ctx = cv.getContext('2d');
  var cursor = 0, turnNo = -1, view = [], count = 0, seenTurn = false;
  var done = false, doneAt = 0;

  function sizeCanvas() {
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var w = cv.clientWidth, h = 150;
    if (cv.width !== Math.round(w * dpr)) {
      cv.width = Math.round(w * dpr);
      cv.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    cv.style.height = h + 'px';
    return { w: w, h: h };
  }

  function entropy(top) {
    var ps = (top || []).map(function (t) { return t[1]; }).filter(function (v) { return v > 0; });
    if (ps.length < 2) return 0;
    var s = ps.reduce(function (a, b) { return a + b; }, 0) || 1;
    var e = -ps.reduce(function (a, p) { return a + (p / s) * Math.log(p / s); }, 0);
    return Math.min(1, e / Math.log(ps.length));
  }

  function draw() {
    var d = sizeCanvas(), w = d.w, h = d.h;
    ctx.clearRect(0, 0, w, h);
    var lw = 82, rh = h / 3, span = w - lw - 1;

    if (!view.length) {
      ctx.font = '11px "Segoe UI", system-ui, sans-serif';
      ctx.fillStyle = 'rgba(199,204,216,.26)';
      ctx.textAlign = 'center';
      ctx.fillText(seenTurn ? 'turn start…' : 'waiting for a turn', w / 2, h / 2);
      ctx.textAlign = 'left';
      return;
    }

    var n = view.length;
    var liveStep = span / Math.max(MIN_SLOTS - 1, n - 1);
    var fullStep = span / Math.max(1, n - 1);
    var step = liveStep;
    if (done) {
      var k = Math.min(1, (performance.now() - doneAt) / FIT_MS);
      k = 1 - Math.pow(1 - k, 3);
      step = liveStep + (fullStep - liveStep) * k;
    }

    ctx.strokeStyle = 'rgba(255,255,255,.032)';
    ctx.lineWidth = 1;
    for (var g = 0; g <= 4; g++) {
      var gx = lw + span * g / 4;
      ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, h); ctx.stroke();
    }

    var rows = [
      { n: 'SURPRISAL', v: view.map(function (t) { return Math.min(1, -Math.log10(Math.max(t.p, 1e-4)) / 2); }) },
      { n: 'INTERVAL', v: view.map(function (t, i) { return i ? Math.min(1, (t.ms - view[i - 1].ms) / 40) : 0; }) },
      { n: 'ENTROPY', v: view.map(function (t) { return entropy(t.top); }) }
    ];
    ctx.font = '700 9px ' + FONT;
    ctx.textBaseline = 'middle';
    ctx.textAlign = 'left';
    for (var r = 0; r < 3; r++) {
      var yc = rh * r + rh / 2;
      ctx.fillStyle = '#d5d9e0'; ctx.fillText(rows[r].n, 0, yc);
      ctx.strokeStyle = LINE; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(lw, yc); ctx.lineTo(w, yc); ctx.stroke();
      var last = rows[r].v[n - 1];
      ctx.strokeStyle = (r === 2 && last > 0.55) ? PINK : INK;
      ctx.lineWidth = 1.1;
      ctx.beginPath();
      for (var i = 0; i < n; i++) {
        var px = lw + i * step, py = yc - rows[r].v[i] * rh * 0.45;
        i ? ctx.lineTo(px, py) : ctx.moveTo(px, py);
      }
      ctx.stroke();
      var hx = lw + (n - 1) * step;
      ctx.fillStyle = PINK;
      ctx.beginPath(); ctx.arc(hx, yc - last * rh * 0.45, 1.7, 0, 7); ctx.fill();
    }
    ctx.strokeStyle = 'rgba(240,166,198,.42)';
    ctx.beginPath();
    var cx2 = lw + (n - 1) * step;
    ctx.moveTo(cx2, 0); ctx.lineTo(cx2, h); ctx.stroke();
  }

  function poll() {
    fetch('/scope/state?since=' + cursor, { cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d) return;
        if (d.turn_no !== turnNo || d.seq < cursor) {
          turnNo = d.turn_no;
          view = []; count = 0; cursor = 0; seenTurn = true; done = false;
          setTimeout(poll, 30);
          return;
        }
        if (d.tokens && d.tokens.length) {
          for (var i = 0; i < d.tokens.length; i++) { view.push(d.tokens[i]); count++; }
          cursor = d.seq;
        }
        if (d.done && !done) { done = true; doneAt = performance.now(); }
        var tps = (d.stats && d.stats.predicted_per_second) || 0;
        stat.textContent = count
          ? count + ' tok' + (tps ? ' · ' + tps + ' tok/s' : '') + (done ? ' · done' : ' · live')
          : (seenTurn ? 'turn start…' : 'waiting');
        draw();
      })
      .catch(function () { stat.textContent = 'backend unreachable'; });
  }

  window.addEventListener('resize', draw);
  setInterval(poll, 80);
  poll();
})();
