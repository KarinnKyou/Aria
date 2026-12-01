(function () {
  'use strict';
  var mq = window.matchMedia('(prefers-color-scheme: dark)');
  var PAL = {};
  var INK = '', BLUE = '', INK_HEX = '', ACC_HEX = '', BOX_HEX = '', BOXINK_HEX = '';

  var forcedTheme = new URLSearchParams(location.search).get('theme');
  function applyTheme() {
    var dark = forcedTheme === 'dark' ? true
             : forcedTheme === 'light' ? false
             : mq.matches;
    PAL = dark ? {
      bg: '#0b0b0c', ink: '242,241,238', acc: '255,117,0',
      inkHex: '#f2f1ee', accHex: '#ff7500', box: '#f2f1ee', boxInk: '#0b0b0c',
      boxInkSoft: 'rgba(11,11,12,.62)'
    } : {
      bg: '#e5e3df', ink: '10,10,10', acc: '0,102,255',
      inkHex: '#0a0a0a', accHex: '#0066ff', box: '#0a0a0a', boxInk: '#ffffff',
      boxInkSoft: 'rgba(255,255,255,.66)'
    };
    INK = PAL.ink; BLUE = PAL.acc;
    INK_HEX = PAL.inkHex; ACC_HEX = PAL.accHex;
    BOX_HEX = PAL.box; BOXINK_HEX = PAL.boxInk;
  }
  applyTheme();
  mq.addEventListener('change', function () { applyTheme(); if (typeof drawAll === 'function') drawAll(); });
  var MONO = '"Cascadia Mono","SFMono-Regular",Consolas,Menlo,monospace';
  var DIN = '"Bahnschrift","DIN Alternate","DIN Condensed",Oswald,"Arial Narrow",sans-serif';

  var params = new URLSearchParams(location.search);
  var forced = params.get("hover");
  var ASLEEP_MS = 30 * 60 * 1000, lastActiveAt = Date.now();
  var tokens = [], data = {}, cursor = 0, turnNo = -1,
      hoverIdx = forced === null ? -1 : parseInt(forced, 10);
  window.addEventListener('error', function (e) {
    var h = document.getElementById('hState');
    if (h) h.textContent = ('ERR ' + (e.message || '')).slice(0, 70);
  });


  function el(id) { return document.getElementById(id); }

  function sizeHeader() {
    var c = document.createElement('canvas').getContext('2d');
    c.font = '600 15px "Bahnschrift","DIN Alternate","DIN Condensed",Oswald,"Arial Narrow",sans-serif';
    c.letterSpacing = '0.75px';
    var specs = [
      ['hTurn', ['8888']],
      ['hTok', ['8888']],
      ['hTps', ['888.8 T/S']],
      ['hState', ['LISTENING', 'SPEAKING', 'THINKING', 'ASLEEP', 'IDLE']]
    ];
    specs.forEach(function (sp) {
      var el2 = document.getElementById(sp[0]);
      if (!el2) return;
      var w = 0;
      sp[1].forEach(function (s) { w = Math.max(w, c.measureText(s).width); });
      el2.style.minWidth = Math.ceil(w + 2) + 'px';
    });
  }
  function setText(id, v) { var e = document.getElementById(id); if (e) e.textContent = v; }

  function canvasOf(id) { return el(id).querySelector('canvas'); }

  function fit(c) {
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var w = c.clientWidth, h = c.clientHeight;
    if (w < 2 || h < 2) return null;
    if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) {
      c.width = Math.round(w * dpr); c.height = Math.round(h * dpr);
    }
    var x = c.getContext('2d');
    x.setTransform(dpr, 0, 0, dpr, 0, 0);
    x.clearRect(0, 0, w, h);
    return { x: x, w: w, h: h };
  }
  function mono(x, t, size, ls, color, align) {
    x.font = (size || 10) + 'px ' + MONO;
    x.fillStyle = color || 'rgba(' + INK + ',.62)';
    x.textAlign = align || 'left';
    if ('letterSpacing' in x) x.letterSpacing = (ls || 0) + 'px';
    x.fillText(t, 0, 0);
    if ('letterSpacing' in x) x.letterSpacing = '0px';
  }
  function textWidth(x, t, font, ls) {
    x.save();
    x.font = font;
    if ('letterSpacing' in x) x.letterSpacing = (ls || 0) + 'px';
    var w = x.measureText(t).width;
    x.restore();
    return w;
  }
  function din(x, t, size, weight, ls, color, align) {
    x.font = (weight || 600) + ' ' + (size || 20) + 'px ' + DIN;
    x.fillStyle = color || INK_HEX;
    x.textAlign = align || 'left';
    if ('letterSpacing' in x) x.letterSpacing = (ls || 0) + 'px';
    x.fillText(t, 0, 0);
    if ('letterSpacing' in x) x.letterSpacing = '0px';
  }
  function rule(x, w, y, a) {
    x.strokeStyle = 'rgba(' + INK + ',' + (a || .10) + ')';
    x.lineWidth = 1;
    x.beginPath(); x.moveTo(0, y + .5); x.lineTo(w, y + .5); x.stroke();
  }

  function drawSequence() {
    var o = fit(canvasOf('sequence')); if (!o) return;
    var x = o.x, w = o.w, h = o.h;
    var ph = data.phases || {};
    var names = [['composed', 'COMPOSE'], ['first_token', 'FIRST TOKEN'],
                 ['generated', 'GENERATE'], ['speech_start', 'SPEECH']];
    var shown = names.filter(function (n) { return ph[n[0]] != null; });
    if (!shown.length) return;

    var end = 0;
    shown.forEach(function (n) { end = Math.max(end, ph[n[0]]); });
    var span = Math.max(600, end * 1.04);

    var labelH = 30, barH = Math.max(10, Math.min(14, h * 0.15)), axisH = 14;
    var blockH = labelH + barH + axisH;
    var top = Math.max(0, (h - blockH) / 2);
    var barY = top + labelH;
    var axisY = barY + barH;

    var all = [['received', 0]].concat(shown.map(function (n) { return [n[0], ph[n[0]]]; }));
    all.forEach(function (n, i) {
      var a = i ? ph[all[i - 1][0]] : 0, b = n[1];
      x.fillStyle = 'rgba(' + INK + ',' + (0.10 + 0.055 * i).toFixed(3) + ')';
      x.fillRect(a / span * w, barY, Math.max(1, (b - a) / span * w), barH);
    });
    rule(x, w, barY + barH + .5, .16);

    var LANES = 3, placed = [[], [], []];
    shown.forEach(function (n) {
      var name = n[1], val = Math.round(ph[n[0]]) + ' MS';
      x.font = '9px ' + MONO;
      var wName = x.measureText(name).width + name.length * 1.5;
      x.font = '9.5px ' + MONO;
      var wVal = x.measureText(val).width + 8;
      var totalW = wName + wVal;
      var tx = ph[n[0]] / span * w;
      var x0 = Math.min(tx + 5, w - totalW - 6);

      var lane = -1;
      for (var l = 0; l < LANES; l++) {
        var ok = true;
        for (var q = 0; q < placed[l].length; q++) {
          if (x0 < placed[l][q][1] + 6 && x0 + totalW > placed[l][q][0] - 6) { ok = false; break; }
        }
        if (ok) { lane = l; break; }
      }
      if (lane < 0) {
        lane = 0;
        for (var l2 = 1; l2 < LANES; l2++) {
          if (placed[l2][placed[l2].length - 1][1] < placed[lane][placed[lane].length - 1][1]) lane = l2;
        }
        var lastEnd = placed[lane][placed[lane].length - 1][1];
        x0 = Math.min(Math.max(x0, lastEnd + 8), w - totalW - 6);
      }
      placed[lane].push([x0, x0 + totalW]);

      var ly = top + 2 + lane * 12;
      x.strokeStyle = 'rgba(' + INK + ',.28)'; x.lineWidth = 1;
      x.beginPath(); x.moveTo(tx + .5, ly + 8); x.lineTo(tx + .5, barY - 1); x.stroke();
      x.save(); x.translate(x0, ly + 7);
      mono(x, name, 9, .15, 'rgba(' + BLUE + ',.95)');
      x.translate(wName, 0);
      mono(x, val, 9.5, .02, 'rgba(' + INK + ',.62)');
      x.restore();
    });

    for (var k = 0; k <= 4; k++) {
      var tx2 = Math.min(k / 4 * w, w - 1);
      x.strokeStyle = 'rgba(' + INK + ',.16)';
      x.beginPath(); x.moveTo(tx2 + .5, axisY + 1); x.lineTo(tx2 + .5, axisY + 5); x.stroke();
      x.save(); x.translate(Math.min(tx2 + 4, w - 32), axisY + 11);
      mono(x, Math.round(span * k / 4), 9, .03, 'rgba(' + INK + ',.40)');
      x.restore();
    }
  }

  function drawContext() {
    var o = fit(canvasOf('context')); if (!o) return;
    var x = o.x, w = o.w, h = o.h;
    var p = data.prompt || {}, seg = p.segments || {}, budget = p.budget || 4400;
    var order = [['persona', 'PERSONA'], ['scene', 'SCENE'], ['memory', 'MEMORY'],
                 ['recent', 'RECENT'], ['history', 'HISTORY'], ['clock', 'CLOCK'],
                 ['question', 'INPUT']];
    var sum = 0;
    order.forEach(function (it) { sum += seg[it[0]] || 0; });
    if (!sum) return;

    var blocks = (data.memory && data.memory.blocks) || [];
    var barH = 20, topPad = 22;
    var barY = topPad;
    var barW = w;

    x.save(); x.textBaseline = 'middle'; x.translate(w, 11);
    din(x, String(sum), 15, 600, .02, 'rgba(' + INK + ',.90)', 'right');
    var totalWid = x.measureText(String(sum)).width;
    x.translate(-totalWid - 8, 0);
    mono(x, '/ ' + budget, 9, .06, 'rgba(' + INK + ',.40)', 'right');
    x.restore();

    var shade = { persona: .80, scene: .55, memory: 1, recent: .40, history: .62, clock: .30, question: 1 };
    var px = 0;
    order.forEach(function (it) {
      var v = seg[it[0]] || 0;
      if (!v) return;
      var bw = Math.max(1, v / budget * barW);
      x.fillStyle = (it[0] === 'memory' || it[0] === 'question')
        ? 'rgba(' + BLUE + ',' + shade[it[0]] + ')'
        : 'rgba(' + INK + ',' + shade[it[0]] + ')';
      x.fillRect(px, barY, Math.max(.8, bw - 1), barH);
      px += bw;
    });
    x.strokeStyle = 'rgba(' + INK + ',.20)';
    x.strokeRect(.5, barY + .5, barW - 1, barH);

    var items = order.filter(function (it) { return (seg[it[0]] || 0) > 0; });
    var rowsTop = barY + barH + 12;
    var rowH = Math.min(18, Math.max(12, (h - rowsTop - 10) / Math.max(1, items.length)));
    var maxV = 1;
    items.forEach(function (it) { maxV = Math.max(maxV, seg[it[0]]); });
    var labelW = 62, numW = 34;
    items.forEach(function (it, i) {
      var y = rowsTop + i * rowH;
      if (y + rowH > h - 2) return;
      var v = seg[it[0]];
      var isAcc = (it[0] === 'memory' || it[0] === 'question');
      x.save(); x.translate(0, y + rowH * 0.62);
      mono(x, it[1], 9, .14, 'rgba(' + INK + ',.50)');
      x.restore();
      var bx = labelW, bw = Math.max(2, (w - labelW - numW - 8) * (v / maxV));
      x.fillStyle = isAcc ? 'rgba(' + BLUE + ',.75)' : 'rgba(' + INK + ',.55)';
      x.fillRect(bx, y + rowH * 0.22, bw, Math.max(3, rowH * 0.45));
      x.save(); x.translate(w, y + rowH * 0.62);
      mono(x, String(v), 10, .02, 'rgba(' + INK + ',.85)', 'right');
      x.restore();
    });

    if (blocks.length) {
      var by = Math.min(h - 10, rowsTop + items.length * rowH + 4);
      x.fillStyle = 'rgba(' + INK + ',.07)';
      x.fillRect(0, by, w, 3);
      var t = Math.max(1, blocks[0].candidates);
      x.fillStyle = 'rgba(' + BLUE + ',.90)';
      x.fillRect(0, by, Math.max(2, w * (blocks[0].injected / t)), 3);
    }
  }

  function drawPath() {
    var o = fit(canvasOf('path')); if (!o) return;
    var x = o.x, w = o.w, h = o.h;
    if (!tokens.length) return;
    var n = tokens.length, pad = 10, yT = Math.round(h * 0.5);
    var xOf = function (i) { return pad + (n <= 1 ? 0 : i * (w - pad * 2) / (n - 1)); };
    var step = (w - pad * 2) / Math.max(1, n - 1);
    var bh = 12;

    for (var i = 0; i < n; i++) {
      var t = tokens[i];
      var c = Math.max(0, Math.min(1, (t.p - 0.02) / 0.98));
      x.fillStyle = 'rgba(' + INK + ',' + (0.10 + 0.72 * Math.pow(c, .5)).toFixed(3) + ')';
      var bw = Math.max(1, step * 0.62);
      x.fillRect(xOf(i) - bw / 2, yT - bh / 2, bw, bh);
    }

    var forks = [];
    tokens.forEach(function (t, k) { if (t.p < 0.5) forks.push({ t: t, k: k }); });
    var maxAlt = 0.01;
    forks.forEach(function (o2) {
      (o2.t.top || []).forEach(function (a) { if (a[0] !== o2.t.t) maxAlt = Math.max(maxAlt, a[1]); });
    });
    forks.forEach(function (o2, idx) {
      var t = o2.t, px = xOf(o2.k), side = idx % 2 === 0 ? -1 : 1;
      var alts = (t.top || []).filter(function (a) { return a[0] !== t.t; }).slice(0, 3);
      alts.forEach(function (a, k) {
        var len = 16 + (h * 0.42) * Math.pow(Math.min(1, a[1] / Math.max(maxAlt, .01)), .85);
        var ang = side * Math.PI / 2 + (k - (alts.length - 1) / 2) * 0.22;
        var y0 = yT + side * (bh / 2 + 2);
        var x1 = px + Math.cos(ang) * len, y1 = y0 + Math.sin(ang) * len;
        x.strokeStyle = 'rgba(' + BLUE + ',' + (0.22 + 0.62 * Math.pow(a[1], .6)).toFixed(3) + ')';
        x.lineWidth = a[1] > 0.25 ? 1.8 : 1.2;
        x.beginPath(); x.moveTo(px, y0); x.lineTo(x1, y1); x.stroke();
        var nx = Math.cos(ang + Math.PI / 2), ny = Math.sin(ang + Math.PI / 2);
        x.strokeStyle = 'rgba(' + INK + ',.45)'; x.lineWidth = 1.2;
        x.beginPath(); x.moveTo(x1 - nx * 3, y1 - ny * 3); x.lineTo(x1 + nx * 3, y1 + ny * 3); x.stroke();
      });
    });

    var headIdx = (hoverIdx >= 0 && hoverIdx < n) ? hoverIdx : n - 1;
    x.strokeStyle = (hoverIdx >= 0 ? 'rgba(' + BLUE + ',1)' : 'rgba(' + BLUE + ',.8)');
    x.lineWidth = hoverIdx >= 0 ? 1.8 : 1.4;
    x.beginPath();
    x.moveTo(xOf(headIdx) + .5, yT - 22);
    x.lineTo(xOf(headIdx) + .5, yT + 22);
    x.stroke();

    if (hoverIdx >= 0 && tokens[hoverIdx]) {
      var ht = tokens[hoverIdx];
      var alts2 = (ht.top || []).filter(function (a) { return a[0] !== ht.t; }).slice(0, 4);
      var lines2 = [[JSON.stringify(ht.t).replace(/"/g, ''), ht.p.toFixed(3)]];
      alts2.forEach(function (a) { lines2.push([JSON.stringify(a[0]).replace(/"/g, ''), a[1].toFixed(3)]); });
      var bwid = 176, bhei = 12 + lines2.length * 17;
      var bx = Math.min(w - bwid - 4, Math.max(4, xOf(hoverIdx) + 12));
      var by = 8;
      x.fillStyle = BOX_HEX; x.fillRect(bx, by, bwid, bhei);
      lines2.forEach(function (l2, i2) {
        x.save(); x.translate(bx + 9, by + 17 + i2 * 17);
        mono(x, l2[0], i2 ? 10 : 11.5, .02, i2 ? PAL.boxInkSoft : BOXINK_HEX);
        x.restore();
        x.save(); x.translate(bx + bwid - 9, by + 17 + i2 * 17);
        mono(x, l2[1], i2 ? 10 : 11.5, .02, i2 ? 'rgba(' + BLUE + ',.95)' : BOXINK_HEX, 'right');
        x.restore();
      });
    }
  }



  function drawMatrix() {
    var o = fit(canvasOf('matrix')); if (!o) return;
    var x = o.x, w = o.w, h = o.h;
    if (!tokens.length) return;
    var lw = 16, rows = 8, n = tokens.length;
    var cw = (w - lw) / n, ch = (h - 2) / rows;

    for (var r = 0; r < rows; r++) {
      x.save(); x.translate(0, 1 + r * ch + ch / 2);
      mono(x, String(r + 1), 9, .04, 'rgba(' + INK + ',.42)');
      x.restore();
    }

    for (var i = 0; i < n; i++) {
      var t = tokens[i], top = t.top || [];
      var winRank = -1;
      for (var q = 0; q < top.length; q++) {
        if (top[q] && top[q][0] === t.t) { winRank = q; break; }
      }
      for (var rr = 0; rr < rows; rr++) {
        var p2 = top[rr] ? top[rr][1] : 0;
        var a = top[rr] ? (0.03 + 0.92 * Math.pow(p2, .7)) : 0.012;
        x.fillStyle = (rr === winRank)
          ? 'rgba(' + INK + ',' + a.toFixed(3) + ')'
          : 'rgba(' + BLUE + ',' + a.toFixed(3) + ')';
        x.fillRect(lw + i * cw, 1 + rr * ch, Math.max(.7, cw - .9), Math.max(.7, ch - .9));
      }
    }
  }

  function drawMetrics() {
    var o = fit(canvasOf('metrics')); if (!o) return;
    if (!tokens.length) return;
    var x = o.x, w = o.w, h = o.h;
    var st = data.stats || {};
    var rows = [
      ['TOKENS', String(data.total || 0), false],
      ['DECODE', (st.predicted_per_second || 0) + ' T/S', true],
      ['PREFILL', (st.prompt_per_second || 0) + ' T/S', false],
      ['PROMPT', (st.prompt_n || 0) + ' T', false],
      ['SPEECH', data.speech && data.speech.sentences
        ? data.speech.sentences + ' / ' + (data.speech.audio_ms / 1000).toFixed(1) + 'S' : '—', false]
    ];
    var rh = Math.min(30, Math.floor((h - 4) / rows.length));
    rows.forEach(function (r, i) {
      var y = 4 + i * rh + rh * 0.5;
      x.save(); x.translate(0, y);
      mono(x, r[0], 9.5, .18, 'rgba(' + INK + ',.50)');
      x.restore();
      x.save(); x.translate(w, y);
      din(x, r[1], 14, 600, .03, r[2] ? ACC_HEX : 'rgba(' + INK + ',.90)', 'right');
      x.restore();
      if (i < rows.length - 1) rule(x, w, 4 + (i + 1) * rh, .07);
    });
  }

  function drawForks() {
    var o = fit(canvasOf('forks')); if (!o) return;
    var x = o.x, w = o.w, h = o.h;
    var forks = tokens.filter(function (t) { return t.p < 0.5; })
                      .sort(function (a, b) { return a.p - b.p; });
    if (!forks.length) return;
    var cols = 4, cw = w / cols;
    var maxRows = Math.max(1, Math.floor((h - 4) / 20));
    var rows = Math.min(maxRows, Math.ceil(forks.length / cols));
    forks.slice(0, rows * cols).forEach(function (t, i) {
      var c = (i / rows) | 0, r = i % rows;
      var gx = c * cw, gy = 4 + r * 20;
      var word = JSON.stringify(t.t).replace(/"/g, '');
      var alt = (t.top || []).filter(function (a) { return a[0] !== t.t; })[0];
      var altTxt = alt ? JSON.stringify(alt[0]).replace(/"/g, '') : '';

      x.save();
      x.beginPath(); x.rect(gx, gy, cw * 0.50 - 10, 18); x.clip();
      x.translate(gx, gy + 13);
      din(x, word, 12.5, 600, .02, 'rgba(' + INK + ',.95)');
      x.restore();

      var pTxt = t.p.toFixed(3);
      var pW = textWidth(x, pTxt, '10px ' + MONO, .02);
      var pRight = gx + cw * 0.62;
      var pLeft = Math.min(gx + cw * 0.50, pRight - pW - 2);
      x.save();
      x.beginPath(); x.rect(pLeft, gy, pRight - pLeft + 1, 18); x.clip();
      x.translate(pRight, gy + 13);
      mono(x, pTxt, 10, .02, 'rgba(' + BLUE + ',1)', 'right');
      x.restore();

      if (altTxt) {
        x.save();
        x.beginPath(); x.rect(gx + cw * 0.64, gy, cw * 0.36 - 8, 18); x.clip();
        x.translate(gx + cw * 0.65, gy + 13);
        mono(x, altTxt, 9.5, .02, 'rgba(' + INK + ',.42)');
        x.restore();
      }
    });
  }

  function drawAll() {
    drawSequence(); drawContext(); drawPath(); drawMatrix(); drawForks(); drawMetrics();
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
          lastActiveAt = Date.now();
          for (var i = 0; i < d.tokens.length; i++) tokens.push(d.tokens[i]);
          cursor = d.seq;
        }
        data = d;
        var st2 = d.stats || {};
        setText('hTurn', (d.turn_id || '—').split('_').pop());
        setText('hTok', String(d.total || 0));
        setText('hTps', (st2.predicted_per_second || 0) + ' T/S');
        var raw = (d.aria_state || 'idle').toLowerCase();
        if (raw !== 'idle') lastActiveAt = Date.now();
        var ariaState = raw.toUpperCase();
        if (raw === 'idle' && Date.now() - lastActiveAt > ASLEEP_MS) ariaState = 'ASLEEP';
        setText('hState', ariaState);
        var stEl = document.getElementById('hState');
        if (stEl) {
          stEl.style.color = (ariaState === 'THINKING' || ariaState === 'SPEAKING')
            ? ACC_HEX : 'rgba(' + INK + ',.92)';
        }
        if (forced !== null) hoverIdx = parseInt(forced, 10);
        drawAll();
      })
      .catch(function (e) { setText('hState', 'ERR ' + ((e && e.message) || e || 'unknown').toString().slice(0, 60)); });
  }

  (function bindHover() {
    var c = canvasOf('path');
    c.addEventListener('mousemove', function (ev) {
      if (!tokens.length) return;
      var rect = c.getBoundingClientRect();
      var w = rect.width, pad = 8, mx = ev.clientX - rect.left;
      var n = tokens.length, step = (w - pad * 2) / Math.max(1, n - 1);
      var k = Math.round((mx - pad) / Math.max(0.001, step));
      k = Math.max(0, Math.min(n - 1, k));
      if (k !== hoverIdx) { hoverIdx = k; drawPath(); }
    });
    c.addEventListener('mouseleave', function () { hoverIdx = -1; drawPath(); });
  })();

  sizeHeader();
  window.addEventListener('resize', drawAll);
  setInterval(poll, 100);
  setInterval(function () {
    if (!data.total && Date.now() - lastActiveAt > ASLEEP_MS) setText('hState', 'ASLEEP');
  }, 30000);
  poll();
})();
