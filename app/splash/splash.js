(function () {
  'use strict'

  if (window.__DSH_STARTUP_LOADED__) return
  window.__DSH_STARTUP_LOADED__ = true
  window.__DSH_TIMING__ = window.__DSH_TIMING__ || { typeEnds: [], animEnds: [], animStarts: [] }

  var ROOT_ID = 'dsh-startup-root'

  var DEFAULTS = {
    enabled: true,
    mode: 'session',
    theme: 'light',
    speed: 1,
    requireInteraction: true,
    allowSkip: false,
    sound: true,
    soundVolume: 0.5,
    voice: true,
    voiceLang: 'en',
    voiceName: '',
    voiceRate: 0.88,
    voicePitch: 0.85,
    voiceVolume: 0.9,
    voiceCue: true,
    sfx: 'audio',
    voiceSource: 'asset',
    assetBase: './assets/',
    voiceLead: 240,
    identity: 'OPERATOR',
    identityId: '',
    accessLevel: '42',
    brand1: 'ARIA',
    brand2: 'PERSONAL ASSISTANT',
    brand3a: 'HARNESS',
    brand3b: '',
    orgZh: 'ARIA',
    orgEn: 'PERSONAL ASSISTANT',
    orgSub: 'HARNESS',
    welcomeBox: 'MASTER',
    footer: 'POWERED BY ARIA',
    accent: '#525b6b',
    glitchA: '#6b7280',
    glitchB: '#3f4653'
  }

  var STEPS = [
    {
      zh: 'Access permission required',
      en: 'AUTHORIZATION',
      say: 'Access permission required.',
      audio: 'line-1',
      log: 'Waiting for operator consent…',
      logEn: 'AWAITING CONSENT',
      badge: 'AUTHORIZATION',
      action: 'grant',
      btnZh: 'GRANT ACCESS',
      btnEn: '',
      hold: 900,
      progress: 0.34
    },
    {
      zh: 'Identity verification',
      en: 'IDENTITY',
      say: 'Identity verification.',
      audio: 'line-2',
      log: 'Matching operator record…',
      logEn: 'MATCHING RECORD',
      badge: 'IDENTITY',
      action: 'confirm',
      btnZh: 'CONFIRM IDENTITY',
      btnEn: '',
      hold: 700,
      progress: 0.5
    },
    {
      zh: 'Access request received',
      en: 'HANDSHAKE',
      say: 'Access request received.',
      audio: 'line-3',
      log: 'Access request received, channel established…',
      logEn: 'HANDSHAKE ESTABLISHED',
      badge: 'HANDSHAKE',
      action: 'auto',
      hold: 1200,
      progress: 0.66,
      assembleLogo: true
    },
    {
      zh: 'Reading permissions',
      en: 'READ',
      say: 'Beginning permission read.',
      audio: 'line-4',
      log: 'Reading workspace and session…',
      logEn: 'READING PERMISSION SET',
      badge: 'READ',
      action: 'auto',
      hold: 1200,
      progress: 0.8,
      hex: true
    },
    {
      zh: 'Read complete',
      en: 'VERIFY',
      say: 'Read complete. Verification passed.',
      audio: 'line-5',
      log: 'Verification passed, access granted',
      logEn: 'PERMISSION AUTHORIZED',
      badge: 'VERIFY',
      action: 'auto',
      hold: 1600,
      progress: 0.93,
      reticle: true
    }
  ]

  function cfg() {
    var raw = (window.__DSH_STARTUP__ && typeof window.__DSH_STARTUP__ === 'object')
      ? window.__DSH_STARTUP__
      : {}
    var out = {}
    for (var k in DEFAULTS) if (Object.prototype.hasOwnProperty.call(DEFAULTS, k)) out[k] = DEFAULTS[k]
    for (var k2 in raw) {
      if (Object.prototype.hasOwnProperty.call(raw, k2) && raw[k2] !== undefined && raw[k2] !== null) {
        out[k2] = raw[k2]
      }
    }
    out.speed = Math.min(3, Math.max(0.35, Number(out.speed) || 1))
    out.identity = String(out.identity || DEFAULTS.identity).slice(0, 48)
    out.identityId = String(out.identityId || out.identity).toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 12)
    if (!out.identityId) out.identityId = 'OPERATOR'
    return out
  }

  var C = cfg()
  var themeExplicit = false
  try {
    var themeParam = new URLSearchParams(window.location.search).get('theme')
    if (themeParam === 'dark' || themeParam === 'light') {
      C.theme = themeParam
      themeExplicit = true
    } else if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) {
      C.theme = 'dark'
    }
  } catch (e) { }

  var chromeSync = (function () {
    var CLEAR = 'rgba(0, 0, 0, 0)'
    var VARS = ['--dsw-specific-sidebar-fill', '--dsw-alias-label-primary']
    var MAX_HOLD_MS = 60000
    var rootEl = document.documentElement
    var state = { applied: false, probe: null, settledHits: 0 }
    var savedVars = {}
    var retryTimers = []
    var keepAlive = null
    var holdTimer = null

    function isDesktopWin() {
      try {
        var nav = (typeof window !== 'undefined' && window.navigator) ||
          (typeof navigator !== 'undefined' ? navigator : null)
        if (!nav || !/Win/.test(nav.userAgent || '')) return false
        var loc = (typeof window !== 'undefined' && window.location) ||
          (typeof location !== 'undefined' ? location : null)
        if (loc && loc.protocol === 'dsh-app:') return true
        var de = document.documentElement
        return !!(de && de.hasAttribute && de.hasAttribute('data-windows-titlebar'))
      } catch (e) { return false }
    }

    function findProbe() {
      try {
        if (!document.querySelector) return null
        var el = document.querySelector('span[style*="dsw-specific-sidebar-fill"]')
        if (el) return el
        if (!document.querySelectorAll) return null
        var spans = document.querySelectorAll('span')
        for (var i = 0; i < spans.length; i++) {
          var s = spans[i]
          if (!s.style || typeof s.style.getPropertyValue !== 'function') continue
          var bg = s.style.getPropertyValue('background-color')
          if (bg && bg.indexOf('--dsw-specific-sidebar-fill') !== -1) return s
        }
      } catch (e) { }
      return null
    }

    function poke() {
      try {
        if (document.head) {
          var st = document.createElement('style')
          st.setAttribute('data-dsu-chrome-poke', '1')
          st.textContent = '/*dsu-poke*/'
          document.head.appendChild(st)
          if (st.parentNode) st.parentNode.removeChild(st)
        }
      } catch (e) { }
      try {
        if (document.body && document.body.style) {
          document.body.style.setProperty('--dsu-chrome-poke', String(Date.now() % 1000000))
          document.body.style.removeProperty('--dsu-chrome-poke')
        }
      } catch (e) { }
    }

    /** 探针是否已经真的透明了；拿不到计算样式就当作「未确认」，继续补打。 */
    function settled() {
      try {
        var p = state.probe
        if (!p || p.isConnected === false) return false
        if (typeof getComputedStyle !== 'function') return false
        return getComputedStyle(p).backgroundColor === CLEAR
      } catch (e) { return false }
    }

    function apply() {
      try {
        var probe = state.probe
        if (!probe || probe.isConnected === false) probe = state.probe = findProbe()
        if (probe) {
          probe.style.setProperty('background-color', CLEAR)
          probe.style.setProperty('color', CLEAR)
        }
        if (rootEl) for (var j = 0; j < VARS.length; j++) rootEl.style.setProperty(VARS[j], CLEAR)
        poke()
      } catch (e) { }
    }

    function stopTimers() {
      for (var r = 0; r < retryTimers.length; r++) clearTimeout(retryTimers[r])
      retryTimers = []
      if (keepAlive) { clearInterval(keepAlive); keepAlive = null }
      if (holdTimer) { clearTimeout(holdTimer); holdTimer = null }
    }

    function hide() {
      if (!isDesktopWin()) return
      try {
        if (!state.applied) {
          state.applied = true
          state.settledHits = 0
          for (var i = 0; i < VARS.length; i++) savedVars[VARS[i]] = rootEl.style.getPropertyValue(VARS[i])
          state.probe = findProbe()
          holdTimer = setTimeout(show, MAX_HOLD_MS)
        }
        apply()
        for (var r = 0; r < retryTimers.length; r++) clearTimeout(retryTimers[r])
        retryTimers = []
        var delays = [140, 520, 1400]
        for (var d = 0; d < delays.length; d++) retryTimers.push(setTimeout(apply, delays[d]))
        if (!keepAlive) {
          keepAlive = setInterval(function () {
            if (!state.applied) return
            if (settled()) {
              if (++state.settledHits >= 2) { clearInterval(keepAlive); keepAlive = null }
              return
            }
            state.settledHits = 0
            apply()
          }, 600)
        }
      } catch (e) { }
    }

    function show() {
      if (!state.applied) return
      state.applied = false
      try {
        stopTimers()
        var probe = state.probe
        if (probe) {
          probe.style.removeProperty('background-color')
          probe.style.removeProperty('color')
        }
        if (rootEl) {
          for (var k = 0; k < VARS.length; k++) {
            if (savedVars[VARS[k]]) rootEl.style.setProperty(VARS[k], savedVars[VARS[k]])
            else rootEl.style.removeProperty(VARS[k])
          }
        }
        poke()
        state.probe = null
        state.settledHits = 0
      } catch (e) { }
    }

    var observerInstalled = false
    function installObserver() {
      if (observerInstalled) return
      observerInstalled = true
      try {
        if (typeof MutationObserver !== 'function' || !document.body) return
        var mo = new MutationObserver(function (muts) {
          for (var m = 0; m < muts.length; m++) {
            var nodes = muts[m].removedNodes
            for (var n = 0; nodes && n < nodes.length; n++) {
              if (nodes[n] && nodes[n].nodeType === 1 && nodes[n].id === ROOT_ID) { show(); return }
            }
          }
        })
        mo.observe(document.body, { childList: true })
      } catch (e) { }
    }
    if (document.body) installObserver()
    else if (document.addEventListener) document.addEventListener('DOMContentLoaded', installObserver)

    return { hide: hide, show: show, isDesktopWin: isDesktopWin }
  })()

  try { window.__DSH_STARTUP_CHROME__ = chromeSync } catch (e) { }

  /* Generation guard: a replay injects a new script, so the old timeline must die. */
  var GEN = (window.__DSH_STARTUP_GEN__ = (window.__DSH_STARTUP_GEN__ || 0) + 1)
  function stale() { return window.__DSH_STARTUP_GEN__ !== GEN }
  function noop() {}

  var STALL_MS = 15000
  var stallTimer = null
  function disarmStall() {
    if (stallTimer) { clearTimeout(stallTimer); stallTimer = null }
  }
  function armStall() {
    disarmStall()
    stallTimer = setTimeout(function () {
      if (finished || stale()) return
      window.__DSH_STARTUP_STALLED__ = true
      try { console.warn('[dsh-startup-screen] 时间线停滞超过 ' + STALL_MS + 'ms，强制揭幕') } catch (e) { }
      finish()
    }, STALL_MS)
  }

  /** 拆掉当前实例：停时间线、清定时器、停语音、解滚动锁、摘根节点。replay 前必须先调它。 */
  function dispose() {
    finished = true
    disarmStall()
    try { restoreAppBackdrop() } catch (e) { }
    endStartupExposure()
    try { releaseAll() } catch (e) { }
    try { stopHex() } catch (e) { }
    try { voice.stop() } catch (e) { }
    try {
      document.documentElement.classList.remove('dsu-lock')
      document.documentElement.style.overflow = ''
      if (document.body) document.body.style.overflow = ''
    } catch (e) { }
    try {
      var r = document.getElementById(ROOT_ID)
      if (r && r.parentNode) r.parentNode.removeChild(r)
    } catch (e) { }
    try {
      window.__DSH_STARTUP_RUNNING__ = false
      window.__DSH_STARTUP_FINISHED__ = false
    } catch (e) { }
  }

  /** 重播：先拆旧实例（它整条 run() 链和定时器都还活着），再把运行时脚本重新挂一次。 */
  function injectSelf() {
    var prev = window.__DSH_STARTUP_API__
    if (prev && typeof prev.dispose === 'function' && prev.dispose !== noop) {
      try { prev.dispose() } catch (e) { }
    }
    window.__DSH_STARTUP_LOADED__ = false
    var old = document.getElementById(ROOT_ID)
    if (old && old.parentNode) old.parentNode.removeChild(old)
    window.__DSH_STARTUP_SKIP__ = false

    try {
      var stale = document.querySelectorAll('script[data-dsh-startup-runtime]')
      for (var i = 0; i < stale.length; i++) {
        if (stale[i] && stale[i].parentNode) stale[i].parentNode.removeChild(stale[i])
      }
    } catch (e) { }

    var s = document.createElement('script')
    try { s.setAttribute('data-dsh-startup-runtime', '1') } catch (e) { }
    if (window.__DSH_STARTUP_SCRIPT_URL__) {
      s.src = window.__DSH_STARTUP_SCRIPT_URL__
    } else {
      s.src = '/dsh-startup/splash.js?t=' + Date.now()
    }
    document.head.appendChild(s)
    return s
  }

  if (window.__DSH_STARTUP_SKIP__ === true) {
    window.__DSH_STARTUP_API__ = {
      replay: injectSelf,
      skip: function () {},
      finish: function () {},
      dispose: noop,
      config: C
    }
    return
  }

  setTimeout(function () {
    try {
      if (window.__DSH_STARTUP_RUNNING__ === true) return
      var r = document.getElementById(ROOT_ID)
      if (r && r.parentNode) r.parentNode.removeChild(r)
      document.documentElement.classList.remove('dsu-lock')
      if (document.body) document.body.style.overflow = ''
      window.__DSH_STARTUP_FAILED__ = true
    } catch (e) { }
  }, 9000)

  function el(tag, cls, text) {
    var n = document.createElement(tag)
    if (cls) n.className = cls
    if (text != null) n.textContent = text
    return n
  }

  /** 逐字渐显：比逐字截断更稳（居中排版不会因为字宽变化而抖动） */
  function typeIn(host, text, stagger, onChar, label) {
    host.textContent = ''
    var frag = document.createDocumentFragment()
    var spans = []
    var n = 0
    for (var i = 0; i < text.length; i++) {
      var ch = text.charAt(i)
      if (ch === ' ') {
        frag.appendChild(document.createTextNode('\u00a0'))
        continue
      }
      var s = el('span', 'dsu-ch', ch)
      s.style.transitionDelay = Math.round(n * stagger) + 'ms'
      frag.appendChild(s)
      spans.push(s)
      n++
    }
    var probe = null
    if (label) {
      probe = el('span', 'dsu-ch dsu-type-probe', '')
      probe.style.position = 'absolute'
      probe.style.width = '0'
      probe.style.height = '0'
      probe.style.overflow = 'hidden'
      probe.style.pointerEvents = 'none'
      probe.style.transitionDelay = Math.round((text.length - 1) * stagger) + 'ms'
      frag.appendChild(probe)
    }
    host.appendChild(frag)
    var typed = 0
    spans.forEach(function (span) {
      var fired = false
      span.addEventListener('transitionend', function (ev) {
        if (fired || ev.propertyName !== 'opacity') return
        fired = true
        typed++
        if (onChar) onChar(typed, n)
      })
    })
    if (probe) {
      var logged = false
      probe.addEventListener('transitionstart', function () {
        if (logged) return
        logged = true
        window.__DSH_TIMING__.typeEnds.push({ label: label, at: Math.round(performance.now() * 10) / 10 })
      })
    }
  }

  function setIn(node, on, cls) {
    if (!node) return
    node.classList.toggle(cls || 'dsu-in', !!on)
  }

  var ARIA_RINGS_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 407 447"><circle cx="203.5" cy="223.5" r="110.5" fill="none" stroke="currentColor" stroke-width="3.2"/><circle cx="203.5" cy="223.5" r="75" fill="none" stroke="currentColor" stroke-width="2.8"/></svg>'
  var ARIA_STAR_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 407 447"><g transform="translate(4.67 -3.58)"><path d="M 199.00 58.17 L 199.70 68.84 L 200.60 83.17 L 201.77 99.53 L 203.13 114.31 L 204.45 125.81 L 205.52 133.66 L 206.35 138.77 L 207.36 143.52 L 208.94 149.69 L 211.20 157.08 L 214.19 164.85 L 218.25 172.96 L 223.89 181.55 L 231.18 190.05 L 239.77 197.57 L 249.51 203.80 L 260.74 208.87 L 273.37 212.90 L 286.51 215.85 L 301.28 217.91 L 322.18 219.65 L 350.33 221.50 L 333.60 222.82 L 312.81 224.80 L 290.71 227.76 L 271.86 231.77 L 257.32 236.71 L 246.05 242.46 L 237.05 249.06 L 229.39 257.01 L 222.45 266.92 L 216.32 278.57 L 211.58 290.30 L 208.58 299.80 L 207.03 306.16 L 206.16 310.87 L 205.30 316.52 L 204.21 325.04 L 202.86 339.02 L 201.19 362.76 L 199.17 396.00 L 198.26 383.29 L 197.08 365.78 L 195.72 346.63 L 194.57 332.55 L 193.75 324.81 L 192.81 318.77 L 190.86 309.43 L 187.11 295.54 L 181.52 279.91 L 174.63 266.09 L 166.86 255.28 L 158.22 246.94 L 148.50 240.35 L 137.47 235.10 L 125.03 230.93 L 111.14 227.73 L 95.98 225.40 L 80.16 223.77 L 63.97 222.57 L 47.33 221.50 L 70.39 220.21 L 88.63 218.91 L 102.94 217.29 L 116.42 214.89 L 129.81 211.37 L 142.24 206.64 L 153.08 200.89 L 162.05 194.48 L 169.32 187.42 L 175.52 179.10 L 181.07 169.05 L 185.82 157.46 L 189.46 144.90 L 191.99 132.61 L 193.63 122.24 L 194.69 113.77 L 195.57 104.79 L 196.47 93.28 L 197.39 80.20 L 198.23 68.20 Z M 198.83 130.67 L 197.94 142.84 L 197.06 152.20 L 196.09 158.95 L 194.70 165.45 L 192.48 173.23 L 189.18 181.89 L 184.43 190.59 L 177.63 198.99 L 168.66 206.62 L 158.84 212.55 L 150.08 216.30 L 142.71 218.37 L 135.24 219.67 L 126.30 220.68 L 116.00 221.50 L 116.50 222.00 L 128.05 223.21 L 140.03 225.15 L 151.43 228.05 L 161.15 231.97 L 169.35 237.08 L 176.45 243.33 L 182.34 250.55 L 187.05 258.92 L 190.84 268.18 L 193.61 276.90 L 195.28 283.68 L 196.17 288.49 L 196.75 292.56 L 197.28 297.29 L 197.86 303.22 L 198.49 309.52 L 199.17 315.33 L 199.66 309.85 L 200.26 303.15 L 201.19 295.05 L 202.85 285.41 L 205.50 274.42 L 209.17 263.51 L 214.07 253.75 L 220.35 245.14 L 227.60 237.90 L 235.37 232.47 L 244.03 228.58 L 254.22 225.71 L 265.33 223.67 L 275.24 222.37 L 283.00 221.50 L 268.12 219.84 L 254.67 217.52 L 243.03 214.15 L 233.12 209.75 L 225.08 204.56 L 218.72 198.54 L 213.49 191.22 L 208.95 181.98 L 205.18 171.25 L 202.53 160.94 L 201.02 151.93 L 200.22 142.45 L 199.67 131.17 Z M 198.67 192.50 L 199.17 192.33 L 199.83 195.85 L 201.00 200.62 L 203.09 206.40 L 206.26 211.85 L 210.41 216.00 L 215.28 218.74 L 220.46 220.42 L 225.67 221.50 L 222.89 222.26 L 219.32 223.27 L 214.97 224.86 L 210.66 227.19 L 207.09 230.30 L 204.37 234.34 L 202.29 239.43 L 200.77 245.31 L 199.67 251.50 L 199.17 252.00 L 198.33 250.83 L 197.23 244.93 L 195.65 239.23 L 193.39 234.12 L 190.32 229.94 L 186.00 226.64 L 179.81 223.94 L 172.00 221.50 L 177.68 220.20 L 183.21 218.30 L 188.15 215.43 L 192.12 211.27 L 195.11 205.72 L 197.20 199.25 Z" fill="currentColor" fill-rule="evenodd"/></g></svg>'
  var ARIA_FULL_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 407 447"><circle cx="203.5" cy="223.5" r="110.5" fill="none" stroke="currentColor" stroke-width="3.2"/><circle cx="203.5" cy="223.5" r="75" fill="none" stroke="currentColor" stroke-width="2.8"/><g transform="translate(4.67 -3.58)"><path d="M 199.00 58.17 L 199.70 68.84 L 200.60 83.17 L 201.77 99.53 L 203.13 114.31 L 204.45 125.81 L 205.52 133.66 L 206.35 138.77 L 207.36 143.52 L 208.94 149.69 L 211.20 157.08 L 214.19 164.85 L 218.25 172.96 L 223.89 181.55 L 231.18 190.05 L 239.77 197.57 L 249.51 203.80 L 260.74 208.87 L 273.37 212.90 L 286.51 215.85 L 301.28 217.91 L 322.18 219.65 L 350.33 221.50 L 333.60 222.82 L 312.81 224.80 L 290.71 227.76 L 271.86 231.77 L 257.32 236.71 L 246.05 242.46 L 237.05 249.06 L 229.39 257.01 L 222.45 266.92 L 216.32 278.57 L 211.58 290.30 L 208.58 299.80 L 207.03 306.16 L 206.16 310.87 L 205.30 316.52 L 204.21 325.04 L 202.86 339.02 L 201.19 362.76 L 199.17 396.00 L 198.26 383.29 L 197.08 365.78 L 195.72 346.63 L 194.57 332.55 L 193.75 324.81 L 192.81 318.77 L 190.86 309.43 L 187.11 295.54 L 181.52 279.91 L 174.63 266.09 L 166.86 255.28 L 158.22 246.94 L 148.50 240.35 L 137.47 235.10 L 125.03 230.93 L 111.14 227.73 L 95.98 225.40 L 80.16 223.77 L 63.97 222.57 L 47.33 221.50 L 70.39 220.21 L 88.63 218.91 L 102.94 217.29 L 116.42 214.89 L 129.81 211.37 L 142.24 206.64 L 153.08 200.89 L 162.05 194.48 L 169.32 187.42 L 175.52 179.10 L 181.07 169.05 L 185.82 157.46 L 189.46 144.90 L 191.99 132.61 L 193.63 122.24 L 194.69 113.77 L 195.57 104.79 L 196.47 93.28 L 197.39 80.20 L 198.23 68.20 Z M 198.83 130.67 L 197.94 142.84 L 197.06 152.20 L 196.09 158.95 L 194.70 165.45 L 192.48 173.23 L 189.18 181.89 L 184.43 190.59 L 177.63 198.99 L 168.66 206.62 L 158.84 212.55 L 150.08 216.30 L 142.71 218.37 L 135.24 219.67 L 126.30 220.68 L 116.00 221.50 L 116.50 222.00 L 128.05 223.21 L 140.03 225.15 L 151.43 228.05 L 161.15 231.97 L 169.35 237.08 L 176.45 243.33 L 182.34 250.55 L 187.05 258.92 L 190.84 268.18 L 193.61 276.90 L 195.28 283.68 L 196.17 288.49 L 196.75 292.56 L 197.28 297.29 L 197.86 303.22 L 198.49 309.52 L 199.17 315.33 L 199.66 309.85 L 200.26 303.15 L 201.19 295.05 L 202.85 285.41 L 205.50 274.42 L 209.17 263.51 L 214.07 253.75 L 220.35 245.14 L 227.60 237.90 L 235.37 232.47 L 244.03 228.58 L 254.22 225.71 L 265.33 223.67 L 275.24 222.37 L 283.00 221.50 L 268.12 219.84 L 254.67 217.52 L 243.03 214.15 L 233.12 209.75 L 225.08 204.56 L 218.72 198.54 L 213.49 191.22 L 208.95 181.98 L 205.18 171.25 L 202.53 160.94 L 201.02 151.93 L 200.22 142.45 L 199.67 131.17 Z M 198.67 192.50 L 199.17 192.33 L 199.83 195.85 L 201.00 200.62 L 203.09 206.40 L 206.26 211.85 L 210.41 216.00 L 215.28 218.74 L 220.46 220.42 L 225.67 221.50 L 222.89 222.26 L 219.32 223.27 L 214.97 224.86 L 210.66 227.19 L 207.09 230.30 L 204.37 234.34 L 202.29 239.43 L 200.77 245.31 L 199.67 251.50 L 199.17 252.00 L 198.33 250.83 L 197.23 244.93 L 195.65 239.23 L 193.39 234.12 L 190.32 229.94 L 186.00 226.64 L 179.81 223.94 L 172.00 221.50 L 177.68 220.20 L 183.21 218.30 L 188.15 215.43 L 192.12 211.27 L 195.11 205.72 L 197.20 199.25 Z" fill="currentColor" fill-rule="evenodd"/></g></svg>'

  function floorRingStroke(svg) {
    var circles = svg.querySelectorAll('circle')
    if (!circles.length) return
    var design = []
    for (var i = 0; i < circles.length; i++) {
      design.push(parseFloat(circles[i].getAttribute('stroke-width')) || 0)
    }
    var thinnest = Math.min.apply(null, design)
    if (!thinnest) return
    function apply() {
      var rect = svg.getBoundingClientRect()
      if (!rect.width) return
      var unit = (rect.width * (window.devicePixelRatio || 1)) / 407
      var factor = thinnest * unit >= 1 ? 1 : 1 / (thinnest * unit)
      for (var j = 0; j < circles.length; j++) {
        circles[j].setAttribute('stroke-width', String(design[j] * factor))
      }
    }
    apply()
    if (typeof ResizeObserver === 'function') {
      try { new ResizeObserver(apply).observe(svg) } catch (e) { }
    }
  }

  function svgAriaMark(variant, cls) {
    var markup = variant === 'rings' ? ARIA_RINGS_SVG : (variant === 'star' ? ARIA_STAR_SVG : ARIA_FULL_SVG)
    var wrap = document.createElement('div')
    wrap.innerHTML = markup
    var svg = wrap.firstElementChild
    svg.setAttribute('aria-hidden', 'true')
    svg.setAttribute('data-aria-layer', variant)
    svg.setAttribute('class', 'dsu-aria-mark ' + (cls || ''))
    if (variant === 'rings' || variant === 'full') {
      var circles = svg.querySelectorAll('circle')
      for (var i = 0; i < circles.length; i++) circles[i].classList.add('aria-ring')
      floorRingStroke(svg)
    }
    if (variant === 'star' || variant === 'full') {
      var path = svg.querySelector('path')
      if (path) path.classList.add('aria-mark-path')
    }
    return svg
  }

  var root = document.getElementById(ROOT_ID)
  if (!root) {
    root = el('div')
    root.id = ROOT_ID
    root.className = 'dsu-root'
    document.body.appendChild(root)
  }
  function syncTheme() {
    var dark = C.theme === 'dark'
    root.classList.toggle('dsu-dark', dark)
    if (document.documentElement) {
      document.documentElement.classList.toggle('dsu-dark', dark)
      document.documentElement.dataset.theme = dark ? 'dark' : 'light'
      document.documentElement.dataset.themeSource = themeExplicit ? 'flag' : 'system'
    }
    root.style.setProperty('--dsu-accent', dark ? '#ff7500' : '#0066ff')
  }
  syncTheme()
  if (!themeExplicit && window.matchMedia) {
    try {
      var themeMedia = window.matchMedia('(prefers-color-scheme: dark)')
      themeMedia.addEventListener('change', function (event) {
        C.theme = event.matches ? 'dark' : 'light'
        syncTheme()
      })
    } catch (e) { }
  }
  var typo = 'a'
  try {
    var typoParam = new URLSearchParams(window.location.search).get('typo')
    if (/^[abc]$/i.test(typoParam || '')) typo = typoParam.toLowerCase()
  } catch (e) { }
  root.setAttribute('data-typo', typo)
  beginStartupExposure()
  var backdropOn = false
  root.style.setProperty('--dsu-speed', String(C.speed))
  root.style.setProperty('--dsu-glitch-a', C.glitchA)
  root.style.setProperty('--dsu-glitch-b', C.glitchB)

  var blurredNodes = []
  /** 是否第三方浮层：约定标记 data-dsh-overlay，或 fixed 且层级低于启动界面。 */
  function isForeignOverlay(node) {
    try {
      if (node.hasAttribute && node.hasAttribute('data-dsh-overlay')) return true
      var cs = window.getComputedStyle(node)
      if (cs && cs.position === 'fixed') {
        var z = parseInt(cs.zIndex, 10)
        if (!isNaN(z) && z < 2147483000) return true
      }
    } catch (e) { }
    return false
  }

  /** 兜底：backdrop-filter 不可用时，直接模糊应用本体（除自己的根节点与第三方浮层）。 */
  function blurAppBackdrop(px) {
    try {
      if (!document.body || !document.body.children) return
      for (var i = 0; i < document.body.children.length; i++) {
        var node = document.body.children[i]
        if (!node || !node.style || node.id === ROOT_ID) continue
        if (isForeignOverlay(node)) continue
        blurredNodes.push({ node: node, filter: node.style.filter || '' })
        node.style.transition = 'filter 420ms ease'
        node.style.filter = px > 0 ? 'blur(' + px + 'px)' : ''
      }
    } catch (e) { }
  }
  var unregisterMask = null
  function beginStartupExposure() {
    try {
      if (document.body) document.body.setAttribute('data-dsh-startup-running', '')
    } catch (e) { }
    try {
      if (typeof window.dshwRegisterMask === 'function' && !unregisterMask) {
        unregisterMask = window.dshwRegisterMask(root)
      }
    } catch (e) { unregisterMask = null }
  }
  function endStartupExposure() {
    try {
      if (document.body) document.body.removeAttribute('data-dsh-startup-running')
    } catch (e) { }
    try {
      if (typeof unregisterMask === 'function') unregisterMask()
    } catch (e) { }
    unregisterMask = null
  }

  function restoreAppBackdrop() {
    for (var i = 0; i < blurredNodes.length; i++) {
      var it = blurredNodes[i]
      try {
        it.node.style.filter = it.filter
        it.node.style.transition = ''
      } catch (e) { }
    }
    blurredNodes.length = 0
  }

  if (C.glass) {
    var gAlpha = clamp01(C.glassOpacity, 0.15, 0.95)
    var gBlur = clamp01(C.glassBlur, 0, 60)
    var gSat = clamp01(C.glassSaturate, 100, 200)
    root.classList.add('dsu-glass')
    root.style.setProperty('--dsu-glass-alpha', String(gAlpha))
    root.style.setProperty('--dsu-glass-blur', gBlur + 'px')
    root.style.setProperty('--dsu-glass-sat', gSat + '%')
    backdropOn = true
    var backdropBlur = clamp01(C.glassBackdropBlur, 0, 80)
    root.style.setProperty('--dsu-backdrop-blur', backdropBlur + 'px')
    if (backdropBlur > 0) blurAppBackdrop(Math.min(60, backdropBlur))
  } else {
    root.classList.remove('dsu-glass')
  }

  var ui = {}
  var html =
    '<div class="dsu-plate"></div>' +
    '<div class="dsu-vignette"></div>' +
    '<div class="dsu-watermark"></div>' +
    '<div class="dsu-grain"></div>' +
    '<div class="dsu-black">' +
      '<div class="dsu-black-inner"></div>' +
      '<div class="dsu-sweep"></div>' +
    '</div>' +
    '<div class="dsu-wash"></div>' +
    '<header class="dsu-brand">' +
      '<div class="dsu-brand-1"></div><div class="dsu-brand-2"></div>' +
      '<div class="dsu-brand-3"><b></b><span></span></div>' +
    '</header>' +
    '<div class="dsu-stepcount">INIT</div>' +
    '<div class="dsu-center">' +
      '<div class="dsu-status"><span class="dsu-status-zh"></span><i class="dsu-caret"></i></div>' +
      '<div class="dsu-rule"></div>' +
      '<div class="dsu-sub-en"></div>' +
      '<div class="dsu-logo"></div>' +
      '<div class="dsu-dots" hidden></div>' +
    '</div>' +
    '<div class="dsu-idline"></div>' +
    '<div class="dsu-reticle"></div>' +
    '<div class="dsu-hex"></div>' +
    '<div class="dsu-welcome">' +
      '<div class="dsu-w1">WELCOME</div>' +
      '<div class="dsu-w2"></div>' +
      '<div class="dsu-w3"></div>' +
      '<div class="dsu-w4"></div>' +
      '<div class="dsu-w5"></div>' +
    '</div>' +
    '<div class="dsu-action">' +
      '<div class="dsu-card" hidden></div>' +
      '<button class="dsu-btn" type="button">' +
        '<span class="dsu-btn-zh"></span><span class="dsu-btn-en"></span>' +
      '</button>' +
    '</div>' +
    '<div class="dsu-frame">' +
      '<i class="dsu-corner dsu-c-tl"></i><i class="dsu-corner dsu-c-tr"></i>' +
      '<i class="dsu-corner dsu-c-bl"></i><i class="dsu-corner dsu-c-br"></i>' +
      '<div class="dsu-scanline"></div>' +
    '</div>' +
    '<div class="dsu-voice"><i></i><i></i><i></i><i></i><i></i></div>' +
    '<div class="dsu-skip">SKIP ▸</div>' +
    '<footer class="dsu-foot"><span></span><i></i></footer>' +
    '<div class="dsu-sound-hint">CLICK ANYWHERE FOR SOUND</div>' +
    '<div class="dsu-subtitle">' +
      '<span class="dsu-sub-zh"></span><span class="dsu-sub-en2"></span>' +
    '</div>' +
    '<div class="dsu-progress"><i></i></div>' +
    '<div class="dsu-bloom"></div>' +
    '<div class="dsu-streak"></div>' +
    '<div class="dsu-flash"></div>'

  root.innerHTML = html

  if (backdropOn) {
    var backdropEl = el('div', 'dsu-backdrop')
    root.insertBefore(backdropEl, root.firstChild)
  }

  function q(sel) { return root.querySelector(sel) }
  ui.plate = q('.dsu-plate')
  ui.watermark = q('.dsu-watermark')
  ui.black = q('.dsu-black')
  ui.blackInner = q('.dsu-black-inner')
  ui.sweep = q('.dsu-sweep')
  ui.wash = q('.dsu-wash')
  ui.flash = q('.dsu-flash')
  ui.bloom = q('.dsu-bloom')
  ui.streak = q('.dsu-streak')
  ui.vignette = q('.dsu-vignette')
  ui.brand = q('.dsu-brand')
  ui.center = q('.dsu-center')
  ui.brand1 = q('.dsu-brand-1')
  ui.brand2 = q('.dsu-brand-2')
  ui.brand3b = q('.dsu-brand-3 b')
  ui.brand3s = q('.dsu-brand-3 span')
  ui.stepcount = q('.dsu-stepcount')
  ui.status = q('.dsu-status')
  ui.statusZh = q('.dsu-status-zh')
  ui.caret = q('.dsu-caret')
  ui.subEn = q('.dsu-sub-en')
  ui.rule = q('.dsu-rule')
  ui.logo = q('.dsu-logo')
  ui.dots = q('.dsu-dots')
  ui.idline = q('.dsu-idline')
  ui.reticle = q('.dsu-reticle')
  ui.hex = q('.dsu-hex')
  ui.welcome = q('.dsu-welcome')
  ui.w1 = q('.dsu-w1')
  ui.w2 = q('.dsu-w2')
  ui.w3 = q('.dsu-w3')
  ui.w4 = q('.dsu-w4')
  ui.w5 = q('.dsu-w5')
  ui.action = q('.dsu-action')
  ui.card = q('.dsu-card')
  ui.btn = q('.dsu-btn')
  ui.btnZh = q('.dsu-btn-zh')
  ui.btnEn = q('.dsu-btn-en')
  ui.skip = q('.dsu-skip')
  ui.foot = q('.dsu-foot')
  ui.footText = q('.dsu-foot span')
  ui.soundHint = q('.dsu-sound-hint')
  ui.subZh = q('.dsu-sub-zh')
  ui.subEn2 = q('.dsu-sub-en2')
  ui.progress = q('.dsu-progress')
  ui.bar = q('.dsu-progress i')
  ui.frame = q('.dsu-frame')
  ui.scanline = q('.dsu-scanline')
  ui.voice = q('.dsu-voice')

  ui.brand1.textContent = C.brand1
  ui.brand2.textContent = C.brand2
  ui.brand3b.textContent = C.brand3a
  ui.brand3s.textContent = C.brand3b
  ui.footText.textContent = C.footer
  ui.w2.textContent = C.welcomeBox
  ui.w4.textContent = 'ARIA · SESSION ESTABLISHED'
  ui.w5.textContent = 'OPERATOR: ' + C.identity + ' · CLEARANCE ' + C.accessLevel
  ui.idline.innerHTML = '<span class="dsu-id-prefix">· ID CONFIRMED : </span><span class="dsu-id-digits"></span>'
  ui.idDigits = ui.idline.querySelector('.dsu-id-digits')
  for (var idDigit = 0; idDigit < 10; idDigit++) {
    var digitNode = el('span', 'dsu-id-digit', '0')
    ui.idDigits.appendChild(digitNode)
  }

  ;(function blackStage() {
    var inner = ui.blackInner
    var mark = svgAriaMark('full', 'dsu-black-mark')
    inner.appendChild(mark)
    ui.blackMark = mark
    ui.blackZh = el('div', 'dsu-black-zh', C.orgZh)
    inner.appendChild(ui.blackZh)
    var en = el('div', 'dsu-black-en', C.orgEn)
    inner.appendChild(en)
    ui.blackEn = en
    ui.blackSub = el('div', 'dsu-black-sub', C.orgSub)
    inner.appendChild(ui.blackSub)
  })()

  ;(function logoStage() {
    var stack = el('div', 'dsu-mark-stack')
    ui.logo.appendChild(stack)
    ui.markStack = stack
    ui.markRing = null
    ui.markFull = null
  })()

  ;(function welcomeLogo() {
    ui.w3.appendChild(svgAriaMark('full', 'dsu-w3-mark'))
  })()

  ;(function watermark() {
    var boxes = [
      [0.60, 0.02, 0.16, 0.96], [0.78, 0.02, 0.16, 0.96], [0.96, 0.02, 0.16, 0.96],
      [0.05, 0.02, 0.10, 0.5]
    ]
    for (var i = 0; i < boxes.length; i++) {
      var b = boxes[i]
      var n = el('div', 'dsu-wm')
      n.style.left = (b[0] * 100) + '%'
      n.style.top = (b[1] * 100) + '%'
      n.style.width = (b[2] * 100) + '%'
      n.style.height = (b[3] * 100) + '%'
      ui.watermark.appendChild(n)
    }
  })()

  ;(function reticle() {
    var ns = 'http://www.w3.org/2000/svg'
    var svg = document.createElementNS(ns, 'svg')
    svg.setAttribute('viewBox', '0 0 400 400')
    function arc(cx, cy, r, a0, a1, cls, cap) {
      var rad = function (d) { return (d - 90) * Math.PI / 180 }
      var x0 = cx + r * Math.cos(rad(a0)), y0 = cy + r * Math.sin(rad(a0))
      var x1 = cx + r * Math.cos(rad(a1)), y1 = cy + r * Math.sin(rad(a1))
      var large = (a1 - a0) > 180 ? 1 : 0
      var p = document.createElementNS(ns, 'path')
      p.setAttribute('d', 'M' + x0.toFixed(2) + ' ' + y0.toFixed(2) +
        ' A' + r + ' ' + r + ' 0 ' + large + ' 1 ' + x1.toFixed(2) + ' ' + y1.toFixed(2))
      p.setAttribute('class', cls)
      if (cap) p.setAttribute('stroke-linecap', cap)
      return { node: p, x: x1, y: y1, x0: x0, y0: y0 }
    }
    var gA = document.createElementNS(ns, 'g')
    gA.setAttribute('class', 'dsu-ret-rot-a')
    var a = arc(200, 200, 150, 215, 505, 'dsu-ring-a', 'round')
    gA.appendChild(a.node)
    var da = document.createElementNS(ns, 'circle')
    da.setAttribute('class', 'dsu-dot-a')
    da.setAttribute('cx', a.x.toFixed(2)); da.setAttribute('cy', a.y.toFixed(2)); da.setAttribute('r', '7')
    gA.appendChild(da)
    svg.appendChild(gA)

    var gB = document.createElementNS(ns, 'g')
    gB.setAttribute('class', 'dsu-ret-rot-b')
    var b = arc(200, 200, 104, 200, 490, 'dsu-ring-b', 'round')
    gB.appendChild(b.node)
    var db = document.createElementNS(ns, 'circle')
    db.setAttribute('class', 'dsu-dot-b')
    db.setAttribute('cx', b.x0.toFixed(2)); db.setAttribute('cy', b.y0.toFixed(2)); db.setAttribute('r', '4')
    gB.appendChild(db)
    svg.appendChild(gB)

    var gC = document.createElementNS(ns, 'g')
    var bl = arc(200, 200, 62, 118, 242, 'dsu-bracket', 'round')
    var br = arc(200, 200, 62, 298, 62, 'dsu-bracket', 'round')
    gC.appendChild(bl.node); gC.appendChild(br.node)
    svg.appendChild(gC)

    var pts = [[152, 132], [252, 268], [278, 150]]
    for (var i = 0; i < pts.length; i++) {
      var c = document.createElementNS(ns, 'circle')
      c.setAttribute('class', 'dsu-dot-o')
      c.setAttribute('cx', pts[i][0]); c.setAttribute('cy', pts[i][1]); c.setAttribute('r', '2.8')
      svg.appendChild(c)
    }
    ui.reticle.appendChild(svg)
  })()

  var timers = []
  var waiters = []
  var skipped = false
  var finished = false
  var finaleStarted = false
  var hexTimer = null

  function ms(base) { return Math.round(base / C.speed) }

  function wait(base) {
    return new Promise(function (resolve) {
      if (skipped) return resolve()
      var done = false
      function fin() {
        if (done) return
        done = true
        var i = waiters.indexOf(fin)
        if (i >= 0) waiters.splice(i, 1)
        resolve()
      }
      var t = setTimeout(fin, Math.max(0, ms(base)))
      timers.push(t)
      waiters.push(fin)
    })
  }

  function waitAction() {
    return new Promise(function (resolve) {
      if (skipped || !C.requireInteraction) return resolve()
      disarmStall()
      var done = false
      function fin() {
        if (done) return
        done = true
        cleanup()
        armStall()
        resolve()
      }
      function onKey(e) {
        if (e.key === 'Enter' || e.key === ' ' || e.key === 'Spacebar') { e.preventDefault(); fin() }
      }
      function onClick(e) { e.preventDefault(); fin() }
      function cleanup() {
        ui.btn.removeEventListener('click', onClick)
        ui.action.removeEventListener('click', onClick)
        document.removeEventListener('keydown', onKey)
        var i = waiters.indexOf(fin)
        if (i >= 0) waiters.splice(i, 1)
      }
      ui.btn.addEventListener('click', onClick)
      ui.action.addEventListener('click', onClick)
      document.addEventListener('keydown', onKey)
      waiters.push(fin)
    })
  }

  function releaseAll() {
    for (var i = 0; i < timers.length; i++) clearTimeout(timers[i])
    timers.length = 0
    var list = waiters.slice()
    waiters.length = 0
    for (var j = 0; j < list.length; j++) { try { list[j]() } catch (err) { } }
  }

  function setProgress(p) {
    var pct = Math.max(0, Math.min(1, p))
    ui.bar.style.width = Math.round(pct * 100) + '%'
  }

  function refreshSoundHint() {
    if (!ui.soundHint) return
    var blocked = true
    try { blocked = audio.state() !== 'running' } catch (e) { }
    ui.soundHint.classList.toggle('dsu-in', blocked)
    try { window.__DSH_STARTUP_AUDIO_STATE__ = audio.state() } catch (e) { }
  }

  /** 六格阶段柱：走过的压暗、当前的拉满并点亮主题橙 */
  function setSlats() {}

  function sweep() {
    if (!ui.scanline) return
    ui.scanline.classList.remove('dsu-go')
    void ui.scanline.offsetWidth
    ui.scanline.classList.add('dsu-go')
  }

  function setSubtitle(zh, en) {
    ui.subZh.classList.remove('dsu-in')
    ui.subEn2.classList.remove('dsu-in')
    setTimeout(function () {
      ui.subZh.textContent = zh || ''
      ui.subEn2.textContent = en || ''
      ui.subZh.classList.add('dsu-in')
      if (en) ui.subEn2.classList.add('dsu-in')
    }, ms(140))
  }

  var identityRevealed = false
  function revealIdentity() {
    if (identityRevealed) return
    identityRevealed = true
    var target = String(C.identityId).padEnd(10, '0').slice(0, 10)
    var digits = ui.idDigits.querySelectorAll('.dsu-id-digit')
    ui.idline.animate(
      [{ opacity: 1 }, { opacity: 0.2 }, { opacity: 1 }],
      { duration: ms(180), easing: 'ease', fill: 'none' }
    )
    for (var i = 0; i < digits.length; i++) {
      (function (node, idx) {
        var stopAt = 160 + idx * 26
        var started = performance.now()
        var timer = setInterval(function () {
          if (performance.now() - started >= stopAt) {
            clearInterval(timer)
            node.textContent = target.charAt(idx)
            return
          }
          node.textContent = String(Math.floor(Math.random() * 10))
        }, 40)
      })(digits[i], i)
    }
  }

  function setStepCount(i, code) {
    ui.stepcount.textContent = code
    ui.stepcount.dataset.step = String(i).padStart(2, '0') + ' / ' + String(STEPS.length + 1).padStart(2, '0')
  }

  function startHex() {
    var lines = 12
    function line() {
      var s = ''
      for (var i = 0; i < 26; i++) {
        s += '0123456789ABCDEF'.charAt(Math.floor(Math.random() * 16))
        if (i % 2 === 1) s += ' '
      }
      return s
    }
    function paint() {
      var out = []
      for (var i = 0; i < lines; i++) out.push(line())
      ui.hex.innerHTML = out.join('<br>')
    }
    paint()
    ui.hex.classList.add('dsu-in')
    audio.tickRun()
    hexTimer = setInterval(paint, 110)
  }
  function stopHex() {
    if (hexTimer) { clearInterval(hexTimer); hexTimer = null }
    ui.hex.classList.remove('dsu-in')
  }

  function clamp01(v, lo, hi) {
    var n = Number(v)
    return isFinite(n) ? Math.min(hi, Math.max(lo, n)) : lo
  }

  var audio = (function () {
    var ctx = null
    var played = []
    var blockedCb = null
    try {
      var sfxStats = window.__DSH_SFX__ || (window.__DSH_SFX__ = {})
      if (typeof sfxStats.asset !== 'number') sfxStats.asset = 0
      if (typeof sfxStats.synth !== 'number') sfxStats.synth = 0
      if (typeof sfxStats.toneCalls !== 'number') sfxStats.toneCalls = 0
      if (typeof sfxStats.noiseCalls !== 'number') sfxStats.noiseCalls = 0
      if (!Array.isArray(sfxStats.plays)) sfxStats.plays = []
      if (!Array.isArray(sfxStats.tones)) sfxStats.tones = []
      if (!Array.isArray(sfxStats.noises)) sfxStats.noises = []
      if (!('first' in sfxStats)) sfxStats.first = null
    } catch (e) { }
    function ac(force) {
      if (!C.sound && !force) return null
      try {
        var AC = window.AudioContext || window.webkitAudioContext
        if (!AC) return null
        if (!ctx) ctx = new AC()
        if (ctx.state === 'suspended' && typeof ctx.resume === 'function') ctx.resume()
        return ctx
      } catch (e) { return null }
    }
    function vol(gain) { return Math.max(0.0002, (gain == null ? 0.05 : gain) * clamp01(C.soundVolume, 0, 1) * 2) }
    function tone(freq, dur, type, gain, delay, glideTo) {
      try {
        var stats = window.__DSH_SFX__
        if (stats) {
          stats.toneCalls = (stats.toneCalls || 0) + 1
          stats.synth = (stats.synth || 0) + 1
          stats.tones.push({
            at: Math.round(performance.now()),
            freq: freq,
            dur: dur,
            type: type || 'sine',
            gain: gain == null ? 0.05 : gain,
            delay: delay || 0,
            glideTo: glideTo || null
          })
        }
      } catch (e) { }
      var c = ac(); if (!c) return
      try {
        var t0 = c.currentTime + (delay || 0)
        var o = c.createOscillator(), g = c.createGain()
        o.type = type || 'sine'
        o.frequency.setValueAtTime(freq, t0)
        if (glideTo) o.frequency.exponentialRampToValueAtTime(glideTo, t0 + dur)
        g.gain.setValueAtTime(0.0001, t0)
        g.gain.exponentialRampToValueAtTime(vol(gain), t0 + Math.min(0.02, dur * 0.3))
        g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur)
        o.connect(g); g.connect(c.destination)
        o.start(t0); o.stop(t0 + dur + 0.03)
      } catch (e) { }
    }
    function noise(dur, gain) {
      try {
        var stats = window.__DSH_SFX__
        if (stats) {
          stats.noiseCalls = (stats.noiseCalls || 0) + 1
          stats.synth = (stats.synth || 0) + 1
          stats.noises.push({
            at: Math.round(performance.now()),
            dur: dur,
            gain: gain == null ? 0.05 : gain
          })
        }
      } catch (e) { }
      var c = ac(); if (!c) return
      try {
        var n = Math.floor(c.sampleRate * dur)
        var buf = c.createBuffer(1, n, c.sampleRate)
        var d = buf.getChannelData(0)
        for (var i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / n)
        var src = c.createBufferSource(); src.buffer = buf
        var f = c.createBiquadFilter(); f.type = 'bandpass'
        f.frequency.value = 1500; f.Q.value = 0.6
        var g = c.createGain(); g.gain.value = vol(gain)
        src.connect(f); f.connect(g); g.connect(c.destination)
        src.start()
      } catch (e) { }
    }
    var buffers = {}
    var fetching = {}
    function assetUrl(name) {
      return (C.assetBase || './assets/') + name + '.mp3'
    }
    function readAsset(name) {
      return new Promise(function (resolve) {
        var url = assetUrl(name)
        try {
          if (location.protocol === 'file:') {
            var xhr = new XMLHttpRequest()
            xhr.open('GET', url)
            xhr.responseType = 'arraybuffer'
            xhr.onload = function () { resolve(xhr.status === 0 || xhr.status === 200 ? xhr.response : null) }
            xhr.onerror = function () { resolve(null) }
            xhr.send()
            return
          }
          fetch(url)
            .then(function (r) { return r.ok ? r.arrayBuffer() : null })
            .then(resolve)
            .catch(function () { resolve(null) })
        } catch (e) { resolve(null) }
      })
    }
    function loadAsset(name) {
      if (C.sfx === 'synth') return
      if (buffers[name] || fetching[name]) return
      fetching[name] = true
      readAsset(name)
        .then(function (ab) { return ab ? ac().decodeAudioData(ab) : null })
        .then(function (buf) { if (buf) buffers[name] = buf })
        .catch(function () { })
    }
    var pending = {}
    function ensureAsset(name) {
      if (buffers[name]) return Promise.resolve(true)
      if (pending[name]) return pending[name]
      if (C.voiceSource === 'tts') return Promise.resolve(false)
      pending[name] = new Promise(function (resolve) {
        readAsset(name)
          .then(function (ab) { if (!ab) return null; return ac(true).decodeAudioData(ab) })
          .then(function (buf) {
            if (buf) { buffers[name] = buf; resolve(true) } else { resolve(false) }
          })
          .catch(function () { resolve(false) })
      })
      return pending[name]
    }

    /** 播素材并等它播完，resolve 实际时长(ms)。拿不到素材 resolve 0。
     *  onended 是唯一正常出口，但音频上下文挂起时它永远不会来 —— 加一道超时兜底，
     *  保证这一步的 Promise 一定会有结果，不会把用户永久锁在黑幕里。 */
    function playAssetAndWait(name, gain) {
      return new Promise(function (resolve) {
        var c = ac(true)
        var buf = buffers[name]
        if (!c || !buf) { resolve(0); return }
        if (c.state !== 'running') {
          if (blockedCb) { try { blockedCb() } catch (e) { } }
          setTimeout(function () { resolve(Math.round(buf.duration * 1000)) }, buf.duration * 1000)
          return
        }
        var done = false
        function fin(ms) {
          if (done) return
          done = true
          resolve(ms)
        }
        try {
          var src = c.createBufferSource()
          src.buffer = buf
          var g = c.createGain()
          g.gain.value = Math.min(1, (gain == null ? 0.85 : gain) * clamp01(C.voiceVolume, 0, 1) * 1.6)
          src.connect(g); g.connect(c.destination)
          src.onended = function () { fin(Math.round(buf.duration * 1000)) }
          src.start()
          played.push({ name: name, at: Math.round(performance.now()), state: c.state })
          var stats = window.__DSH_SFX__
          if (stats) {
            stats.asset += 1
            stats.plays.push({ at: Math.round(performance.now()), name: name, gain: gain == null ? 0.85 : gain })
            if (!stats.first) stats.first = { name: name, at: Math.round(performance.now()) }
          }
          setTimeout(function () { fin(Math.round(buf.duration * 1000)) }, buf.duration * 1000 + 1500)
        } catch (e) { fin(0) }
      })
    }

    function playAsset(name, gain) {
      var c = ac(); if (!c) return false
      if (c.state !== 'running') {
        if (blockedCb) { try { blockedCb() } catch (e) { } }
        return false
      }
      var buf = buffers[name]
      if (!buf) { loadAsset(name); return false }
      try {
        var src = c.createBufferSource()
        src.buffer = buf
        var g = c.createGain()
        g.gain.value = Math.min(1, (gain == null ? 0.55 : gain) * clamp01(C.soundVolume, 0, 1) * 2)
        src.connect(g); g.connect(c.destination)
        src.start()
        var stats = window.__DSH_SFX__
        if (stats) {
          stats.asset += 1
          stats.plays.push({ at: Math.round(performance.now()), name: name, gain: gain == null ? null : gain })
          if (!stats.first) stats.first = { name: name, at: Math.round(performance.now()) }
        }
        return true
      } catch (e) { return false }
    }

    return {
      resume: function () { var c = ac(); if (c && c.state === 'suspended' && typeof c.resume === 'function') { try { c.resume() } catch (e) { } } loadAsset('sfx-tick'); loadAsset('sfx-ticks-run') },
      preload: function () { loadAsset('sfx-tick'); loadAsset('sfx-ticks-run') },
      state: function () { return ctx ? ctx.state : 'none' },
      played: function () { return played.slice() },
      onBlocked: function (fn) { blockedCb = fn },
      onStateChange: function (fn) {
        if (!ctx) ac()
        if (ctx) { try { ctx.addEventListener('statechange', fn) } catch (e) { } }
      },
      ensureAsset: ensureAsset,
      playAssetAndWait: playAssetAndWait,
      tick: function () { if (!playAsset('sfx-tick', 0.45)) tone(1760, 0.035, 'square', 0.022) },
      confirm: function () { if (!playAsset('sfx-tick', 0.85)) { tone(660, 0.09, 'triangle', 0.07); tone(990, 0.17, 'triangle', 0.055, 0.085) } },
      tickRun: function () { playAsset('sfx-ticks-run', 0.5) },
      step: function () { if (!playAsset('sfx-tick', 0.6)) { tone(880, 0.05, 'sine', 0.05); tone(1320, 0.07, 'sine', 0.028, 0.045) } },
      hover: function () { tone(2200, 0.02, 'sine', 0.018) },
      sweep: function () { noise(0.75, 0.035) },
      cue: function () { tone(1046.5, 0.05, 'sine', 0.028); tone(1568, 0.06, 'sine', 0.02, 0.075) },
      rise: function () { tone(220, 1.1, 'sine', 0.032, 0, 990) },
      chime: function () {
        tone(659.25, 0.9, 'sine', 0.055)
        tone(830.61, 0.9, 'sine', 0.04, 0.09)
        tone(987.77, 1.3, 'sine', 0.045, 0.18)
      }
    }
  })()

  var voice = (function () {
    var supported = typeof window !== 'undefined' && !!window.speechSynthesis &&
      typeof window.SpeechSynthesisUtterance === 'function'
    var voices = []
    var picked = { en: null, zh: null }
    var meter = null
    var saidOnce = false
    var pending = { en: '', zh: '' }

    var NATURAL_HINTS = ['natural', 'neural', 'online', 'premium', 'enhanced', 'siri', 'google']
    var FEMALE_HINTS = [
      'aria', 'jenny', 'michelle', 'emma', 'ava', 'libby', 'sonia', 'maisie',
      'zira', 'samantha', 'karen', 'moira', 'tessa', 'victoria', 'serena', 'allison',
      'susan', 'fiona', 'hazel', 'female', 'woman',
      'xiaoxiao', 'xiaoyi', 'xiaomo', 'huihui', 'yaoyao', '晓晓', '晓伊', '女声'
    ]
    var MALE_HINTS = ['david', 'mark', 'guy', 'ryan', 'george', 'daniel', 'alex', 'fred',
      'male', 'yunxi', 'yunjian', 'kangkang']

    /** 给一个音色打分：神经网络 > 女声 > 语种吻合 > 本地 */
    function score(v, want) {
      var name = String(v.name || '').toLowerCase()
      var lang = String(v.lang || '').toLowerCase()
      var sc = 0
      for (var i = 0; i < NATURAL_HINTS.length; i++) {
        if (name.indexOf(NATURAL_HINTS[i]) !== -1) { sc += 60; break }
      }
      for (var j = 0; j < FEMALE_HINTS.length; j++) {
        if (name.indexOf(FEMALE_HINTS[j]) !== -1) { sc += 40; break }
      }
      for (var k = 0; k < MALE_HINTS.length; k++) {
        if (name.indexOf(MALE_HINTS[k]) !== -1) { sc -= 45; break }
      }
      if (lang.indexOf(want) === 0) sc += 25
      if (v.localService) sc += 4
      if (v.default) sc += 3
      return sc
    }

    /** 挑某语种最合适的一个音色（want 传 'en' / 'zh' 这样的两字母前缀） */
    function bestFor(want) {
      if (!voices.length) return null
      if (C.voiceName) {
        for (var i = 0; i < voices.length; i++) {
          var v = voices[i]
          if (v.name === C.voiceName && String(v.lang || '').toLowerCase().indexOf(want) === 0) return v
        }
      }
      var pool = []
      for (var j = 0; j < voices.length; j++) {
        if (String(voices[j].lang || '').toLowerCase().indexOf(want) === 0) pool.push(voices[j])
      }
      if (!pool.length) pool = voices.slice()
      var best = null
      var bs = -1e9
      for (var n = 0; n < pool.length; n++) {
        var sc = score(pool[n], want)
        if (sc > bs) { bs = sc; best = pool[n] }
      }
      return best
    }

    function setMeter(on) { if (meter) meter.classList.toggle('dsu-on', !!on) }

    function load() {
      if (!supported) return
      try { voices = window.speechSynthesis.getVoices() || [] } catch (e) { voices = [] }
      picked.en = bestFor('en')
      picked.zh = bestFor('zh')
    }

    /** 全大写名字有些引擎会一个字母一个字母念，转成 Title Case 更像在叫名字 */
    function spokenName(name) {
      return String(name || '').replace(/\S+/g, function (w) {
        return (/^[A-Z0-9.\-]+$/.test(w) && w.length > 1) ? w.charAt(0) + w.slice(1).toLowerCase() : w
      })
    }

    function utter(text, lang) {
      try {
        var u = new window.SpeechSynthesisUtterance(text)
        var v = lang.indexOf('zh') === 0 ? picked.zh : picked.en
        if (v) { u.voice = v; u.lang = v.lang || lang } else u.lang = lang
        u.rate = clamp01(C.voiceRate, 0.5, 2)
        u.pitch = clamp01(C.voicePitch, 0, 2)
        u.volume = clamp01(C.voiceVolume, 0, 1)
        u.onstart = function () { setMeter(true) }
        u.onend = function () { setMeter(false) }
        u.onerror = function () { setMeter(false) }
        window.speechSynthesis.speak(u)
        return true
      } catch (e) { return false }
    }

    /** 一句话的时长估算（个别引擎不触发 onend 时兜底；中文按字、英文按字符） */
    function estimateMs(items) {
      var chars = 0
      var rate = clamp01(C.voiceRate, 0.5, 2) || 1
      for (var i = 0; i < items.length; i++) {
        var t = String(items[i].t || '')
        chars += /[\u4e00-\u9fa5]/.test(t) ? t.length * 1.7 : t.length
      }
      return Math.round((chars / 13) * 1000 / rate) + 460
    }

    function buildUtter(text, lang) {
      var u = new window.SpeechSynthesisUtterance(text)
      var v = lang.indexOf('zh') === 0 ? picked.zh : picked.en
      if (v) { u.voice = v; u.lang = v.lang || lang } else u.lang = lang
      u.rate = clamp01(C.voiceRate, 0.5, 2)
      u.pitch = clamp01(C.voicePitch, 0, 2)
      u.volume = clamp01(C.voiceVolume, 0, 1)
      return u
    }

    return {
      supported: supported,
      load: load,
      attach: function (node) { meter = node },

      /**
       * 念一行，返回"这一行实际花了多久(ms)"的 Promise。
       *
       * 三个关键决定：
       *  - **不 cancel 上一句**。原来每步都 cancel，用户点快一点、或者
       *    hold 短于台词长度，语音就被硬生生掐断 —— 那正是要避免的。
       *    speechSynthesis 本身是队列，不 cancel 就是顺序播报。
       *  - 提示音响过之后留 `voiceLead` 的空白再开口，这是旁白的呼吸感。
       *  - 等 `onend` 才 resolve，动画据此决定这一步停多久；个别引擎不触发
       *    onend 时按估算兜底，绝不把动画卡死。
       */
      line: function (en, zh, asset) {
        if (asset && C.voice && C.voiceSource !== 'tts' && !finished) {
          return audio.ensureAsset(asset).then(function (ok) {
            if (!ok || finished) return 0
            if (C.voiceCue !== false) audio.cue()
            return audio.playAssetAndWait(asset, 0.85).then(function (ms) {
              if (ms > 0) setMeter(true)
              return ms
            })
          }).then(function (ms) {
            if (ms > 0) { saidOnce = true; return ms }
            return ttsLine(en, zh)
          })
        }
        return ttsLine(en, zh)
      },

      /** TTS 路径：素材缺失 / voiceSource=tts / 终幕那条动态名字 */
      tts: function (en, zh) { return ttsLine(en, zh) },

      /** 不等待的版本：设置页试听 / 任何"念完就行"的场合 */
      say: function (en, zh) { return this.line(en, zh) },

      /** 浏览器要求"先有用户手势"才放声：第一次点击/按键解锁 + 补播当前行 */
      unlock: function () {
        try { if (supported) window.speechSynthesis.resume() } catch (e) {}
        audio.resume()
        if (supported && !saidOnce) {
          try {
            var w = new window.SpeechSynthesisUtterance(' ')
            w.volume = 0
            var v = picked.en || picked.zh
            if (v) { w.voice = v; w.lang = v.lang }
            window.speechSynthesis.speak(w)
          } catch (e) { }
        }
        if (!saidOnce && C.voice && (pending.en || pending.zh)) this.say(pending.en, pending.zh)
      },
      speakName: spokenName,
      current: function () {
        var a = picked.en ? picked.en.name : ''
        var b = picked.zh ? picked.zh.name : ''
        return a === b ? a : (a + (b ? '  /  ' + b : ''))
      },
      listVoices: function () { return voices.slice() },
      /** 只有这里才真的掐断语音（跳过 / 揭幕） */
      stop: function () { try { if (supported) window.speechSynthesis.cancel() } catch (e) {} setMeter(false) }
    }

    /** TTS 合成并等它念完，resolve 实际时长(ms)；拿不到引擎时 resolve 0。 */
    function ttsLine(en, zh) {
      return new Promise(function (resolve) {
        if (!supported || !C.voice || finished) { resolve(0); return }
        pending = { en: en || '', zh: zh || '' }
        var items = []
        var mode = C.voiceLang
        if (mode === 'zh') { if (zh) items.push({ t: zh, l: 'zh-CN' }) }
        else if (mode === 'both') {
          if (zh) items.push({ t: zh, l: 'zh-CN' })
          if (en) items.push({ t: en, l: 'en-US' })
        } else if (en) { items.push({ t: en, l: 'en-US' }) }
        if (!items.length) { resolve(0); return }

        saidOnce = true
        if (C.voiceCue !== false) audio.cue()

        var startedAt = Date.now()
        var est = estimateMs(items)
        var lead = clamp01(C.voiceLead, 0, 1200)
        var settled = false
        var watchdog = null

        function settle() {
          if (settled) return
          settled = true
          if (watchdog) clearTimeout(watchdog)
          setMeter(false)
          resolve(Math.max(0, Date.now() - startedAt))
        }

        setTimeout(function () {
          if (finished) { settle(); return }
          var last = items.length - 1
          for (var i = 0; i <= last; i++) {
            var u = buildUtter(items[i].t, items[i].l)
            if (i === last) {
              u.onstart = function () { setMeter(true) }
              u.onend = settle
              u.onerror = settle
            }
            try { window.speechSynthesis.speak(u) } catch (e) { if (i === last) settle() }
          }
          watchdog = setTimeout(settle, est + 900)
        }, lead)
      })
    }
  })()

  voice.attach(q('.dsu-voice'))
  ;(function preloadVoices() {
    if (C.voiceSource === 'tts') return
    for (var i = 0; i < STEPS.length; i++) if (STEPS[i].audio) audio.ensureAsset(STEPS[i].audio)
    audio.ensureAsset('line-6')
    audio.preload()
  })()
  ;(function wireSound() {
    voice.load()
    if (voice.supported && typeof window.speechSynthesis.addEventListener === 'function') {
      try { window.speechSynthesis.addEventListener('voiceschanged', function () { voice.load() }) } catch (e) {}
    }
    var unlocked = false
    function unlock() {
      if (unlocked) return
      unlocked = true
      voice.unlock()
      document.removeEventListener('pointerdown', unlock, true)
      document.removeEventListener('keydown', unlock, true)
      document.removeEventListener('touchstart', unlock, true)
    }
    document.addEventListener('pointerdown', unlock, true)
    document.addEventListener('keydown', unlock, true)
    document.addEventListener('touchstart', unlock, true)
  })()

  function run() {
    window.__DSH_STARTUP_RUNNING__ = true
    armStall()
    chromeSync.hide()
    try {
      audio.resume()
      audio.onBlocked(refreshSoundHint)
      audio.onStateChange(refreshSoundHint)
    } catch (e) { }
    refreshSoundHint()
    setTimeout(refreshSoundHint, 260)
    return Promise.resolve()
      .then(function () { return wait(820) })
      .then(function () {
        ui.blackInner.classList.add('dsu-in')
        audio.rise()
        var lines = [
          [ui.blackZh, 0, '0.50em', '0.34em'],
          [ui.blackEn, 90, '0.62em', '0.20em'],
          [ui.blackSub, 180, '0.60em', '0.42em']
        ]
        lines.forEach(function (row) {
          var el = row[0], delay = row[1], from = row[2], to = row[3]
          if (!el) return
          el.style.opacity = '0'
          el.animate(
            [
              { opacity: 0, transform: 'translateY(0.35em)', letterSpacing: from, textIndent: from },
              { opacity: 1, transform: 'translateY(0)', letterSpacing: to, textIndent: to }
            ],
            { duration: ms(520), delay: ms(delay), easing: 'cubic-bezier(.16,.84,.24,1)', fill: 'both' }
          )
        })
        return wait(240)
      })
      .then(function () {
        return wait(880)
      })
      .then(function () {
        ui.sweep.classList.add('dsu-go')
        return wait(760)
      })
      .then(function () {
        ui.blackInner.classList.add('dsu-out')
        audio.sweep()
        ui.wash.style.transition = 'opacity ' + ms(220) + 'ms linear'
        ui.wash.style.opacity = '1'
        return wait(260)
      })
      .then(function () {
        ui.plate.style.transition = 'opacity ' + ms(900) + 'ms ease'
        ui.plate.style.opacity = '1'
        if (C.glass) {
          setTimeout(function () {
            try { root.style.background = 'transparent' } catch (e) { }
          }, ms(900) + 60)
        }
        ui.watermark.style.transition = 'opacity ' + ms(1100) + 'ms ease'
        ui.watermark.style.opacity = '1'
        ui.wash.style.transition = 'opacity ' + ms(720) + 'ms cubic-bezier(.2,.9,.2,1)'
        ui.wash.style.opacity = '0'
        ui.black.style.transition = 'opacity ' + ms(720) + 'ms ease'
        ui.black.style.opacity = '0'
        return wait(760)
      })
      .then(function () {
        ui.brand.classList.add('dsu-in')
        ui.foot.classList.add('dsu-in')
        ui.stepcount.classList.add('dsu-in')
        ui.idline.classList.add('dsu-in')
        ui.frame.classList.add('dsu-in')
        ui.vignette.classList.add('dsu-in')
        ui.voice.classList.add('dsu-in')
        setProgress(0.12)
        setStepCount(0, 'BOOT')
        setSubtitle('SYSTEM SELF-CHECK', 'INITIALIZING')
        ui.skip.classList.remove('dsu-in')
        return wait(700)
      })
      .then(function () { ui.black.style.display = 'none'; sweep() })
      .then(function () { return stepLoop() })
      .then(function () { return finale() })
      .catch(function (err) {
        try { console.warn('[dsh-startup-screen] 动画异常，直接揭幕：', err) } catch (e2) {}
        return finish()
      })
  }

  function markStatusStart(n, text) {
    try {
      var starts = window.__DSH_STATUS_START__ || (window.__DSH_STATUS_START__ = [])
      starts.push({ step: n, text: text, at: Math.round(performance.now() * 10) / 10 })
    } catch (e) { }
  }

  function recordFit(n, text) {
    try {
      var statusWidth = ui.status.getBoundingClientRect().width
      var ringDiameter = ui.reticle.getBoundingClientRect().width
      var hasRing = n === 5
      var available = hasRing ? ringDiameter : window.innerWidth
      var margin = (available - statusWidth) / 2
      var row = {
        step: n,
        text: text,
        scope: hasRing ? 'ring' : 'viewport',
        statusWidth: Math.round(statusWidth * 10) / 10,
        ringDiameter: Math.round(ringDiameter * 10) / 10,
        sideMargin: Math.round(margin * 10) / 10,
        pass: hasRing ? statusWidth + 80 <= ringDiameter : statusWidth <= window.innerWidth
      }
      var fit = window.__DSH_STARTUP_FIT__ || (window.__DSH_STARTUP_FIT__ = [])
      fit.push(row)
      if (!row.pass) {
        console.warn('[dsh-startup-screen] fit failed', row)
      }
    } catch (e) { }
  }

  function stepLoop() {
    var chain = Promise.resolve()
    STEPS.forEach(function (step, i) {
      chain = chain.then(function () {
        if (finished || finaleStarted || stale()) return
        armStall()
        var n = i + 1
        ui.center.classList.toggle('dsu-step5-tags', n === 5)
        if (n === 5 && ui.markRing && ui.markFull) {
          ui.logo.classList.remove('dsu-in')
          ui.logo.style.height = '0'
          ui.logo.style.marginTop = '0'
          ui.dots.style.marginTop = '0'
          ui.dots.hidden = true
          ;[ui.markRing, ui.markFull].forEach(function (m) {
            try { m.getAnimations().forEach(function (a) { a.cancel() }) } catch (e) { }
            m.style.setProperty('opacity', '0', 'important')
            m.style.visibility = 'hidden'
          })
        }
        setStepCount(n, step.badge)
        if (n === 2) revealIdentity()
        setProgress(step.progress)
        setSubtitle(step.log, step.logEn)
        audio.step()
        var spoke = voice.line(step.say, step.zh, step.audio)

        ui.status.classList.toggle('dsu-zhline', true)
        ui.status.classList.remove('dsu-in')
        ui.subEn.classList.remove('dsu-in')
        void ui.status.offsetWidth
        markStatusStart(n, step.zh)
        var charCb = null
        window.__DSH_STEP_DURATION__ = Math.round(step.zh.length * 46)
        typeIn(ui.statusZh, step.zh, 46, charCb, n === 3 ? 'step3' : (n === 4 ? 'step4' : ''))
        if (n === 5) {
          var sw = ui.statusZh.getBoundingClientRect().width
          ui.rule.style.width = Math.min(530, sw) + 'px'
        }
        if (n !== 4) audio.tickRun()
        if (n === 4) setupStep4()
        typeIn(ui.subEn, step.en, 13)
        ui.caret.classList.toggle('dsu-on', !!step.action && step.action !== 'auto')
        recordFit(n, step.zh)
        requestAnimationFrame(function () {
          if (finished) return
          ui.status.classList.add('dsu-in')
          ui.subEn.classList.add('dsu-in')
        })
        ui.rule.classList.add('dsu-in')

        if (step.assembleLogo) setupStep3()
        if (step.reticle) {
          ui.dots.hidden = true
          ui.reticle.classList.add('dsu-in')
          sweep()
        }
        if (step.hex) startHex()

        function holdFor(spoken) {
          var target = Math.max(ms(step.hold), (spoken || 0) + ms(240))
          return wait(Math.max(0, target - (spoken || 0)))
        }

        if (step.action === 'grant' || step.action === 'confirm') {
          showAction(step)
          return wait(520).then(function () { return waitAction() }).then(function () {
            hideAction()
            audio.confirm()
            ui.caret.classList.remove('dsu-on')
            return spoke
          }).then(function () {
            return wait(ms(600))
          })
        }
        if (step.hex) {
          return spoke.then(holdFor).then(function () { stopHex() })
        }
        return spoke.then(holdFor)
      })
    })
    return chain
  }

  function layoutMark() {
    var targetDotsY = 560
    ui.logo.style.transition = 'none'
    ui.logo.style.position = 'absolute'
    ui.logo.style.left = '50%'
    ui.logo.style.transform = 'translateX(-50%)'
    ui.logo.style.margin = '0'
    ui.logo.style.height = '96px'
    ui.logo.style.top = '0px'
    ui.dots.style.position = 'absolute'
    ui.dots.style.left = '50%'
    ui.dots.style.transform = 'translateX(-50%)'
    ui.dots.style.margin = '0'
    ui.dots.style.top = '0px'
    ui.dots.hidden = false
    var center = ui.center.getBoundingClientRect()
    var sub = ui.subEn.getBoundingClientRect()
    var available = targetDotsY - sub.bottom
    var h = 96
    if (available < h / 0.92) h = available * 0.92
    var w = h * 407 / 447
    var gap = (available - h) / 2
    ui.logo.style.height = h + 'px'
    ui.logo.style.top = (sub.bottom + gap - center.top) + 'px'
    ui.dots.style.top = (targetDotsY - center.top) + 'px'
    ui.markStack.style.width = w + 'px'
    ui.markStack.style.height = h + 'px'
    var icon = ui.markStack.getBoundingClientRect()
    var dots = ui.dots.getBoundingClientRect()
    window.__DSH_GEOM__ = {
      subBottom: Math.round(sub.bottom * 10) / 10,
      dotsTop: Math.round(dots.top * 10) / 10,
      iconTop: Math.round(icon.top * 10) / 10,
      iconBottom: Math.round(icon.bottom * 10) / 10,
      iconHeight: Math.round(icon.height * 10) / 10,
      iconWidth: Math.round(icon.width * 10) / 10,
      available: Math.round(available * 10) / 10,
      gapTop: Math.round((icon.top - sub.bottom) * 10) / 10,
      gapBottom: Math.round((dots.top - icon.bottom) * 10) / 10
    }
  }

  function animateShape(el, duration, delay, from, to) {
    var s = el.animate(
      [{ transform: 'scale(' + from + ')' }, { transform: 'scale(' + to + ')' }],
      { duration: ms(duration), delay: ms(delay), easing: 'cubic-bezier(.22,.61,.36,1)', fill: 'both' }
    )
    var o = el.animate(
      [{ opacity: 0 }, { opacity: 1 }],
      { duration: ms(duration), delay: ms(delay), easing: 'cubic-bezier(.22,.61,.36,1)', fill: 'both' }
    )
    return Promise.all([s.finished, o.finished])
  }

  function setupStep3() {
    ui.logo.classList.add('dsu-in')
    ui.dots.hidden = false
    var ring = ui.markRing
    if (!ring) {
      ring = svgAriaMark('rings', 'dsu-mark-ring')
      ui.markStack.appendChild(ring)
      ui.markRing = ring
    }
    ring.style.display = 'block'
    ring.style.opacity = '1'
    var circles = ring.querySelectorAll('circle')
    var groups = ring.querySelectorAll('.dsu-ring-g')
    if (groups.length !== circles.length) {
      for (var c = 0; c < circles.length; c++) {
        var g = document.createElementNS('http://www.w3.org/2000/svg', 'g')
        g.setAttribute('class', 'dsu-ring-g')
        circles[c].parentNode.insertBefore(g, circles[c])
        g.appendChild(circles[c])
      }
      groups = ring.querySelectorAll('.dsu-ring-g')
    }
    function ringTransform(scale) {
      return 'translate(203.5 223.5) scale(' + scale + ') translate(-203.5 -223.5)'
    }
    function easeOut(p) {
      return 1 - Math.pow(1 - p, 3)
    }
    for (var i = 0; i < groups.length; i++) {
      groups[i].style.removeProperty('transform')
      groups[i].style.opacity = '0'
      groups[i].setAttribute('transform', ringTransform(0.55))
    }
    layoutMark()
    var T = window.__DSH_STEP_DURATION__ || 1058
    requestAnimationFrame(function () {
      var started = performance.now()
      window.__DSH_SHAPE__ = window.__DSH_SHAPE__ || { step3: {}, step4: {} }
      window.__DSH_SHAPE__.step3 = { start: started, duration: T, samples: [] }
      function frame(now) {
        var p = Math.min(1, (now - started) / T)
        var outerP = Math.min(1, p / 0.50)
        var innerP = Math.min(1, Math.max(0, (p - 0.50) / 0.50))
        var outerScale = 0.55 + (1 - 0.55) * easeOut(outerP)
        var innerScale = 0.55 + (1 - 0.55) * easeOut(innerP)
        if (groups[0]) {
          groups[0].setAttribute('transform', ringTransform(outerScale))
          groups[0].style.opacity = String(easeOut(outerP))
        }
        if (groups[1]) {
          groups[1].setAttribute('transform', ringTransform(innerScale))
          groups[1].style.opacity = String(easeOut(innerP))
        }
        if (p < 1) requestAnimationFrame(frame)
        else window.__DSH_SHAPE__.step3.end = performance.now()
      }
      requestAnimationFrame(frame)
    })
    return Promise.resolve()
  }

  function setupStep4() {
    var star = ui.markFull
    var ring = ui.markRing
    if (!star) {
      star = svgAriaMark('star', 'dsu-mark-star')
      var wrap = el('div', 'dsu-star-wrap')
      ui.markStack.appendChild(wrap)
      wrap.appendChild(star)
      ui.markStarWrap = wrap
      ui.markFull = star
    }
    star.style.display = 'block'
    star.style.transformOrigin = '50% 50%'
    star.style.transformBox = 'fill-box'
    star.style.transform = 'rotate(-90deg)'
    star.style.opacity = '0'
    if (ui.markStarWrap) ui.markStarWrap.style.transform = 'scale(.55)'
    layoutMark()
    var T = window.__DSH_STEP_DURATION__ || 874
    requestAnimationFrame(function () {
      window.__DSH_SHAPE__ = window.__DSH_SHAPE__ || { step3: {}, step4: {} }
      window.__DSH_SHAPE__.step4 = { start: performance.now(), duration: T, samples: [] }
      var ease = 'cubic-bezier(.22,.61,.36,1)'
      var rot = star.animate(
        [{ transform: 'rotate(-90deg)' }, { transform: 'rotate(0deg)' }],
        { duration: ms(T), easing: ease, fill: 'forwards' }
      )
      var sc = ui.markStarWrap.animate(
        [{ transform: 'scale(.55)' }, { transform: 'scale(1)' }],
        { duration: ms(T), easing: ease, fill: 'forwards' }
      )
      var op = star.animate(
        [{ opacity: 0 }, { opacity: 1 }],
        { duration: ms(T), easing: ease, fill: 'forwards' }
      )
      Promise.all([rot.finished, sc.finished, op.finished]).then(function () {
        window.__DSH_SHAPE__.step4.end = performance.now()
      })
    })
  }

  function showAction(step) {
    ui.btnZh.textContent = step.btnZh
    ui.btnEn.textContent = step.btnEn
    ui.btnEn.hidden = !step.btnEn
    ui.card.hidden = step.action !== 'confirm'
    if (step.action === 'confirm') {
      ui.card.innerHTML = ''
      var rows = [
        ['NAME', C.identity, true],
        ['ID', C.identityId, false],
        ['CLEARANCE', C.accessLevel, false]
      ]
      rows.forEach(function (r) {
        var row = el('div', 'dsu-card-row')
        row.appendChild(el('span', null, r[0]))
        row.appendChild(el('b', r[2] ? 'dsu-zhname' : null, r[1]))
        ui.card.appendChild(row)
      })
    }
    ui.action.classList.add('dsu-in')
    ui.btn.classList.add('dsu-pulse')
  }

  function hideAction() {
    ui.action.classList.remove('dsu-in')
    ui.btn.classList.remove('dsu-pulse')
  }

  function consoleHostReady() {
    var frame = document.getElementById('console-host')
    return !!(frame && frame.dataset && frame.dataset.ready === '1')
  }

  function waitForConsoleHost(limit) {
    if (consoleHostReady()) return Promise.resolve(true)
    return new Promise(function (resolve) {
      var startedAt = Date.now()
      var timer = setInterval(function () {
        if (consoleHostReady()) {
          clearInterval(timer)
          resolve(true)
          return
        }
        if (Date.now() - startedAt >= limit) {
          clearInterval(timer)
          resolve(false)
        }
      }, 50)
    })
  }

  function finale() {
    if (finished || stale() || finaleStarted) return Promise.resolve()
    finaleStarted = true
    armStall()
    setStepCount(6, 'SESSION')
    setProgress(1)
    setSubtitle('Identity verified, session established', 'SESSION ESTABLISHED')
    var w3mark = ui.w3.querySelector('.dsu-w3-mark')
    if (w3mark) {
      ui.w3.style.display = 'none'
      ;[w3mark.querySelector('[data-aria-layer="rings"]'), w3mark.querySelector('[data-aria-layer="star"]')].forEach(function (m) {
        if (!m) return
        m.style.setProperty('opacity', '0', 'important')
        m.style.visibility = 'hidden'
      })
    }
    audio.chime()
    var welcome = null

    ui.status.classList.remove('dsu-in')
    ui.subEn.classList.remove('dsu-in')
    ui.rule.classList.remove('dsu-in')
    ui.reticle.classList.remove('dsu-in')
    stopHex()
    ui.center.classList.add('dsu-off')
    ui.dots.hidden = true

    return wait(360)
      .then(function () {
        ui.welcome.classList.add('dsu-in')
        welcome = voice.line(null, null, 'line-6')
        return wait(420)
      })
      .then(function () {
        void ui.welcome.offsetWidth
        ui.w1.classList.add('dsu-on')
        ui.w2.classList.add('dsu-on')
        ui.w4.classList.add('dsu-on')
        return wait(640)
      })
      .then(function () {
        root.classList.add('dsu-peak')
        var w1r = ui.w1.getBoundingClientRect()
        var w2r = ui.w2.getBoundingClientRect()
        var mid = (w1r.bottom + w2r.top) / 2
        var before = parseFloat(getComputedStyle(ui.bloom).top) || 0
        window.__DSH_BLOOM__ = { before: Math.round(before * 10) / 10, after: Math.round(mid * 10) / 10 }
        ui.bloom.style.top = mid + 'px'
        ui.bloom.classList.add('dsu-go')
        ui.streak.classList.add('dsu-go')
        return wait(430)
      })
      .then(function () {
        return waitForConsoleHost(15000).then(function (ready) {
          if (!ready) {
            return new Promise(function () {})
          }
          ui.flash.style.transition = 'opacity ' + ms(70) + 'ms linear'
          ui.flash.style.opacity = C.theme === 'dark' ? '0.18' : '0.72'
          return wait(80).then(function () {
            window.__DSH_SPLASH_PEAK__ = true
            document.documentElement.dataset.handoff = '1'
            try { window.dispatchEvent(new CustomEvent('dsh-startup:peak')) } catch (e) { }
            var overlay = document.getElementById('handoff-flash')
            var frame = document.getElementById('console-host')
            var handoffTimes = window.__DSH_HANDOFF_TIMES__ = { peak: Date.now() }
            if (overlay && frame && root) {
              var peak = C.theme === 'dark' ? '0.18' : '0.72'
              root.style.setProperty('display', 'none', 'important')
              frame.style.setProperty('opacity', '1', 'important')
              overlay.style.background = C.theme === 'dark' ? '#f2f1ee' : '#fff'
              overlay.style.transition = 'none'
              overlay.style.setProperty('opacity', peak, 'important')
              void overlay.offsetWidth
              requestAnimationFrame(function () {
                handoffTimes.fadeStart = Date.now()
                overlay.style.transition = 'opacity ' + ms(340) + 'ms ease-out'
                overlay.style.setProperty('opacity', '0', 'important')
                setTimeout(function () { handoffTimes.fadeEnd = Date.now() }, 340)
              })
            }
            return new Promise(function (resolve) {
              window.__DSH_SPLASH_RELEASE_PEAK__ = function () { resolve() }
            })
          })
        })
      })
      .then(function () { return welcome })
      .then(function () {
        window.__DSH_SPLASH_FINALE_DONE__ = true
        try { window.dispatchEvent(new CustomEvent('dsh-startup:finale')) } catch (e) { }
        return new Promise(function (resolve) { window.__DSH_SPLASH_RELEASE__ = resolve })
      })
      .then(function () {
        root.classList.add('dsu-handoff')
        return wait(780)
      })
      .then(function () { return finish() })
  }

  function finish() {
    if (finished) return
    finished = true
    window.__DSH_STARTUP_FINISHED__ = true
    disarmStall()
    chromeSync.show()
    try { restoreAppBackdrop() } catch (e) { }
    endStartupExposure()
    releaseAll()
    stopHex()
    voice.stop()
    try {
      if (C.mode === 'session') window.sessionStorage.setItem('dsh-startup-screen:shown', '1')
      if (C.mode === 'daily') {
        window.localStorage.setItem('dsh-startup-screen:day', new Date().toISOString().slice(0, 10))
      }
    } catch (err) { }
    /* Also drop html.dsu-lock, or the main UI can never scroll after the handoff. */
    document.documentElement.classList.remove('dsu-lock')
    document.documentElement.style.overflow = ''
    if (document.body) document.body.style.overflow = ''
    root.classList.remove('dsu-boot')
    root.classList.add('dsu-gone')
    setTimeout(function () {
      if (root && root.parentNode) root.parentNode.removeChild(root)
      try { window.dispatchEvent(new CustomEvent('dsh-startup:done')) } catch (err) { }
    }, ms(900))
  }

  function requestSkip() {
    if (skipped || finished) return
    skipped = true
    releaseAll()
    finish()
  }

  function skipToFinale() {
    if (finished || finaleStarted) return
    releaseAll()
    stopHex()
    hideAction()
    ui.caret.classList.remove('dsu-on')
    if (ui.black) ui.black.style.display = 'none'
    if (ui.skip) {
      ui.skip.hidden = true
      ui.skip.classList.remove('dsu-in')
    }
    finale().catch(function () { finish() })
  }

  if (ui.skip) {
    ui.skip.hidden = true
    ui.skip.classList.remove('dsu-in')
    ui.skip.textContent = ''
  }
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') skipToFinale()
  })

  window.__DSH_STARTUP_API__ = {
    speak: function (en, zh) { voice.say(en, zh) },
    speakName: function (n) { return voice.speakName(n) },
    get voice() { return voice.current() },
    replay: injectSelf,
    skip: requestSkip,
    finish: finish,
    dispose: dispose,
    config: C,
    audio: { state: function () { return audio.state() }, played: function () { return audio.played() } }
  }

  document.documentElement.classList.add('dsu-lock')
  document.documentElement.style.overflow = 'hidden'
  if (document.body) document.body.style.overflow = 'hidden'
  setProgress(0.05)
  root.classList.remove('dsu-boot')

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { run() })
  } else {
    run()
  }
})()
