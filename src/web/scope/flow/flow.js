(function () {
  var INK = '#e6e8ec', DIM = '#9a9ea7', FAINT = '#4a4e56', LINE = '#22252b';
  var ACC = '#f0a6c6', COLD = '#96c5e8';
  var FONT = '"JetBrains Mono",Consolas,monospace';
  var cursor = 0, turnNo = -1, tokens = [], data = {};

  function cv(id) { var c = document.getElementById(id); return c; }
  function ctxOf(c) {
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var w = c.clientWidth, h = +c.getAttribute('height');
    if (c.width !== Math.round(w * dpr)) {
      c.width = Math.round(w * dpr); c.height = Math.round(h * dpr);
      var x = c.getContext('2d'); x.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    c.style.height = h + 'px';
    return { x: c.getContext('2d'), w: w, h: h };
  }
  function label(x, t, color, size, weight) {
    x.font = (weight || 700) + ' ' + (size || 9) + 'px ' + FONT;
    x.fillStyle = color || DIM;
    x.textBaseline = 'middle';
    x.fillText(t, 0, 0);
  }

  function drawTime() {
    var c = cv('cTime'), o = ctxOf(c), x = o.x, w = o.w, h = o.h;
    x.clearRect(0, 0, w, h);
    var ph = data.phases || {};
    var keys = ['received', 'composed', 'first_token', 'generated', 'speech_start', 'done'];
    var shown = keys.filter(function (k) { return ph[k] != null; });
    if (!shown.length) { x.font = '11px system-ui'; x.fillStyle = FAINT; x.textAlign = 'center';
      x.fillText('等待一轮对话', w / 2, h / 2); x.textAlign = 'left'; return; }
    var end = Math.max.apply(null, shown.map(function (k) { return ph[k]; })) || 1;
    var span = Math.max(600, end * 1.06);
    var y0 = 26, barH = 16, lw = 0;

    var ticks = 6;
    x.strokeStyle = LINE; x.lineWidth = 1;
    x.beginPath(); x.moveTo(lw, y0 + barH / 2); x.lineTo(w, y0 + barH / 2); x.stroke();
    for (var i = 0; i <= ticks; i++) {
      var tx = lw + (w - lw) * i / ticks;
      x.strokeStyle = 'rgba(255,255,255,.06)';
      x.beginPath(); x.moveTo(tx, y0 + barH / 2 - 4); x.lineTo(tx, y0 + barH / 2 + 4); x.stroke();
      x.font = '700 8px ' + FONT; x.fillStyle = FAINT;
      x.fillText(Math.round(span * i / ticks) + 'ms', Math.min(tx, w - 30), y0 + barH + 12);
    }
    var prev = 0;
    var names = ['received', 'composed', 'first_token', 'generated', 'speech_start'];
    var shades = ['#1a1d22', '#23272e', '#2c313a', '#3a4049', '#4a515c'];
    names.forEach(function (k, i) {
      var t = ph[k];
      if (t == null) return;
      var x0 = lw + (prev / span) * (w - lw), x1 = lw + (t / span) * (w - lw);
      x.fillStyle = shades[i % shades.length];
      x.fillRect(x0, y0, Math.max(1, x1 - x0), barH);
      prev = t;
    });
    shown.forEach(function (k, i) {
      var tx = lw + (ph[k] / span) * (w - lw);
      x.fillStyle = ACC; x.fillRect(tx - .5, y0 - 6, 1.4, barH + 12);
      x.save(); x.translate(Math.min(tx + 3, w - 92), y0 - 10 - (i % 2) * 11);
      label(x, k.replace('_', ' ') + ' ' + Math.round(ph[k]), COLD, 8, 700);
      x.restore();
    });
  }

  function drawBudget() {
    var c = cv('cBudget'), o = ctxOf(c), x = o.x, w = o.w, h = o.h;
    x.clearRect(0, 0, w, h);
    var p = data.prompt || {};
    var seg = p.segments || {};
    var budget = p.budget || 4400;
    var order = ['persona', 'scene', 'memory', 'recent', 'history', 'clock', 'question'];
    var used = 0, y0 = 18, barH = 20;
    var colors = ['#4a515c', '#3d4450', '#96c5e8', '#2f5d78', '#22272f', '#1a1e24', '#f0a6c6'];
    var sum = 0;
    order.forEach(function (k) { sum += seg[k] || 0; });
    if (!sum) { x.font = '11px system-ui'; x.fillStyle = FAINT; x.textAlign = 'center';
      x.fillText('等待一轮对话', w / 2, h / 2); x.textAlign = 'left'; return; }
    var px = 0;
    order.forEach(function (k, i) {
      var v = seg[k] || 0;
      if (!v) return;
      var bw = (v / budget) * w;
      x.fillStyle = colors[i % colors.length];
      x.fillRect(px, y0, Math.max(0.8, bw - 1), barH);
      if (bw > 34) {
        x.save(); x.translate(px + 4, y0 + barH / 2);
        label(x, k + ' ' + v, '#0a0b0d', 8, 800); x.restore();
      }
      px += bw;
    });
    x.fillStyle = '#141619';
    x.fillRect(px, y0, Math.max(0, w - px), barH);
    x.strokeStyle = LINE; x.lineWidth = 1;
    x.strokeRect(0.5, y0 + .5, w - 1, barH);
    document.getElementById('capBudget').textContent =
      '用了 ' + sum + ' / ' + budget + ' token（' +
      (100 * sum / budget).toFixed(1) + '%）· 会话上下文上限 32768';
  }

  function drawMem() {
    var c = cv('cMem'), o = ctxOf(c), x = o.x, w = o.w, h = o.h;
    x.clearRect(0, 0, w, h);
    var m = data.memory || {};
    var blocks = m.blocks || [];
    if (!blocks.length) { x.font = '11px system-ui'; x.fillStyle = FAINT; x.textAlign = 'center';
      x.fillText('本次没有触发检索', w / 2, h / 2); x.textAlign = 'left'; return; }
    var y = 6;
    blocks.forEach(function (b) {
      x.save(); x.translate(0, y + 5);
      label(x, (b.label || '').slice(0, 22), DIM, 8, 700); x.restore();
      x.save(); x.translate(0, y + 16);
      label(x, '候选 ' + b.candidates + ' → 注入 ' + b.injected + '，丢 ' + b.dropped,
            FAINT, 8, 700); x.restore();
      var cols = Math.min(b.candidates, 60), cw = Math.max(4, Math.min(9, w / Math.max(cols, 1)));
      for (var i = 0; i < cols; i++) {
        var cx = i * cw;
        x.fillStyle = i < Math.min(b.injected, cols) ? COLD : '#23262c';
        x.fillRect(cx, y + 26, cw - 1.6, 7);
      }
      y += 44;
    });
  }

  function drawStats() {
    var c = cv('cStats'), o = ctxOf(c), x = o.x, w = o.w, h = o.h;
    x.clearRect(0, 0, w, h);
    var st = data.stats || {};
    var items = [
      ['GEN TOKENS', data.total || 0, ''],
      ['DECODE', (st.predicted_per_second || 0) + ' tok/s', ''],
      ['PREFILL', (st.prompt_per_second || 0) + ' tok/s', ''],
      ['PROMPT', (st.prompt_n || 0) + ' tok', ''],
      ['SPEECH', (data.speech && data.speech.sentences) ? (data.speech.sentences + ' 句 / ' +
        (data.speech.audio_ms / 1000).toFixed(1) + 's') : '—', '']
    ];
    var rh = Math.min(17, (h - 6) / items.length);
    items.forEach(function (it, i) {
      var y = 4 + i * rh;
      x.save(); x.translate(0, y + rh / 2);
      label(x, it[0], FAINT, 8, 700); x.restore();
      x.save(); x.translate(w, y + rh / 2);
      x.textAlign = 'right';
      label(x, String(it[1]), INK, 10, 800);
      x.textAlign = 'left'; x.restore();
    });
    document.getElementById('capStats').textContent =
      '模型 ' + ((data.turn_id || '').slice(0, 0) || 'Qwen3.5-9B-Q4_K_M') + ' · 观测为只读旁路';
  }

  function drawMatrix() {
    var c = cv('cMat'), o = ctxOf(c), x = o.x, w = o.w, h = o.h;
    x.clearRect(0, 0, w, h);
    if (!tokens.length) { x.font = '11px system-ui'; x.fillStyle = FAINT; x.textAlign = 'center';
      x.fillText('等待一轮对话', w / 2, h / 2); x.textAlign = 'left'; return; }
    var lw = 30, rows = 8, cw = Math.min(26, (w - lw) / Math.max(tokens.length, 1));
    var ch = (h - 4) / rows;
    for (var r = 0; r < rows; r++) {
      x.save(); x.translate(0, 2 + r * ch + ch / 2);
      label(x, '#' + (r + 1), FAINT, 7.5, 700); x.restore();
    }
    for (var i = 0; i < tokens.length; i++) {
      var t = tokens[i], top = t.top || [];
      for (var r = 0; r < rows; r++) {
        var p = top[r] ? top[r][1] : 0;
        var a = r === 0 ? 0.18 + 0.82 * p : 0.05 + 0.95 * Math.pow(p, 0.75);
        if (!top[r]) a = 0.02;
        x.fillStyle = r === 0 ? 'rgba(230,232,236,' + a.toFixed(3) + ')'
                              : 'rgba(150,197,232,' + a.toFixed(3) + ')';
        x.fillRect(lw + i * cw, 2 + r * ch, Math.max(1, cw - 1.2), Math.max(1, ch - 1.2));
      }
    }
    var hx = lw + (tokens.length - 1) * cw + cw;
    x.fillStyle = 'rgba(240,166,198,.6)';
    x.fillRect(hx, 0, 1.2, h);
  }

  function drawFork() {
    var c = cv('cFork'), o = ctxOf(c), x = o.x, w = o.w, h = o.h;
    x.clearRect(0, 0, w, h);
    var forks = tokens.filter(function (t) { return t.p < 0.5; })
                      .sort(function (a, b) { return a.p - b.p; }).slice(0, 6);
    if (!forks.length) { x.font = '11px system-ui'; x.fillStyle = FAINT; x.textAlign = 'center';
      x.fillText('这一轮没有 p < 0.5 的 token（模型很确定）', w / 2, h / 2); x.textAlign = 'left';
      document.getElementById('capFork').textContent = '—'; return; }
    var rh = h / forks.length;
    forks.forEach(function (t, i) {
      var y = i * rh;
      x.fillStyle = i % 2 ? '#0f1114' : '#12141a';
      x.fillRect(0, y, w, rh - 2);
      x.save(); x.translate(8, y + rh / 2 - 2);
      x.font = '800 10px ' + FONT; x.fillStyle = ACC;
      x.fillText(JSON.stringify(t.t).replace(/"/g, ''), 0, 0);
      x.font = '700 8px ' + FONT; x.fillStyle = FAINT;
      x.fillText('#' + t.i + '  p=' + t.p.toFixed(3), 120, 0);
      var alt = (t.top || []).filter(function (a) { return a[0] !== t.t; }).slice(0, 3).map(function (a) {
        return a[0] + ' ' + a[1].toFixed(2);
      }).join('   ');
      x.font = '700 8.5px ' + FONT; x.fillStyle = DIM;
      x.fillText(alt, 230, 0);
      x.restore();
    });
    document.getElementById('capFork').textContent =
      '共 ' + tokens.filter(function (t) { return t.p < 0.5; }).length + ' 个分叉点，显示最低的 6 个';
  }

  function drawAll() {
    drawTime(); drawBudget(); drawMem(); drawStats(); drawMatrix(); drawTree(); drawFork();
  }

  function drawTree() {
    var c = cv('cTree'), o = ctxOf(c), x = o.x, w = o.w, h = o.h;
    x.clearRect(0, 0, w, h);
    if (!tokens.length) {
      x.font = '11px system-ui'; x.fillStyle = FAINT; x.textAlign = 'center';
      x.fillText('等待一轮对话', w / 2, h / 2); x.textAlign = 'left'; return;
    }
    var n = tokens.length, lw = 10, rw = 10, yT = Math.round(h / 2);
    var xOf = function (i) { return lw + (n <= 1 ? 0 : i * (w - lw - rw) / (n - 1)); };

    x.strokeStyle = '#2b2f36'; x.lineWidth = 3;
    x.beginPath(); x.moveTo(xOf(0), yT); x.lineTo(xOf(n - 1), yT); x.stroke();

    for (var i = 0; i < n; i++) {
      var f = tokens[i].p < 0.5;
      x.fillStyle = f ? ACC : '#5a606b';
      x.beginPath(); x.arc(xOf(i), yT, f ? 2.6 : 1.4, 0, 7); x.fill();
    }

    var forks = tokens.map(function (t, k) { return { t: t, k: k }; })
                      .filter(function (o2) { return o2.t.p < 0.5; });
    forks.forEach(function (o2, idx) {
      var t = o2.t, px = xOf(o2.k);
      var side = idx % 2 === 0 ? -1 : 1;
      var len = 34 + 96 * (1 - Math.min(1, t.p / 0.5));
      var tipY = yT + side * len;
      x.strokeStyle = 'rgba(150,197,232,.55)'; x.lineWidth = 1;
      x.beginPath();
      x.moveTo(px, yT + side * 4);
      x.lineTo(px + 5, tipY);
      x.stroke();
      x.strokeStyle = 'rgba(240,166,198,.75)'; x.lineWidth = 1;
      x.beginPath();
      x.moveTo(px + 1, tipY - 3); x.lineTo(px + 9, tipY + 3);
      x.moveTo(px + 1, tipY + 3); x.lineTo(px + 9, tipY - 3);
      x.stroke();
      var alts = (t.top || []).filter(function (a) { return a[0] !== t.t; }).slice(0, 2)
                  .map(function (a) { return JSON.stringify(a[0]).replace(/"/g, '') + ' ' + a[1].toFixed(2); });
      x.save();
      x.translate(px + 10, tipY + side * 2);
      x.rotate(side < 0 ? -Math.PI / 4 : Math.PI / 4);
      x.font = '800 8.5px ' + FONT;
      x.fillStyle = ACC;
      x.fillText(JSON.stringify(t.t).replace(/"/g, ''), 0, side < 0 ? -2 : 8);
      x.font = '700 8px ' + FONT;
      x.fillStyle = 'rgba(150,197,232,.85)';
      x.fillText(alts.join('  '), 0, side < 0 ? -12 : 18);
      x.restore();
    });

    x.font = '700 8px ' + FONT;
    var cap = 'trunk = ' + n + ' tokens · branches = ' + forks.length + ' 个 p<0.5 的断枝';
    var cw2 = x.measureText(cap).width + 10;
    x.fillStyle = '#0d0e11'; x.fillRect(0, 0, cw2, 18);
    x.fillStyle = FAINT; x.textAlign = 'left';
    x.fillText(cap, 5, 11);
  }

  function drawFork() {
    var c = cv('cFork');
    var forks = tokens.filter(function (t) { return t.p < 0.5; })
                      .sort(function (a, b) { return a.p - b.p; });
    var shown = forks.slice(0, 40);
    var rh = 18;
    var need = Math.max(96, shown.length * rh + 4);
    if (+c.getAttribute('height') !== need) c.setAttribute('height', need);
    var o = ctxOf(c), x = o.x, w = o.w, h = o.h;
    x.clearRect(0, 0, w, h);
    if (!shown.length) {
      x.font = '11px system-ui'; x.fillStyle = FAINT; x.textAlign = 'center';
      x.fillText('这一轮没有 p < 0.5 的 token（模型很确定）', w / 2, h / 2); x.textAlign = 'left';
      document.getElementById('capFork').textContent = '—'; return;
    }
    shown.forEach(function (t, i) {
      var y = i * rh;
      if (i % 2) { x.fillStyle = '#0f1114'; x.fillRect(0, y, w, rh - 1); }
      x.save(); x.translate(8, y + rh / 2);
      x.font = '800 10px ' + FONT; x.fillStyle = ACC;
      var word = JSON.stringify(t.t).replace(/"/g, '');
      x.fillText(word, 0, 0);
      var ww = x.measureText(word).width;
      x.font = '700 8px ' + FONT; x.fillStyle = FAINT;
      x.fillText('#' + t.i + '  p=' + t.p.toFixed(3), Math.max(150, ww + 14), 0);
      var alts = (t.top || []).filter(function (a) { return a[0] !== t.t; }).slice(0, 3)
                  .map(function (a) { return JSON.stringify(a[0]).replace(/"/g, '') + ' ' + a[1].toFixed(2); });
      x.font = '700 8.5px ' + FONT; x.fillStyle = DIM;
      x.fillText(alts.join('   '), 300, 0);
      x.restore();
    });
    document.getElementById('capFork').textContent =
      '共 ' + forks.length + ' 个 p < 0.5 的分叉点' +
      (forks.length > shown.length ? '（显示 40 个）' : '，全部列出');
  }

  function poll() {
    fetch('/scope/state?since=' + cursor, { cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d) return;
        if (d.turn_no !== turnNo || d.seq < cursor) {
          turnNo = d.turn_no; tokens = []; cursor = 0; setTimeout(poll, 30); return;
        }
        if (d.tokens && d.tokens.length) {
          for (var i = 0; i < d.tokens.length; i++) tokens.push(d.tokens[i]);
          cursor = d.seq;
        }
        data = d;
        document.getElementById('meta').textContent =
          (d.turn_id || 'turn') + ' · ' + tokens.length + ' tok' + (d.done ? ' · done' : ' · live');
        drawAll();
      })
      .catch(function () { document.getElementById('meta').textContent = 'backend unreachable'; });
  }

  var hoverX = null;
  function drawTree() {
    var c = cv('cTree'), o = ctxOf(c), x = o.x, w = o.w, h = o.h;
    x.clearRect(0, 0, w, h);
    if (!tokens.length) {
      x.font = '11px system-ui'; x.fillStyle = FAINT; x.textAlign = 'center';
      x.fillText('等待一轮对话', w / 2, h / 2); x.textAlign = 'left'; return;
    }
    var n = tokens.length, lw = 12, rw = 12, yT = Math.round(h / 2);
    var xOf = function (i) { return lw + (n <= 1 ? 0 : i * (w - lw - rw) / (n - 1)); };
    var step = (w - lw - rw) / Math.max(1, n - 1);

    var bh = 9;
    for (var i = 0; i < n; i++) {
      var t = tokens[i];
      var certainty = Math.min(1, Math.max(0, (t.p - 0.02) / 0.98));
      x.fillStyle = 'rgba(230,232,236,' + (0.12 + 0.78 * Math.pow(certainty, 0.6)).toFixed(3) + ')';
      var bw = Math.max(1.2, step * 0.72);
      x.fillRect(xOf(i) - bw / 2, yT - bh / 2, bw, bh);
    }

    var forks = tokens.map(function (t, k) { return { t: t, k: k }; })
                      .filter(function (o2) { return o2.t.p < 0.5; });
    var maxAlt = 0.01;
    forks.forEach(function (o2) {
      ((o2.t.top || []).slice(0, 4)).forEach(function (a) {
        if (a[0] !== o2.t.t) maxAlt = Math.max(maxAlt, a[1]);
      });
    });
    forks.forEach(function (o2, idx) {
      var t = o2.t, px = xOf(o2.k);
      var side = idx % 2 === 0 ? -1 : 1;
      var alts = (t.top || []).filter(function (a) { return a[0] !== t.t; }).slice(0, 3);
      alts.forEach(function (a, j) {
        var pr = a[1];
        var len = 16 + 112 * Math.pow(Math.min(1, pr / Math.max(maxAlt, 0.01)), 0.85);
        var spread = (j - (alts.length - 1) / 2) * 0.26;
        var ang = side * Math.PI / 2 + spread;
        var x0 = px, y0 = yT + side * (bh / 2 + 2);
        var x1 = x0 + Math.cos(ang) * len, y1 = y0 + Math.sin(ang) * len;
        x.strokeStyle = 'rgba(150,197,232,' + (0.18 + 0.62 * Math.pow(pr, 0.7)).toFixed(3) + ')';
        x.lineWidth = pr > 0.25 ? 1.3 : 0.9;
        x.beginPath(); x.moveTo(x0, y0); x.lineTo(x1, y1); x.stroke();
        var nx = Math.cos(ang + Math.PI / 2), ny = Math.sin(ang + Math.PI / 2);
        x.strokeStyle = 'rgba(240,166,198,.5)'; x.lineWidth = 1;
        x.beginPath();
        x.moveTo(x1 - nx * 2.6, y1 - ny * 2.6);
        x.lineTo(x1 + nx * 2.6, y1 + ny * 2.6);
        x.stroke();
      });
    });

    if (hoverX !== null) {
      var k2 = Math.round((hoverX - lw) / Math.max(0.001, step));
      k2 = Math.max(0, Math.min(n - 1, k2));
      var tt = tokens[k2];
      if (tt && tt.p < 0.5) {
        var alts2 = (tt.top || []).filter(function (a) { return a[0] !== tt.t; }).slice(0, 3);
        var lines = [[JSON.stringify(tt.t).replace(/"/g, '') + '   p=' + tt.p.toFixed(3),
                      'rgba(240,166,198,0.95)']];
        alts2.forEach(function (a) {
          lines.push([JSON.stringify(a[0]).replace(/"/g, '') + '   ' + a[1].toFixed(3),
                      'rgba(199,204,216,0.8)']);
        });
        var bw2 = 168, bh2 = 10 + lines.length * 13;
        var bx = Math.min(w - bw2 - 6, Math.max(6, xOf(k2) + 10));
        var by = yT + 16 > h / 2 ? yT - bh2 - 14 : yT + 14;
        by = Math.max(4, Math.min(h - bh2 - 4, by));
        x.fillStyle = 'rgba(10,11,13,.96)';
        x.fillRect(bx, by, bw2, bh2);
        x.strokeStyle = 'rgba(150,197,232,.4)'; x.lineWidth = 1;
        x.strokeRect(bx + .5, by + .5, bw2 - 1, bh2 - 1);
        lines.forEach(function (l, i2) {
          x.font = (i2 ? '700 9px ' : '800 9.5px ') + FONT;
          x.fillStyle = l[1];
          x.fillText(l[0], bx + 7, by + 12 + i2 * 13);
        });
        x.fillStyle = 'rgba(240,166,198,.9)';
        x.fillRect(xOf(k2) - 1, yT - bh / 2 - 5, 2, bh + 10);
      }
    }

    x.font = '700 8px ' + FONT;
    var cap = '主线 ' + n + ' token · 概率扇 ' + forks.length + ' 处 · 扇叶长度 ∝ 候选概率 · 悬挂查看候选词';
    var cw2 = x.measureText(cap).width + 10;
    x.fillStyle = '#0d0e11'; x.fillRect(0, 0, cw2, 18);
    x.fillStyle = FAINT; x.textAlign = 'left';
    x.fillText(cap, 5, 11);
  }

  canvasHover('cTree', function (ev, rect) { hoverX = ev.clientX - rect.left; drawTree(); });
  canvasHover('cTree', null, true);


  function canvasHover(id, fn, leaveOnly) {
    var c = cv(id);
    if (leaveOnly) {
      c.addEventListener('mouseleave', function () { hoverX = null; drawTree(); });
      return;
    }
    c.addEventListener('mousemove', function (ev) {
      fn(ev, c.getBoundingClientRect());
    });
  }

  window.addEventListener('resize', drawAll);
  setInterval(poll, 100);
  poll();
})();
