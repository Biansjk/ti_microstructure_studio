/* ==========================================================================
 * Ti-Microstructure Studio — micrograph canvas viewer
 * High-DPI layered canvas: original / overlay / labels / grains / confidence,
 * wheel zoom, drag pan, fit, 1:1, split compare, dynamic scale bar,
 * and manual label editing (brush strokes -> pure-phase PNG for /api/refine).
 * ========================================================================== */
(function () {
  'use strict';

  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.from((r || document).querySelectorAll(s)); };

  var PHASE_RGB = [[249, 115, 22], [59, 130, 246], [16, 185, 129]];
  var PHASE_CSS = ['rgb(249,115,22)', 'rgb(59,130,246)', 'rgb(16,185,129)'];
  var MODE_LABEL = { original: '原图', overlay: '分割叠加', labels: '纯相图', grains: '晶粒编号', confidence: '置信度' };
  var NICE_UM = [0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 25, 50, 100, 200, 500];
  var MIN_SCALE = 0.03;
  var MAX_SCALE = 32;

  var S = {
    els: {}, hooks: {},
    W: 0, H: 0, scaleUmPerPx: 0.05, fieldWidthUm: 100,
    images: {}, baseLabels: null, result: null,
    loaded: false, busy: false, seq: 0,
    mode: 'overlay', opacity: 1,
    split: false, splitFrac: 0.5, draggingSplit: false, splitDragId: null,
    editing: false, phase: 0, brush: 24,
    strokes: [], current: null,
    editCanvas: null, editCtx: null,
    view: { scale: 1, tx: 0, ty: 0 }, fitScale: 1, userZoomed: false,
    stageW: 0, stageH: 0, dpr: 1,
    pointer: { x: 0, y: 0, inside: false },
    pan: null, spaceDown: false,
    raf: 0, bgKey: '', bgGrad: null,
    resizeObs: null
  };

  function clamp(v, lo, hi) { return Math.min(hi, Math.max(lo, v)); }
  function withTs(url, ts) {
    if (!url) return '';
    return url + (url.indexOf('?') >= 0 ? '&' : '?') + '_t=' + ts;
  }
  function loadImage(url) {
    return new Promise(function (resolve, reject) {
      var img = new Image();
      img.decoding = 'async';
      img.onload = function () { resolve(img); };
      img.onerror = function () { reject(new Error('无法加载图层：' + url)); };
      img.src = url;
    });
  }

  function init(hooks) {
    S.hooks = hooks || {};
    var e = S.els;
    e.root = $('#viewer');
    e.stage = $('#viewerStage');
    e.canvas = $('#viewerCanvas');
    e.layerModes = $('#layerModes');
    e.opacityRange = $('#opacityRange');
    e.opacityVal = $('#opacityVal');
    e.btnZoomOut = $('#btnZoomOut');
    e.btnZoomIn = $('#btnZoomIn');
    e.zoomReadout = $('#zoomReadout');
    e.btnFit = $('#btnFit');
    e.btnActual = $('#btnActual');
    e.btnSplit = $('#btnSplit');
    e.loading = $('#viewerLoading');
    e.loadingText = $('#viewerLoadingText');
    e.error = $('#viewerError');
    e.errorText = $('#viewerErrorText');
    e.btnRetry = $('#btnViewerRetry');
    e.empty = $('#viewerEmpty');
    e.emptyTitle = $('#viewerEmptyTitle');
    e.emptySub = $('#viewerEmptySub');
    e.badge = $('#viewerBadge');
    e.splitDivider = $('#splitDivider');
    e.splitRightTag = $('#splitRightTag');
    e.scalebar = $('#viewerScalebar');
    e.scaleLine = $('#scaleLine');
    e.scaleLabel = $('#scaleLabel');
    e.hint = $('#viewerHint');
    e.editBadge = $('#editBadge');
    e.brushBar = $('#brushBar');
    e.brushSize = $('#brushSize');
    e.brushSizeVal = $('#brushSizeVal');
    e.btnUndo = $('#btnUndoStroke');
    e.btnClear = $('#btnClearStrokes');
    e.btnApply = $('#btnApplyRefine');
    e.btnCancel = $('#btnCancelRefine');

    bind();
    if (window.ResizeObserver) {
      S.resizeObs = new ResizeObserver(function () { onResize(); });
      S.resizeObs.observe(e.stage);
    }
    window.addEventListener('resize', onResize);
    syncCanvasSize();
    updateBrushUI();
    updateModeUI();
    updateZoomUI();
    updateButtons();
    return api;
  }

  function bind() {
    var e = S.els;

    e.layerModes.addEventListener('click', function (ev) {
      var btn = ev.target.closest('button[data-mode]');
      if (!btn) return;
      var mode = btn.getAttribute('data-mode');
      if (S.editing && mode !== 'labels') exitEdit();
      setMode(mode);
    });

    e.opacityRange.addEventListener('input', function () {
      setOpacity(Number(e.opacityRange.value) / 100);
    });

    e.btnZoomOut.addEventListener('click', function () { zoomBy(1 / 1.25); });
    e.btnZoomIn.addEventListener('click', function () { zoomBy(1.25); });
    e.zoomReadout.addEventListener('click', function () { if (S.loaded) fitView(); });
    e.btnFit.addEventListener('click', function () { fitView(); });
    e.btnActual.addEventListener('click', function () { actualSize(); });
    e.btnSplit.addEventListener('click', function () { setSplit(!S.split); });

    e.btnRetry.addEventListener('click', function () {
      if (S.hooks.onRetry) S.hooks.onRetry();
    });

    e.brushSize.addEventListener('input', function () {
      S.brush = Number(e.brushSize.value) || 24;
      updateBrushUI();
      if (S.editing) render();
    });

    $$('.phase-btn', e.brushBar).forEach(function (btn) {
      btn.addEventListener('click', function () {
        S.phase = Number(btn.getAttribute('data-phase')) || 0;
        $$('.phase-btn', e.brushBar).forEach(function (b) { b.classList.toggle('active', b === btn); });
      });
    });

    e.btnUndo.addEventListener('click', undo);
    e.btnClear.addEventListener('click', clearStrokes);
    e.btnApply.addEventListener('click', function () {
      if (S.hooks.onApply && !S.busy) S.hooks.onApply();
    });
    e.btnCancel.addEventListener('click', exitEdit);

    e.canvas.addEventListener('pointerdown', onPointerDown);
    e.canvas.addEventListener('pointermove', onPointerMove);
    e.canvas.addEventListener('pointerup', onPointerUp);
    e.canvas.addEventListener('pointercancel', onPointerUp);
    e.canvas.addEventListener('pointerleave', function () {
      S.pointer.inside = false;
      if (S.editing) render();
    });
    e.canvas.addEventListener('dblclick', function (ev) {
      if (S.editing) return;
      ev.preventDefault();
      fitView();
    });
    e.canvas.addEventListener('contextmenu', function (ev) { ev.preventDefault(); });
    e.stage.addEventListener('wheel', onWheel, { passive: false });

    e.splitDivider.addEventListener('pointerdown', onSplitDown);
    e.splitDivider.addEventListener('pointermove', onSplitMove);
    e.splitDivider.addEventListener('pointerup', onSplitUp);
    e.splitDivider.addEventListener('pointercancel', onSplitUp);

    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('keyup', onKeyUp);
  }

  /* ------------------------------------------------------------ UI sync */
  function isTypingTarget(t) {
    if (!t || !t.tagName) return false;
    var tag = t.tagName.toLowerCase();
    return tag === 'input' || tag === 'textarea' || tag === 'select' || t.isContentEditable;
  }
  function modalOpen() { return !!document.querySelector('.modal-layer:not(.hidden)'); }

  function updateModeUI() {
    $$('button[data-mode]', S.els.layerModes).forEach(function (b) {
      b.classList.toggle('active', b.getAttribute('data-mode') === S.mode);
    });
    updateSplitUI();
  }
  function updateSplitUI() {
    var e = S.els;
    if (!e.btnSplit) return;
    e.btnSplit.classList.toggle('active', S.split);
    e.btnSplit.setAttribute('aria-pressed', S.split ? 'true' : 'false');
    e.splitDivider.classList.toggle('hidden', !S.split || !S.loaded);
    if (e.splitRightTag) {
      e.splitRightTag.textContent = S.mode === 'original' ? (S.images.overlay ? '分割叠加' : '当前图层') : (MODE_LABEL[S.mode] || '当前图层');
    }
  }
  function updateOpacityUI() {
    var e = S.els;
    var pct = Math.round(S.opacity * 100);
    if (e.opacityRange) e.opacityRange.value = String(pct);
    if (e.opacityVal) e.opacityVal.textContent = pct + '%';
  }
  function updateBrushUI() {
    var e = S.els;
    if (e.brushSize) e.brushSize.value = String(S.brush);
    if (e.brushSizeVal) {
      var um = S.brush * (S.scaleUmPerPx || 0.05);
      e.brushSizeVal.textContent = S.brush + ' px · ' + um.toFixed(2) + ' µm';
    }
  }
  function updateZoomUI() {
    var e = S.els;
    var on = S.loaded;
    if (e.zoomReadout) e.zoomReadout.textContent = on ? Math.round(S.view.scale * 100) + '%' : '—';
    [e.btnZoomIn, e.btnZoomOut, e.btnFit, e.btnActual, e.btnSplit].forEach(function (b) {
      if (b) b.disabled = !on;
    });
    if (e.layerModes) {
      $$('button[data-mode]', e.layerModes).forEach(function (b) {
        var m = b.getAttribute('data-mode');
        b.disabled = !on || (m === 'labels' && !S.images.labels);
      });
    }
    if (e.opacityRange) e.opacityRange.disabled = !on;
  }
  function updateButtons() {
    var e = S.els;
    if (!e.btnUndo) return;
    var has = S.strokes.length > 0;
    var ed = S.editing && S.loaded;
    e.btnUndo.disabled = !ed || !has || S.busy;
    e.btnClear.disabled = !ed || !has || S.busy;
    e.btnApply.disabled = !ed || !has || S.busy;
    e.btnCancel.disabled = S.busy;
    $$('.phase-btn', e.brushBar).forEach(function (b) { b.disabled = S.busy; });
    if (e.brushSize) e.brushSize.disabled = S.busy;
  }

  /* ------------------------------------------------------------ public state transitions */
  function showLoading(text) {
    var e = S.els;
    if (e.loadingText) e.loadingText.textContent = text || '正在加载…';
    e.loading.classList.remove('hidden');
    e.error.classList.add('hidden');
    e.empty.classList.add('hidden');
    e.stage.classList.remove('is-empty');
  }
  function hideLoading() { S.els.loading.classList.add('hidden'); }

  function beginLoading(text) {
    S.seq++;
    S.loaded = false;
    S.busy = false;
    S.result = null;
    S.images = {};
    S.baseLabels = null;
    S.strokes = [];
    S.current = null;
    S.pan = null;
    S.editing = false;
    S.split = false;
    S.userZoomed = false;
    var e = S.els;
    e.stage.classList.remove('editing', 'panning', 'space-pan');
    e.stage.classList.remove('is-empty');
    e.brushBar.classList.add('hidden');
    e.editBadge.classList.add('hidden');
    e.error.classList.add('hidden');
    e.empty.classList.add('hidden');
    e.splitDivider.classList.add('hidden');
    e.btnSplit.classList.remove('active');
    e.badge.classList.add('hidden');
    e.scalebar.classList.add('hidden');
    e.hint.classList.add('hidden');
    if (S.hooks.onEditingChange) S.hooks.onEditingChange(false);
    if (S.hooks.onDirtyChange) S.hooks.onDirtyChange(false);
    showLoading(text || '正在分析…');
    updateModeUI();
    updateZoomUI();
    updateButtons();
    scheduleRender();
  }

  function showError(msg) {
    var e = S.els;
    S.seq++;
    S.loaded = false;
    S.editing = false;
    S.split = false;
    S.current = null;
    S.pan = null;
    e.loading.classList.add('hidden');
    e.empty.classList.add('hidden');
    e.error.classList.remove('hidden');
    e.errorText.textContent = msg || '无法加载分析产物，请重试。';
    e.brushBar.classList.add('hidden');
    e.editBadge.classList.add('hidden');
    e.splitDivider.classList.add('hidden');
    e.btnSplit.classList.remove('active');
    e.badge.classList.add('hidden');
    e.scalebar.classList.add('hidden');
    e.hint.classList.add('hidden');
    e.stage.classList.remove('editing', 'panning', 'space-pan');
    if (S.hooks.onEditingChange) S.hooks.onEditingChange(false);
    if (S.hooks.onDirtyChange) S.hooks.onDirtyChange(false);
    updateZoomUI();
    updateButtons();
    scheduleRender();
  }

  function showEmpty(title, sub) {
    var e = S.els;
    S.seq++;
    S.loaded = false;
    S.editing = false;
    S.split = false;
    S.current = null;
    S.pan = null;
    S.result = null;
    S.images = {};
    S.baseLabels = null;
    e.loading.classList.add('hidden');
    e.error.classList.add('hidden');
    e.empty.classList.remove('hidden');
    e.emptyTitle.textContent = title || '尚未选择样本';
    e.emptySub.textContent = sub || '从左侧样本列表选择一个样本开始分析';
    e.badge.classList.add('hidden');
    e.scalebar.classList.add('hidden');
    e.hint.classList.add('hidden');
    e.brushBar.classList.add('hidden');
    e.editBadge.classList.add('hidden');
    e.splitDivider.classList.add('hidden');
    e.btnSplit.classList.remove('active');
    e.stage.classList.remove('editing', 'panning', 'space-pan');
    e.stage.classList.add('is-empty');
    if (S.hooks.onEditingChange) S.hooks.onEditingChange(false);
    if (S.hooks.onDirtyChange) S.hooks.onDirtyChange(false);
    updateModeUI();
    updateZoomUI();
    updateButtons();
    scheduleRender();
  }

  function setBusy(on) {
    S.busy = !!on;
    updateButtons();
  }

  function setResult(res) {
    var seq = ++S.seq;
    S.result = res;
    S.busy = false;
    S.editing = false;
    S.split = false;
    S.strokes = [];
    S.current = null;
    S.pan = null;
    S.userZoomed = false;
    S.spaceDown = false;
    var a = (res && res.analysis) || {};
    S.W = Number(a.width) || Number(res && res.sample && res.sample.width) || 0;
    S.H = Number(a.height) || Number(res && res.sample && res.sample.height) || 0;
    S.scaleUmPerPx = Number(a.scale_um_per_px) || Number(res && res.sample && res.sample.scale_um_per_px) || 0.05;
    S.fieldWidthUm = Number(a.field_width_um) || S.W * S.scaleUmPerPx;
    var e = S.els;
    e.stage.classList.remove('editing', 'panning', 'space-pan', 'is-empty');
    e.brushBar.classList.add('hidden');
    e.editBadge.classList.add('hidden');
    e.error.classList.add('hidden');
    e.empty.classList.add('hidden');
    e.splitDivider.classList.add('hidden');
    e.btnSplit.classList.remove('active');
    e.hint.classList.remove('hidden');
    if (S.hooks.onEditingChange) S.hooks.onEditingChange(false);
    if (S.hooks.onDirtyChange) S.hooks.onDirtyChange(false);
    showLoading('正在加载图像图层…');
    updateButtons();

    var art = (res && res.artifacts) || {};
    var ts = Date.now();
    var keys = ['original', 'overlay', 'labels', 'grains', 'confidence'];
    var jobs = [];
    keys.forEach(function (k) {
      if (art[k]) jobs.push(loadImage(withTs(art[k], ts)).then(function (img) { return [k, img]; }));
    });
    if (!jobs.length) {
      if (seq === S.seq) showError('分析结果缺少图像产物（artifacts）。');
      return Promise.resolve(false);
    }
    return Promise.all(jobs).then(function (list) {
      if (seq !== S.seq) return false;
      var map = {};
      list.forEach(function (p) { map[p[0]] = p[1]; });
      S.images = map;
      S.baseLabels = map.labels || null;
      S.loaded = true;
      makeEditCanvas();
      syncCanvasSize(true);
      fitView(false);
      hideLoading();
      e.badge.classList.remove('hidden');
      e.scalebar.classList.remove('hidden');
      if (!MODE_LABEL[S.mode]) S.mode = 'overlay';
      if (S.mode === 'labels' && !map.labels) S.mode = 'overlay';
      updateModeUI();
      updateOpacityUI();
      updateBrushUI();
      updateZoomUI();
      updateButtons();
      render();
      return true;
    }).catch(function (err) {
      if (seq !== S.seq) return false;
      showError((err && err.message) || '图像产物加载失败');
      return false;
    });
  }

  /* ------------------------------------------------------------ editing */
  function enterEdit() {
    if (!S.loaded || S.busy || S.editing || !S.baseLabels) return false;
    if (S.split) setSplit(false);
    S.editing = true;
    S.mode = 'labels';
    S.opacity = 1;
    S.pointer.inside = false;
    var e = S.els;
    updateModeUI();
    updateOpacityUI();
    e.stage.classList.add('editing');
    e.editBadge.classList.remove('hidden');
    e.brushBar.classList.remove('hidden');
    if (S.hooks.onEditingChange) S.hooks.onEditingChange(true);
    updateButtons();
    render();
    return true;
  }

  function exitEdit() {
    if (!S.editing) return;
    S.editing = false;
    S.current = null;
    S.spaceDown = false;
    var e = S.els;
    e.stage.classList.remove('editing', 'space-pan');
    e.editBadge.classList.add('hidden');
    e.brushBar.classList.add('hidden');
    if (S.hooks.onEditingChange) S.hooks.onEditingChange(false);
    updateButtons();
    render();
  }

  function hasStrokes() { return S.strokes.length > 0; }
  function isEditing() { return S.editing; }

  function makeEditCanvas() {
    if (!S.editCanvas) {
      S.editCanvas = document.createElement('canvas');
      S.editCtx = S.editCanvas.getContext('2d', { willReadFrequently: true });
    }
    S.editCanvas.width = Math.max(1, S.W);
    S.editCanvas.height = Math.max(1, S.H);
    rebuildEdit();
  }

  function rebuildEdit() {
    if (!S.editCtx || !S.W || !S.H) return;
    var ctx = S.editCtx;
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.globalCompositeOperation = 'source-over';
    ctx.globalAlpha = 1;
    ctx.clearRect(0, 0, S.W, S.H);
    if (S.baseLabels) {
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(S.baseLabels, 0, 0, S.W, S.H);
    }
    ctx.restore();
    for (var i = 0; i < S.strokes.length; i++) drawStroke(S.strokes[i]);
  }

  function drawStroke(st) {
    if (!st || !st.points || !st.points.length || !S.editCtx) return;
    var ctx = S.editCtx;
    ctx.save();
    ctx.globalCompositeOperation = 'source-over';
    ctx.globalAlpha = 1;
    ctx.fillStyle = PHASE_CSS[st.phase] || PHASE_CSS[0];
    ctx.strokeStyle = PHASE_CSS[st.phase] || PHASE_CSS[0];
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.lineWidth = st.size;
    if (st.points.length === 1) {
      ctx.beginPath();
      ctx.arc(st.points[0].x, st.points[0].y, Math.max(0.6, st.size / 2), 0, Math.PI * 2);
      ctx.fill();
    } else {
      ctx.beginPath();
      ctx.moveTo(st.points[0].x, st.points[0].y);
      for (var i = 1; i < st.points.length; i++) ctx.lineTo(st.points[i].x, st.points[i].y);
      ctx.stroke();
    }
    ctx.restore();
  }

  function drawDot(st, pt) {
    if (!S.editCtx) return;
    var ctx = S.editCtx;
    ctx.save();
    ctx.fillStyle = PHASE_CSS[st.phase] || PHASE_CSS[0];
    ctx.beginPath();
    ctx.arc(pt.x, pt.y, Math.max(0.6, st.size / 2), 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  function drawSegment(st, a, b) {
    if (!S.editCtx) return;
    var ctx = S.editCtx;
    ctx.save();
    ctx.strokeStyle = PHASE_CSS[st.phase] || PHASE_CSS[0];
    ctx.lineWidth = st.size;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.beginPath();
    ctx.moveTo(a.x, a.y);
    ctx.lineTo(b.x, b.y);
    ctx.stroke();
    ctx.restore();
  }

  function notifyDirty() {
    if (S.hooks.onDirtyChange) S.hooks.onDirtyChange(S.strokes.length > 0);
    updateButtons();
  }

  function undo() {
    if (!S.editing || !S.strokes.length || S.busy) return;
    S.strokes.pop();
    rebuildEdit();
    notifyDirty();
    render();
  }

  function clearStrokes() {
    if (!S.editing || !S.strokes.length || S.busy) return;
    S.strokes = [];
    S.current = null;
    rebuildEdit();
    notifyDirty();
    render();
  }

  function getLabelsDataURL() {
    if (!S.editCanvas) return null;
    if (!S.strokes.length) rebuildEdit();
    return S.editCanvas.toDataURL('image/png');
  }

  /* ------------------------------------------------------------ view */
  function toImage(sx, sy) {
    return { x: (sx - S.view.tx) / S.view.scale, y: (sy - S.view.ty) / S.view.scale };
  }

  function fitView(updateUser) {
    if (S.stageW <= 0 || S.stageH <= 0) syncCanvasSize();
    if (!S.W || !S.H || S.stageW <= 0) return;
    var pad = 14;
    var s = Math.min((S.stageW - pad * 2) / S.W, (S.stageH - pad * 2) / S.H);
    s = Math.max(MIN_SCALE, Math.min(MAX_SCALE, s));
    S.fitScale = s;
    S.view.scale = s;
    S.view.tx = (S.stageW - S.W * s) / 2;
    S.view.ty = (S.stageH - S.H * s) / 2;
    if (updateUser !== false) S.userZoomed = false;
    updateZoomUI();
    render();
  }

  function actualSize() {
    if (!S.loaded) return;
    S.view.scale = 1;
    S.view.tx = (S.stageW - S.W) / 2;
    S.view.ty = (S.stageH - S.H) / 2;
    S.userZoomed = true;
    updateZoomUI();
    render();
  }

  function zoomAt(cx, cy, factor) {
    if (!S.loaded) return;
    var old = S.view.scale;
    var lo = Math.max(MIN_SCALE, S.fitScale * 0.35);
    var ns = clamp(old * factor, lo, MAX_SCALE);
    if (Math.abs(ns - old) < 1e-6) return;
    var k = ns / old;
    S.view.tx = cx - (cx - S.view.tx) * k;
    S.view.ty = cy - (cy - S.view.ty) * k;
    S.view.scale = ns;
    S.userZoomed = true;
    updateZoomUI();
    render();
  }

  function zoomBy(factor) {
    if (!S.loaded) return;
    zoomAt(S.stageW / 2, S.stageH / 2, factor);
  }

  function setMode(mode) {
    if (!MODE_LABEL[mode]) return;
    if (!S.loaded) { S.mode = mode; updateModeUI(); return; }
    if (mode === 'labels' && !S.images.labels) return;
    S.mode = mode;
    if (S.editing && mode !== 'labels') exitEdit();
    if (S.editing) S.opacity = 1;
    updateModeUI();
    updateOpacityUI();
    render();
  }

  function setOpacity(v) {
    S.opacity = clamp(Number(v) || 0, 0, 1);
    updateOpacityUI();
    render();
  }

  function setSplit(on) {
    if (!S.loaded) return;
    if (on && S.editing) exitEdit();
    S.split = !!on;
    if (S.split && S.opacity < 0.99) {
      /* keep user opacity; overlay at full opacity is the useful default for comparison */
    }
    updateSplitUI();
    if (S.split) positionDivider();
    render();
  }

  function positionDivider() {
    var e = S.els;
    if (!e.splitDivider) return;
    e.splitDivider.style.left = (S.splitFrac * 100).toFixed(2) + '%';
  }

  /* ------------------------------------------------------------ canvas */
  function syncCanvasSize(force) {
    var e = S.els;
    if (!e.stage || !e.canvas) return false;
    var sw = e.stage.clientWidth;
    var sh = e.stage.clientHeight;
    if (!sw || !sh) return false;
    var dpr = Math.min(3, window.devicePixelRatio || 1);
    var oldW = S.stageW, oldH = S.stageH;
    S.stageW = sw;
    S.stageH = sh;
    S.dpr = dpr;
    var cw = Math.round(sw * dpr), ch = Math.round(sh * dpr);
    if (e.canvas.width !== cw || e.canvas.height !== ch) {
      e.canvas.width = cw;
      e.canvas.height = ch;
    }
    e.canvas.style.width = sw + 'px';
    e.canvas.style.height = sh + 'px';
    if (S.loaded) {
      if (!S.userZoomed) {
        fitView(false);
      } else if (oldW && oldH && (oldW !== sw || oldH !== sh)) {
        S.view.tx += (sw - oldW) / 2;
        S.view.ty += (sh - oldH) / 2;
      }
    }
    return true;
  }

  function onResize() {
    var before = S.stageW + 'x' + S.stageH;
    var ok = syncCanvasSize();
    if (!ok) return;
    if (S.loaded && !S.userZoomed) fitView(false);
    positionDivider();
    render();
  }

  /* ------------------------------------------------------------ render */
  function scheduleRender() {
    if (S.raf) return;
    S.raf = requestAnimationFrame(function () { S.raf = 0; draw(); });
  }
  function render() { scheduleRender(); }

  function activeLayer() {
    if (S.mode === 'original') return null;
    if (S.mode === 'labels') return S.editCanvas || S.images.labels || null;
    return S.images[S.mode] || null;
  }
  function rightSplitLayer() {
    if (S.mode === 'original') return S.images.overlay || null;
    if (S.mode === 'labels') return S.editCanvas || S.images.labels || null;
    return S.images[S.mode] || null;
  }

  function draw() {
    var e = S.els;
    if (!e.canvas) return;
    var canvas = e.canvas;
    var ctx = canvas.getContext('2d');
    var sw = S.stageW, sh = S.stageH, dpr = S.dpr || 1;
    if (!sw || !sh) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, sw, sh);
    // background
    var key = sw + 'x' + sh;
    if (S.bgKey !== key || !S.bgGrad) {
      S.bgKey = key;
      var g = ctx.createRadialGradient(sw * 0.5, sh * 0.42, 40, sw * 0.5, sh * 0.5, Math.max(sw, sh) * 0.78);
      g.addColorStop(0, '#17243d');
      g.addColorStop(0.55, '#0e1729');
      g.addColorStop(1, '#0a101c');
      S.bgGrad = g;
    }
    ctx.fillStyle = S.bgGrad;
    ctx.fillRect(0, 0, sw, sh);

    if (!S.loaded || !S.W || !S.H) return;

    var v = S.view;
    var iw = S.W * v.scale, ih = S.H * v.scale;
    var tx = v.tx, ty = v.ty;
    var base = S.images.original || null;
    var layer = activeLayer();

    function drawLayer(img, alpha, nearest) {
      if (!img) return;
      ctx.save();
      ctx.globalAlpha = alpha == null ? 1 : alpha;
      ctx.imageSmoothingEnabled = !nearest;
      if (!nearest) ctx.imageSmoothingQuality = 'high';
      ctx.drawImage(img, tx, ty, iw, ih);
      ctx.restore();
    }

    var nearestLabels = S.mode === 'labels' && v.scale >= 1.15;
    if (S.split) {
      var divX = Math.round(sw * S.splitFrac);
      ctx.save();
      ctx.beginPath();
      ctx.rect(0, 0, divX, sh);
      ctx.clip();
      drawLayer(base, 1, false);
      ctx.restore();
      ctx.save();
      ctx.beginPath();
      ctx.rect(divX, 0, sw - divX, sh);
      ctx.clip();
      drawLayer(base, 1, false);
      var rl = rightSplitLayer();
      if (rl) drawLayer(rl, S.opacity, nearestLabels);
      ctx.restore();
    } else {
      drawLayer(base, 1, false);
      if (layer) drawLayer(layer, S.opacity, nearestLabels);
    }

    // brush cursor
    if (S.editing && S.pointer.inside && !S.pan) {
      var r = Math.max(2.5, (S.brush * v.scale) / 2);
      var px = S.pointer.x, py = S.pointer.y;
      ctx.save();
      ctx.beginPath();
      ctx.arc(px, py, r, 0, Math.PI * 2);
      ctx.lineWidth = 3;
      ctx.strokeStyle = 'rgba(0,0,0,0.62)';
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(px, py, r, 0, Math.PI * 2);
      ctx.lineWidth = 1.4;
      ctx.strokeStyle = 'rgba(255,255,255,0.95)';
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(px, py, 1.6, 0, Math.PI * 2);
      ctx.fillStyle = 'rgba(255,255,255,0.95)';
      ctx.fill();
      ctx.restore();
    }

    // scale bar + zoom readout
    updateScalebar();
    if (e.zoomReadout) e.zoomReadout.textContent = Math.round(v.scale * 100) + '%';
  }

  function updateScalebar() {
    var e = S.els;
    if (!S.loaded || !e.scalebar) return;
    var umPerScreenPx = S.scaleUmPerPx / S.view.scale;
    if (!isFinite(umPerScreenPx) || umPerScreenPx <= 0) return;
    var targetScreen = clamp(S.stageW * 0.15, 64, 128);
    var targetUm = targetScreen * umPerScreenPx;
    var nice = NICE_UM[0];
    for (var i = 0; i < NICE_UM.length; i++) {
      if (NICE_UM[i] <= targetUm) nice = NICE_UM[i];
    }
    var barPx = nice / umPerScreenPx;
    if (barPx > 170) barPx = 170;
    if (e.scaleLine) e.scaleLine.style.width = barPx.toFixed(1) + 'px';
    if (e.scaleLabel) {
      var txt = nice >= 1 ? String(nice) : String(nice);
      e.scaleLabel.textContent = txt + ' µm';
    }
  }

  /* ------------------------------------------------------------ pointer */
  function stagePoint(ev) {
    var r = S.els.stage.getBoundingClientRect();
    return { x: ev.clientX - r.left, y: ev.clientY - r.top, w: r.width, h: r.height };
  }

  function onPointerDown(ev) {
    if (!S.loaded || S.busy) return;
    var p = stagePoint(ev);
    S.pointer.x = p.x;
    S.pointer.y = p.y;
    S.pointer.inside = true;
    var wantPan = ev.button === 1 || ev.button === 2 || (ev.button === 0 && (!S.editing || S.spaceDown));
    if (wantPan) {
      ev.preventDefault();
      S.pan = { id: ev.pointerId, sx: ev.clientX, sy: ev.clientY, tx: S.view.tx, ty: S.view.ty };
      S.els.stage.classList.add('panning');
      try { S.els.canvas.setPointerCapture(ev.pointerId); } catch (err) { /* noop */ }
      return;
    }
    if (ev.button === 0 && S.editing && !S.spaceDown) {
      ev.preventDefault();
      var ip = toImage(p.x, p.y);
      if (ip.x < 0 || ip.y < 0 || ip.x > S.W || ip.y > S.H) return;
      var pt = { x: clamp(ip.x, 0, S.W - 1), y: clamp(ip.y, 0, S.H - 1) };
      var st = { phase: S.phase, size: S.brush, points: [pt] };
      S.strokes.push(st);
      S.current = st;
      drawDot(st, pt);
      notifyDirty();
      try { S.els.canvas.setPointerCapture(ev.pointerId); } catch (err) { /* noop */ }
      render();
    }
  }

  function onPointerMove(ev) {
    if (!S.loaded) return;
    var p = stagePoint(ev);
    S.pointer.x = p.x;
    S.pointer.y = p.y;
    S.pointer.inside = p.x >= 0 && p.y >= 0 && p.x <= p.w && p.y <= p.h;
    if (S.pan) {
      S.view.tx = S.pan.tx + (ev.clientX - S.pan.sx);
      S.view.ty = S.pan.ty + (ev.clientY - S.pan.sy);
      S.userZoomed = true;
      render();
      return;
    }
    if (S.current) {
      var ip = toImage(p.x, p.y);
      var pt = { x: clamp(ip.x, 0, S.W - 1), y: clamp(ip.y, 0, S.H - 1) };
      var prev = S.current.points[S.current.points.length - 1];
      if (!prev || Math.hypot(pt.x - prev.x, pt.y - prev.y) >= 0.35) {
        S.current.points.push(pt);
        drawSegment(S.current, prev, pt);
        render();
      }
      return;
    }
    if (S.editing && S.pointer.inside) render();
  }

  function onPointerUp(ev) {
    if (S.pan && (ev.pointerId === S.pan.id || ev.type === 'pointercancel')) {
      S.pan = null;
      S.els.stage.classList.remove('panning');
      try { S.els.canvas.releasePointerCapture(ev.pointerId); } catch (err) { /* noop */ }
      render();
    }
    if (S.current) {
      S.current = null;
      try { S.els.canvas.releasePointerCapture(ev.pointerId); } catch (err) { /* noop */ }
      updateButtons();
      render();
    }
  }

  function onWheel(ev) {
    if (!S.loaded) return;
    ev.preventDefault();
    var p = stagePoint(ev);
    var delta = ev.deltaY;
    if (ev.deltaMode === 1) delta *= 18;
    var factor = Math.exp(-delta * 0.0014);
    factor = clamp(factor, 0.55, 1.8);
    zoomAt(p.x, p.y, factor);
  }

  /* ------------------------------------------------------------ split drag */
  function onSplitDown(ev) {
    if (!S.split) return;
    ev.preventDefault();
    ev.stopPropagation();
    S.draggingSplit = true;
    S.splitDragId = ev.pointerId;
    try { S.els.splitDivider.setPointerCapture(ev.pointerId); } catch (err) { /* noop */ }
  }
  function onSplitMove(ev) {
    if (!S.draggingSplit) return;
    var r = S.els.stage.getBoundingClientRect();
    S.splitFrac = clamp((ev.clientX - r.left) / r.width, 0.06, 0.94);
    positionDivider();
    render();
  }
  function onSplitUp(ev) {
    if (!S.draggingSplit) return;
    S.draggingSplit = false;
    try { S.els.splitDivider.releasePointerCapture(ev.pointerId); } catch (err) { /* noop */ }
  }

  /* ------------------------------------------------------------ keyboard */
  function onKeyDown(ev) {
    if (isTypingTarget(ev.target) || modalOpen()) return;
    var k = ev.key;
    if (ev.code === 'Space') {
      var tgt = ev.target;
      if (tgt && tgt.closest && tgt.closest('button, a, input, select, textarea, [contenteditable]')) return;
      if (S.editing) {
        ev.preventDefault();
        S.spaceDown = true;
        S.els.stage.classList.add('space-pan');
        return;
      }
    }
    if ((ev.ctrlKey || ev.metaKey) && (k === 'z' || k === 'Z')) {
      if (S.editing) {
        ev.preventDefault();
        undo();
      }
      return;
    }
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (k === 'Escape') {
      if (S.editing) { ev.preventDefault(); exitEdit(); }
      return;
    }
    if (!S.loaded) return;
    if (k === '+' || k === '=') { ev.preventDefault(); zoomBy(1.25); }
    else if (k === '-' || k === '_') { ev.preventDefault(); zoomBy(1 / 1.25); }
    else if (k === '0') { ev.preventDefault(); fitView(); }
    else if (k === '1') { ev.preventDefault(); actualSize(); }
  }
  function onKeyUp(ev) {
    if (ev.code === 'Space') {
      S.spaceDown = false;
      if (S.els.stage) S.els.stage.classList.remove('space-pan');
    }
  }
  function onVisible() {
    syncCanvasSize();
    if (S.loaded && !S.userZoomed) fitView(false);
    positionDivider();
    render();
  }

  var api = {
    init: init,
    setResult: setResult,
    beginLoading: beginLoading,
    showLoading: showLoading,
    hideLoading: hideLoading,
    showError: showError,
    showEmpty: showEmpty,
    setBusy: setBusy,
    enterEdit: enterEdit,
    exitEdit: exitEdit,
    isEditing: isEditing,
    hasStrokes: hasStrokes,
    undo: undo,
    clearStrokes: clearStrokes,
    getLabelsDataURL: getLabelsDataURL,
    setMode: setMode,
    fitView: fitView,
    onVisible: onVisible,
    getState: function () {
      return { loaded: S.loaded, editing: S.editing, dirty: S.strokes.length > 0, mode: S.mode, split: S.split, W: S.W, H: S.H };
    }
  };

  window.TMSViewer = api;
})();
