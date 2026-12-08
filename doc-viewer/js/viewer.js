/* Document viewer: flip (front/back), front-only, or multi-page.
   Reads window.DOC and window.DOC_TERMS. No frameworks. Works offline.
   Based on the GCHS capias prototype. */
(function () {
  'use strict';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };

  var cfg = window.DOC || {};
  var pages = cfg.pages || [];
  var mode = cfg.mode || (pages.length <= 1 ? 'front-only' : (pages.length === 2 && pages.some(function (p) { return p.role === 'back'; }) ? 'flip' : 'pages'));

  var stage = $('#stage'), card = $('#card');
  var faceF = $('#faceFront'), faceB = $('#faceBack');
  var imgF = $('#imgFront'), imgB = $('#imgBack');
  var loupe = $('#loupe');
  var flipBtn = $('#flipBtn'), rotBtn = $('#rotBtn'), loupeBtn = $('#loupeBtn'), fullBtn = $('#fullBtn');
  var prevBtn = $('#prevSide'), nextBtn = $('#nextSide');
  var live = $('#live');
  var viewer = $('#viewer');

  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)');
  var finePointer = window.matchMedia && window.matchMedia('(pointer: fine)').matches;
  var state = { index: 0, rot: false, loupe: !!finePointer, busy: false, touchLoupe: false };
  var ZOOM = 2.5;
  var ratios = pages.map(function () { return 0.65; });
  var hasViewer = !!(card && pages.length);

  function say(msg) { if (!live) return; live.textContent = ''; setTimeout(function () { live.textContent = msg; }, 30); }
  function prefersReduced() { return reduce && reduce.matches; }
  var toastEl = $('#toast'), toastTimer;
  function toast(msg) {
    if (!toastEl) return;
    toastEl.textContent = msg; toastEl.classList.add('show');
    clearTimeout(toastTimer); toastTimer = setTimeout(function () { toastEl.classList.remove('show'); }, 2800);
  }

  function pageAt(i) { return pages[(i + pages.length) % pages.length]; }
  function evenFace() { return state.index % 2 === 0; }
  function currentImg() { return evenFace() ? imgF : imgB; }

  function setRatioFrom(img, i) {
    if (img && img.naturalWidth) ratios[i] = img.naturalHeight / img.naturalWidth;
  }
  pages.forEach(function (p, i) {
    var im = new Image();
    im.onload = function () { setRatioFrom(im, i); if (hasViewer) layout(); };
    im.src = p.src;
  });

  function layout() {
    if (!card) return;
    var W = card.clientWidth || 600;
    var frontI = evenFace() ? state.index : state.index - 1;
    var backI = evenFace() ? state.index + 1 : state.index;
    var rF = ratios[Math.max(0, frontI)] || 0.65;
    var rB = ratios[Math.min(pages.length - 1, backI)] || rF;
    if (imgF) { imgF.style.width = '100%'; imgF.style.height = 'auto'; }
    card.style.height = (W * (evenFace() ? rF : rB)) + 'px';
  }

  function setInert(el, on) {
    if (!el) return;
    if (on) { el.setAttribute('inert', ''); el.setAttribute('aria-hidden', 'true'); }
    else { el.removeAttribute('inert'); el.removeAttribute('aria-hidden'); }
  }

  function hideInactive() {
    if (!faceF) return;
    var showF = evenFace();
    faceF.classList.toggle('is-hidden', !showF);
    if (faceB) faceB.classList.toggle('is-hidden', showF);
  }
  function showBoth() {
    if (faceF) faceF.classList.remove('is-hidden');
    if (faceB) faceB.classList.remove('is-hidden');
  }

  function assignFaces() {
    if (!hasViewer) return;
    var a = evenFace() ? state.index : state.index - 1;
    var b = a + 1;
    if (imgF && pages[a]) {
      imgF.src = pages[a].src;
      imgF.alt = pages[a].alt || '';
      imgF.classList.add('scan', 'no-invert');
    }
    if (imgB) {
      if (pages[b]) {
        imgB.src = pages[b].src;
        imgB.alt = pages[b].alt || '';
        imgB.classList.add('scan', 'no-invert');
        imgB.hidden = false;
      } else {
        imgB.removeAttribute('src');
        imgB.hidden = true;
      }
    }
    card.setAttribute('data-side', evenFace() ? 'front' : 'back');
    setInert(faceF, !evenFace());
    setInert(faceB, evenFace() || !pages[b]);
    $$('.pager .dot').forEach(function (d, i) {
      d.setAttribute('aria-current', i === state.index ? 'true' : 'false');
    });
    if (prevBtn) prevBtn.disabled = state.index === 0;
    if (nextBtn) nextBtn.disabled = state.index >= pages.length - 1;
    if (flipBtn) {
      if (mode === 'front-only' || pages.length < 2) flipBtn.hidden = true;
      else {
        flipBtn.hidden = false;
        flipBtn.textContent = evenFace() ? (pages.length === 2 ? 'Turn over' : 'Next page') : (pages.length === 2 ? 'Turn back to front' : 'Previous page');
      }
    }
    if (rotBtn) rotBtn.hidden = true;
    var tabF = $('#tab-front'), tabB = $('#tab-back');
    if (tabF) {
      tabF.setAttribute('aria-selected', String(evenFace()));
      tabF.tabIndex = evenFace() ? 0 : -1;
    }
    if (tabB) {
      tabB.setAttribute('aria-selected', String(!evenFace()));
      tabB.tabIndex = evenFace() ? -1 : 0;
      tabB.hidden = pages.length < 2;
    }
    $$('.tpanel').forEach(function (p, i) { p.hidden = i !== state.index; });
    var label = $('#pageLabel');
    if (label) label.textContent = (pages[state.index].label || ('Page ' + (state.index + 1))) + ' of ' + pages.length;
    layout();
  }

  function goIndex(i, announce) {
    if (!hasViewer || i === state.index || state.busy || i < 0 || i >= pages.length) return;
    hideLoupe();
    closeNote();
    state.busy = true;
    showBoth();
    void card.offsetWidth;
    state.index = i;
    assignFaces();
    if (announce !== false) say('Showing ' + (pages[i].label || ('page ' + (i + 1))) + '.');
    var wait = prefersReduced() ? 0 : 760;
    setTimeout(function () { hideInactive(); state.busy = false; }, wait);
  }

  function goSideName(side) {
    if (side === 'front') { goIndex(0); return; }
    var i = -1;
    pages.forEach(function (p, n) { if (i < 0 && p.role === 'back') i = n; });
    goIndex(i >= 0 ? i : Math.min(1, pages.length - 1));
  }

  /* ---------------- magnifier ---------------- */
  function hideLoupe() {
    if (!loupe) return;
    loupe.classList.remove('on');
    loupe.setAttribute('aria-hidden', 'true');
    /* Never use the hidden attribute: [hidden] { display: none !important } would
       beat .loupe.on { display: block }, which is what broke the magnifier. */
    loupe.removeAttribute('hidden');
    if (stage) stage.classList.remove('loupe-on');
  }

  function moveLoupe(cx, cy, touch) {
    if (!loupe || !state.loupe || !hasViewer) return;
    if (state.busy) { hideLoupe(); return; }
    var img = currentImg();
    if (!img || !img.getAttribute('src')) { hideLoupe(); return; }
    var r = img.getBoundingClientRect();
    if (cx < r.left || cx > r.right || cy < r.top || cy > r.bottom) { hideLoupe(); return; }
    var L = loupe.offsetWidth || 180;
    var sr = stage.getBoundingClientRect();
    var x = cx - r.left, y = cy - r.top;
    loupe.style.backgroundImage = 'url("' + img.getAttribute('src') + '")';
    loupe.style.backgroundSize = (r.width * ZOOM) + 'px ' + (r.height * ZOOM) + 'px';
    loupe.style.backgroundPosition = (-(x * ZOOM - L / 2 + 4)) + 'px ' + (-(y * ZOOM - L / 2 + 4)) + 'px';
    var lx = cx - sr.left - L / 2, ly = cy - sr.top - L / 2;
    if (touch) {
      var up = ly - L * 0.7;
      ly = (up + sr.top > 4) ? up : ly + L * 0.8;
    }
    loupe.style.left = lx + 'px';
    loupe.style.top = ly + 'px';
    loupe.removeAttribute('hidden');
    loupe.setAttribute('aria-hidden', 'false');
    loupe.classList.add('on');
    if (stage) stage.classList.add('loupe-on');
  }

  function setLoupe(on) {
    state.loupe = on;
    if (loupeBtn) loupeBtn.setAttribute('aria-pressed', String(on));
    if (!on) hideLoupe();
    state.touchLoupe = on && !finePointer;
    if (stage) stage.style.touchAction = state.touchLoupe ? 'none' : 'pan-y';
    say(on ? 'Magnifier on.' : 'Magnifier off.');
  }

  if (hasViewer && stage && loupe) {
    var ptr = null, holdTimer = null, suppressClick = false;
    stage.addEventListener('pointermove', function (e) {
      if (e.pointerType === 'mouse' || e.pointerType === 'pen') {
        if (state.loupe) moveLoupe(e.clientX, e.clientY, false);
        return;
      }
      if (!ptr) return;
      var dx = e.clientX - ptr.x, dy = e.clientY - ptr.y;
      if (ptr.holding || state.touchLoupe) { moveLoupe(e.clientX, e.clientY, true); suppressClick = true; return; }
      if (Math.abs(dx) > 10 || Math.abs(dy) > 10) clearTimeout(holdTimer);
    });
    stage.addEventListener('pointerleave', function (e) { if (e.pointerType === 'mouse') hideLoupe(); });
    stage.addEventListener('pointerdown', function (e) {
      if (e.pointerType === 'mouse') return;
      ptr = { x: e.clientX, y: e.clientY, holding: false, id: e.pointerId };
      suppressClick = false;
      if (state.touchLoupe) { moveLoupe(e.clientX, e.clientY, true); return; }
      clearTimeout(holdTimer);
      holdTimer = setTimeout(function () {
        if (!ptr) return;
        ptr.holding = true; suppressClick = true;
        stage.style.touchAction = 'none';
        moveLoupe(ptr.x, ptr.y, true);
      }, 450);
    });
    function endPointer(e) {
      if (!ptr) return;
      clearTimeout(holdTimer);
      var dx = e.clientX - ptr.x, dy = e.clientY - ptr.y, wasLoupe = ptr.holding || state.touchLoupe;
      ptr = null;
      hideLoupe();
      stage.style.touchAction = state.touchLoupe ? 'none' : 'pan-y';
      if (!wasLoupe && e.type === 'pointerup' && Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.5) {
        suppressClick = true;
        if (dx < 0) goIndex(Math.min(state.index + 1, pages.length - 1));
        else goIndex(Math.max(state.index - 1, 0));
      }
    }
    stage.addEventListener('pointerup', endPointer);
    stage.addEventListener('pointercancel', endPointer);
    stage.addEventListener('contextmenu', function (e) { if (ptr && ptr.holding) e.preventDefault(); });
    stage.addEventListener('click', function (e) {
      if (suppressClick) { suppressClick = false; return; }
      if (e.target && e.target.tagName === 'IMG') openFull();
    });
  }

  if (loupeBtn) {
    loupeBtn.setAttribute('aria-pressed', String(!!state.loupe));
    loupeBtn.addEventListener('click', function () { setLoupe(!state.loupe); });
  }
  if (flipBtn) flipBtn.addEventListener('click', function () {
    goIndex(evenFace() ? Math.min(state.index + 1, pages.length - 1) : Math.max(state.index - 1, 0));
  });
  if (prevBtn) prevBtn.addEventListener('click', function () { goIndex(state.index - 1); });
  if (nextBtn) nextBtn.addEventListener('click', function () { goIndex(state.index + 1); });
  $$('.pager .dot').forEach(function (d, i) {
    d.addEventListener('click', function () { goIndex(i); });
  });

  document.addEventListener('keydown', function (e) {
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    if (e.target && /input|textarea|select/i.test(e.target.tagName)) return;
    if (e.target && e.target.closest && e.target.closest('[role="tablist"]')) return;
    var k = e.key;
    if (e.target && e.target.tagName === 'BUTTON' && (k === 'Enter' || k === ' ')) return;
    if (!hasViewer) return;
    if (k === 'ArrowRight') { goIndex(Math.min(state.index + 1, pages.length - 1)); e.preventDefault(); }
    else if (k === 'ArrowLeft') { goIndex(Math.max(state.index - 1, 0)); e.preventDefault(); }
    else if (k === 'f' || k === 'F') {
      goIndex(evenFace() ? Math.min(state.index + 1, pages.length - 1) : Math.max(state.index - 1, 0));
    }
    else if (k === 'm' || k === 'M') { setLoupe(!state.loupe); }
    else if (k === 'Enter' && e.target === stage) { openFull(); e.preventDefault(); }
  });

  /* ---------------- full-size dialog ---------------- */
  var lb = $('#lb'), lbImg = $('#lbImg'), lbTitle = $('#lbTitle'), lbDl = $('#lbDl'), lbSize = $('#lbSize');
  function openFull() {
    var p = pages[state.index];
    if (!lb || !p) return;
    if (lbImg) {
      lbImg.src = p.full || p.src;
      lbImg.alt = p.alt || '';
      lbImg.classList.add('scan', 'no-invert');
    }
    if (lbTitle) lbTitle.textContent = p.label || 'Full size';
    if (lbDl) { lbDl.href = p.src; lbDl.removeAttribute('download'); }
    if (lb.classList) lb.classList.remove('actual');
    if (lbSize) lbSize.textContent = 'Actual size';
    if (typeof lb.showModal === 'function') lb.showModal();
    else lb.setAttribute('open', '');
  }
  function closeFull() {
    if (!lb) return;
    if (typeof lb.close === 'function') lb.close();
    else lb.removeAttribute('open');
  }
  if (fullBtn) fullBtn.addEventListener('click', openFull);
  if ($('#lbClose')) $('#lbClose').addEventListener('click', closeFull);
  if (lb) lb.addEventListener('click', function (e) { if (e.target === lb) closeFull(); });
  if (lbSize) {
    function toggleActual() {
      var a = lb.classList.toggle('actual');
      lbSize.textContent = a ? 'Fit to window' : 'Actual size';
    }
    lbSize.addEventListener('click', toggleActual);
    if (lbImg) lbImg.addEventListener('click', toggleActual);
  }

  /* ---------------- transcription tabs + spelling ---------------- */
  var tabF = $('#tab-front'), tabB = $('#tab-back');
  if (tabF) tabF.addEventListener('click', function () { goSideName('front'); });
  if (tabB) tabB.addEventListener('click', function () { goSideName('back'); });
  [tabF, tabB].forEach(function (t) {
    if (!t) return;
    t.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
        var to = t === tabF ? 'back' : 'front';
        goSideName(to);
        (to === 'back' ? tabB : tabF).focus();
        e.preventDefault();
      }
    });
  });

  var tr = $('#transcript'), spDip = $('#spDip'), spMod = $('#spMod');
  function setSpelling(modeSp) {
    if (!tr) return;
    tr.setAttribute('data-spelling', modeSp);
    if (spDip) spDip.setAttribute('aria-pressed', String(modeSp === 'dip'));
    if (spMod) spMod.setAttribute('aria-pressed', String(modeSp === 'mod'));
    closeNote();
    say(modeSp === 'dip' ? 'Spelling as written.' : 'Modernized spelling.');
  }
  if (spDip) spDip.addEventListener('click', function () { setSpelling('dip'); });
  if (spMod) spMod.addEventListener('click', function () { setSpelling('mod'); });
  if (tr && !tr.getAttribute('data-spelling')) tr.setAttribute('data-spelling', 'dip');

  /* ---------------- margin notes (term pop-ups) ---------------- */
  var note = $('#margin-note'), noteTitle = note ? $('.nt', note) : null, noteBody = note ? $('.nb', note) : null;
  var activeBtn = null, pinned = false, hideTimer;

  function glossary(key) {
    if (!key) return null;
    var dict = window.DOC_TERMS || {};
    var t = dict[key];
    if (t) return { t: t.title || t.t || key, d: t.definition || t.d || '' };
    var dt = document.getElementById('g-' + key);
    if (!dt) return null;
    return { t: dt.textContent, d: dt.nextElementSibling ? dt.nextElementSibling.textContent : '' };
  }
  function showNote(btn, pin) {
    if (!note || !noteTitle || !noteBody) return;
    var g = glossary(btn.getAttribute('data-g'));
    if (!g) return;
    clearTimeout(hideTimer);
    activeBtn = btn; pinned = !!pin;
    noteTitle.textContent = g.t;
    noteBody.textContent = g.d;
    note.id = 'margin-note';
    note.classList.add('show');
    $$('button.mn[aria-expanded]').forEach(function (b) { b.removeAttribute('aria-expanded'); });
    btn.setAttribute('aria-expanded', 'true');
    btn.setAttribute('aria-describedby', 'margin-note');
    placeNote(btn);
  }
  function placeNote(btn) {
    if (!note || !tr) return;
    var host = tr.getBoundingClientRect(), b = btn.getBoundingClientRect();
    var w = Math.min(310, host.width - 8);
    note.style.width = w + 'px';
    var left = b.left - host.left - 16;
    left = Math.max(4, Math.min(left, host.width - w - 4));
    var top = b.bottom - host.top + 12;
    note.classList.remove('above');
    note.style.left = left + 'px';
    note.style.top = top + 'px';
    note.style.setProperty('--ax', Math.max(14, Math.min(b.left - host.left - left + b.width / 2 - 7, w - 30)) + 'px');
    var nr = note.getBoundingClientRect();
    if (nr.bottom > window.innerHeight - 4 && b.top - nr.height - 16 > 0) {
      note.classList.add('above');
      note.style.top = (b.top - host.top - nr.height - 12) + 'px';
    }
  }
  function closeNote() {
    clearTimeout(hideTimer);
    if (note) note.classList.remove('show');
    if (activeBtn) { activeBtn.removeAttribute('aria-expanded'); activeBtn.removeAttribute('aria-describedby'); }
    activeBtn = null; pinned = false;
  }

  document.addEventListener('click', function (e) {
    var btn = e.target.closest && e.target.closest('button.mn[data-g]');
    if (btn) {
      if (activeBtn === btn && pinned) closeNote(); else showNote(btn, true);
      return;
    }
    if (!e.target.closest || !e.target.closest('#margin-note')) closeNote();
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && activeBtn) { var b = activeBtn; closeNote(); b.focus(); }
  });
  $$('button.mn[data-g]').forEach(function (b) {
    b.addEventListener('mouseenter', function () { if (finePointer && !pinned) showNote(b, false); });
    b.addEventListener('mouseleave', function () { if (!pinned) hideTimer = setTimeout(closeNote, 250); });
    b.addEventListener('focus', function () { if (!pinned) showNote(b, false); });
  });
  if (note) {
    note.addEventListener('mouseenter', function () { clearTimeout(hideTimer); });
    note.addEventListener('mouseleave', function () { if (!pinned) hideTimer = setTimeout(closeNote, 250); });
  }

  /* uncertain-reading tooltips on touch: tap to toggle */
  $$('.u[tabindex]').forEach(function (u) {
    u.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); u.classList.toggle('open'); });
    u.addEventListener('blur', function () { u.classList.remove('open'); });
  });

  /* ---------------- linked names ---------------- */
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a[data-placeholder]');
    if (!a) return;
    e.preventDefault();
    toast((a.getAttribute('data-placeholder') || 'That page') + ' is not built yet.');
  });
  function highlight(key, on) {
    $$('.tx a[data-p="' + key + '"]').forEach(function (a) { a.classList.toggle('hl', on); });
  }
  $$('.people li[data-p]').forEach(function (li) {
    var k = li.getAttribute('data-p');
    li.addEventListener('mouseenter', function () { highlight(k, true); });
    li.addEventListener('mouseleave', function () { highlight(k, false); });
    li.addEventListener('focusin', function () { highlight(k, true); });
    li.addEventListener('focusout', function () { highlight(k, false); });
    $$('[data-goto]', li).forEach(function (b) {
      b.addEventListener('click', function () {
        var side = b.getAttribute('data-goto');
        goSideName(side);
        if (tr) tr.scrollIntoView({ behavior: prefersReduced() ? 'auto' : 'smooth', block: 'start' });
        setTimeout(function () {
          highlight(k, true); setTimeout(function () { highlight(k, false); }, 1800);
        }, 80);
      });
    });
  });

  /* ---------------- citation ---------------- */
  var months = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  var accessed = $('#accessed');
  if (accessed && /\[date\]/i.test(accessed.textContent)) {
    var now = new Date();
    accessed.textContent = now.getDate() + ' ' + months[now.getMonth()] + ' ' + now.getFullYear();
  }
  var copyCite = $('#copyCite');
  if (copyCite) copyCite.addEventListener('click', function () {
    var cite = $('#citeText');
    if (!cite) return;
    var text = cite.textContent.replace(/\s+/g, ' ').trim();
    var msg = $('#copyMsg');
    function ok() { if (msg) { msg.textContent = 'Copied.'; setTimeout(function () { msg.textContent = ''; }, 2500); } }
    function fallback() {
      var ta = document.createElement('textarea'); ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select();
      try { document.execCommand('copy'); ok(); } catch (err) { if (msg) msg.textContent = 'Select the text above to copy it.'; }
      document.body.removeChild(ta);
    }
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(text).then(ok, fallback); else fallback();
  });

  window.addEventListener('resize', function () { layout(); if (activeBtn) placeNote(activeBtn); });
  if (hasViewer) {
    assignFaces();
    hideInactive();
    if (imgF && imgF.complete) layout();
    else if (imgF) imgF.addEventListener('load', layout);
    window.addEventListener('load', layout);
  }
  window.__viewer = { state: state, goIndex: goIndex, goSideName: goSideName, setLoupe: setLoupe, showNote: showNote };
})();
