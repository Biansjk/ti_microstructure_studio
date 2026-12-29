/* ==========================================================================
 * Ti-Microstructure Studio — application controller
 * ========================================================================== */
(function () {
  'use strict';

  /* ------------------------------------------------------------ shorthand & constants */
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.from((r || document).querySelectorAll(s)); };
  var CH = window.TMSCharts;

  var PHASE = { eq: '#f97316', sec: '#3b82f6', beta: '#10b981' };
  var TISSUE_FALLBACK = {
    equiaxed_lamellar: { value: 'equiaxed_lamellar', label: '等轴+片层', short: 'EL', secondary_label: '片层α', color: '#d97706' },
    equiaxed_basketweave: { value: 'equiaxed_basketweave', label: '等轴+网篮', short: 'EB', secondary_label: '网篮α', color: '#2563eb' }
  };
  var STAGE_FALLBACK = [
    { value: '初始态', key: 'T0', label: '初始态', color: '#64748b' },
    { value: '阶段一', key: 'T1', label: '阶段一', color: '#0ea5e9' },
    { value: '阶段二', key: 'T2', label: '阶段二', color: '#8b5cf6' }
  ];
  var CORE_METRICS = [
    { key: 'equiaxed_alpha_pct', label: '等轴α含量', short: '等轴α含量', unit: '%', color: PHASE.eq, digits: 1 },
    { key: 'equiaxed_mean_ecd_um', label: '等轴α平均晶粒尺寸', short: '等轴α尺寸', unit: 'µm', color: PHASE.eq, digits: 1 },
    { key: 'secondary_alpha_pct', label: '片层/网篮α含量', short: '二次α含量', unit: '%', color: PHASE.sec, digits: 1 },
    { key: 'secondary_mean_width_um', label: '片层/网篮α平均宽度', short: '二次α宽度', unit: 'µm', color: PHASE.sec, digits: 2 },
    { key: 'beta_pct', label: 'β相含量', short: 'β相含量', unit: '%', color: PHASE.beta, digits: 1 }
  ];
  var CORE_MAP = {};
  CORE_METRICS.forEach(function (m) { CORE_MAP[m.key] = m; });
  var SHORT_LABELS = {
    equiaxed_alpha_pct: '等轴α含量', equiaxed_mean_ecd_um: '等轴α尺寸', secondary_alpha_pct: '二次α含量',
    secondary_mean_width_um: '二次α宽度', beta_pct: 'β相含量', alpha_total_pct: 'α总量'
  };
  var STATUS_TEXT = { ok: '通过', review: '建议复核', warn: '需复核' };
  var STATUS_SHORT = { ok: '通过', review: '复核', warn: '需复核' };
  var ENGINE_COLORS = { hybrid: '#2563eb', gmm: '#8b5cf6', otsu: '#94a3b8' };
  var SOURCE_LABEL = { builtin: '内置数据', uploads: '上传图像' };
  var FLOW_STEPS = [
    ['读图与预处理', '按样本裁切底部信息栏、缩放至分析分辨率（默认最长边 2400 px）、灰度化，p1–p99 百分位归一化以抑制阶段间亮度漂移。'],
    ['β 阈值分离', '两阶段 Otsu：先对 >70 灰度做二次 Otsu 求阈值，β = 归一化灰度高于阈值；β 灵敏度 ±1 ≈ 阈值 ∓18 灰度级；小碎屑清理与 3×3 开闭去噪。'],
    ['α 局部厚度', 'α = ~β；距离变换 → 局部厚度 = 2·dist·scale（µm）；作为后续等轴/二次α分离与晶粒分割的形态依据。'],
    ['等轴 / 二次α种子', '等轴种子：厚度 ≥ 2.4 µm 且面积 ≥ 20 µm²；二次α种子：厚度 < 0.9 µm、距等轴种子 > 1.8 µm、面积 ≥ 0.15 µm²（均为默认参数）。'],
    ['标记分水岭', '在 α 掩膜内以 −厚度 做标记分水岭：等轴盆地 → 等轴α，其余 → 片层/网篮α；避免晶界附近低厚度环带被误判为片层。'],
    ['等轴晶粒分割', '等轴掩膜距离变换 + h-maxima（默认 0.9 µm）+ 分水岭；碎片合并；统计面积、ECD、长短轴、长宽比、圆度（凸包 Crofton 周长）、实心度、边界接触与质心；默认剔除边界晶粒。'],
    ['二次α宽度量测', '二次α掩膜骨架化 → 剔除骨架分叉点后取 2×距离变换为局部宽度样本；统计均值、1% 缩尾均值、中位、P10–P90、IQR、CV、连通域数与骨架长度；直方图约 24 bins。'],
    ['QC 与交叉校验', '图像动态范围/饱和/SNR、晶粒数与边界比例、片层样本量；GMM K=3 与全局 Otsu 独立重算 → β Dice、总体一致率、Δpp → QC 评分与标志；人工修正后全图重算。']
  ];
  var PARAM_EFFECTS = [
    ['β 检出灵敏度 ↑', '阈值下调 → <b>β 含量↑</b>，等轴/二次α含量↓；±1 约对应 ∓18 归一化灰度级。'],
    ['等轴α最小厚度 ↑', '更多低厚度 α 归入片层/网篮α → <b>等轴晶粒数↓</b>、等轴α含量↓。'],
    ['最小晶粒面积 ↑', '小晶粒被合并/剔除 → <b>平均 ECD↑</b>、有效晶粒数↓。'],
    ['分析分辨率 ↑', '细节更完整、细片层保留更好；计算耗时与内存↑，过低分辨率会丢失细片层。'],
    ['弱厚度门限 ↑', '二次α种子减少，更多区域归入等轴α → <b>等轴α含量↑</b>。'],
    ['晶粒分割 h ↑', '分水岭更保守（相邻晶粒更易合并）→ <b>晶粒数↓</b>、平均尺寸↑。'],
    ['交叉校验 开启', '额外运行 GMM 与 Otsu 两次分析 → 耗时↑；用于一致性评估与 QC 标志。'],
    ['归一化 关闭', '保留原始亮度；阶段间亮度漂移会直接影响 β 阈值，仅建议用于成像条件严格一致的对照。']
  ];
  var LIMITATIONS = [
    '无人工像素级金标准：当前为“衬度 + 形态物理先验”的无监督/半监督引擎，验证依据为全量视觉复核、跨引擎一致性、参数敏感性与统计学合理性，而非逐像素真值比对。',
    '二维截面口径：等轴α尺寸为等效圆直径 ECD = 2√(A/π)，非截线法；二次α宽度为骨架处局部厚度；均未做 3D 体视学修正。',
    '边界效应：尺寸统计默认剔除接触视场边界的晶粒；边界晶粒仍计入相含量与晶粒总数。',
    '小样本：p 值、效应量与相关系数仅作探索性参考，不构成确证性统计推断。',
    '参数敏感：β 灵敏度、最小厚度/面积、分割 h 会系统性改变含量与尺寸；组间比较须固定同一套参数，并在导出文件的“参数”表与报告中注明。',
    '衬度依赖：等轴+网篮（EB）的网篮α与 β 衬度较弱，两阶段 Otsu 明显优于全局 Otsu；更换成像条件/探测器时应重新校准。',
    '建议使用独立标注核验分割结果。'
  ];

  /* ------------------------------------------------------------ state */
  var state = {
    config: null, health: null,
    booted: false, booting: false,
    source: 'uploads',
    datasets: { builtin: null, uploads: null },
    selection: { builtin: null, uploads: null },
    knownIds: { builtin: new Set(), uploads: new Set() },
    activeId: { builtin: null, uploads: null },
    results: {},
    params: {},
    paramsEpoch: 0,
    current: null,
    viewerApplied: null,
    analyzing: false,
    analyzeSeq: 0,
    lastError: null,
    view: 'single',
    stageFilter: null,
    tissueFilter: 'all',
    batch: { key: '', items: [], stats: null, errors: [], loading: false, error: null, epoch: -1 },
    batchSeq: 0,
    batchWarmed: false,
    batchTimer: null,
    paramTimer: null,
    grainSort: { key: 'id', dir: 'asc' },
    grainOnlyValid: false,
    corrMode: 'spearman',
    stageMetric: 'equiaxed_alpha_pct',
    compareData: [],
    sens: { key: '', rows: null, loading: false, error: null },
    exportSel: null,
    exportSource: '',
    exportResult: null,
    uploadFiles: [],
    uploadBusy: false,
    uploadScaleMode: 'field',
    uploadScale: { field: '100', px: '0.05' },
    uploadSeq: 0,
    modalStack: [],
    confirmResolve: null,
    globalBound: false,
    refining: false,
    bootTimer: null
  };

  /* ------------------------------------------------------------ tiny utils */
  function esc(v) {
    return String(v === null || v === undefined ? '' : v)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function isNum(v) { return v !== null && v !== undefined && v !== '' && isFinite(Number(v)); }
  function clamp(v, lo, hi) { return Math.min(hi, Math.max(lo, v)); }
  function fmtNum(v, d) { if (!isNum(v)) return '—'; return Number(v).toFixed(d == null ? 2 : d); }
  function fmtP(v) {
    if (!isNum(v)) return '—';
    var n = Number(v);
    if (n < 0.001) return '<0.001';
    if (n > 0.999) return '1.000';
    return n.toFixed(3);
  }
  function fmtSigned(v, d) {
    if (!isNum(v)) return '—';
    var n = Number(v);
    return (n > 0 ? '+' : '') + n.toFixed(d == null ? 2 : d);
  }
  function fmtSize(bytes) {
    if (!isNum(bytes)) return '—';
    var n = Number(bytes);
    if (n < 1024) return n + ' B';
    if (n < 1048576) return (n / 1024).toFixed(1) + ' KB';
    return (n / 1048576).toFixed(2) + ' MB';
  }
  function fmtElapsed(res) {
    var t = (res && res.timing) || {};
    if (t.cached) return '缓存命中' + (isNum(t.elapsed_s) ? '（' + fmtNum(t.elapsed_s, 2) + ' s）' : '');
    return isNum(t.elapsed_s) ? fmtNum(t.elapsed_s, 2) + ' s' : '—';
  }
  function avg(arr) { var a = arr.filter(isNum).map(Number); return a.length ? a.reduce(function (x, y) { return x + y; }, 0) / a.length : null; }
  function std(arr) {
    var a = arr.filter(isNum).map(Number);
    if (a.length < 2) return 0;
    var m = avg(a), s = 0;
    for (var i = 0; i < a.length; i++) s += (a[i] - m) * (a[i] - m);
    return Math.sqrt(s / (a.length - 1));
  }
  function cloneParams(p) {
    var out = {};
    Object.keys(p || {}).sort().forEach(function (k) { out[k] = p[k]; });
    return out;
  }
  function paramsKeyOf(p) { return JSON.stringify(cloneParams(p || {})); }
  function paramsKey() { return paramsKeyOf(state.params); }
  function resultKey(id) { return state.source + '|' + id; }
  function debounce(fn, ms) { var t = null; return function () { var args = arguments, self = this; clearTimeout(t); t = setTimeout(function () { fn.apply(self, args); }, ms); }; }

  /* ------------------------------------------------------------ API */
  async function api(path, opts) {
    opts = opts || {};
    var init = { method: opts.method || 'GET', headers: {} };
    if (opts.form) init.body = opts.form;
    else if (opts.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    var resp;
    try {
      resp = await fetch(path, init);
    } catch (err) {
      var e = new Error('无法连接分析服务，请确认后端已启动（默认 http://127.0.0.1:8770）');
      e.status = 0;
      throw e;
    }
    var ct = resp.headers.get('content-type') || '';
    var data = null;
    if (ct.indexOf('application/json') >= 0) {
      try { data = await resp.json(); } catch (e2) { data = null; }
    }
    if (!resp.ok) {
      var msg = '';
      if (data && data.detail !== undefined && data.detail !== null) {
        if (typeof data.detail === 'string') msg = data.detail;
        else if (Array.isArray(data.detail)) {
          msg = data.detail.map(function (d) {
            if (d && typeof d === 'object') {
              var loc = Array.isArray(d.loc) ? d.loc.slice(1).join('.') : '';
              return (loc ? loc + '：' : '') + (d.msg || '参数错误');
            }
            return String(d);
          }).join('；');
        } else msg = JSON.stringify(data.detail);
      }
      if (!msg && data && data.message) msg = data.message;
      if (!msg) msg = '请求失败（HTTP ' + resp.status + '）';
      var err2 = new Error(msg);
      err2.status = resp.status;
      err2.data = data;
      throw err2;
    }
    return data;
  }

  /* ------------------------------------------------------------ config helpers */
  function tissueList() {
    var list = (state.config && state.config.tissue_types) || [];
    return list.length ? list : [TISSUE_FALLBACK.equiaxed_lamellar, TISSUE_FALLBACK.equiaxed_basketweave];
  }
  function tissueMeta(type) {
    var list = tissueList();
    for (var i = 0; i < list.length; i++) if (list[i].value === type) return list[i];
    return TISSUE_FALLBACK[type] || TISSUE_FALLBACK.equiaxed_lamellar;
  }
  function tissueOrder() { return tissueList().map(function (t) { return t.value; }); }
  function tissueTagHtml(type, text, extraClass) {
    var tm = tissueMeta(type);
    var c = (tm && tm.color) ? tm.color : '#64748b';
    return '<span class="tag' + (extraClass ? ' ' + extraClass : '') + '" style="background:' + esc(c) + '1a;color:' + esc(c) + ';border-color:' + esc(c) + '55" title="' + esc((tm && tm.label) || type || '') + '">' + esc(text == null ? ((tm && tm.short) || type || '') : text) + '</span>';
  }
  function refreshTissueOverrideSelect() {
    var tsel = $('#paramTissueOverride');
    if (!tsel) return;
    var cur = tsel.value || '';
    tsel.innerHTML = '<option value="">自动（按样本元数据）</option>';
    tissueList().forEach(function (t) {
      var o = document.createElement('option');
      o.value = t.value; o.textContent = t.label + '（' + t.short + '，二次α称“' + t.secondary_label + '”）';
      tsel.appendChild(o);
    });
    tsel.value = tissueList().some(function (t) { return t.value === cur; }) ? cur : '';
  }
  function stageListAll() {
    var list = (state.config && state.config.stages) || [];
    return list.length ? list : STAGE_FALLBACK;
  }
  function stageMeta(stage) {
    var list = stageListAll();
    for (var i = 0; i < list.length; i++) if (list[i].value === stage) return list[i];
    return { value: stage || '', key: stage || '', label: stage || '—', color: '#64748b' };
  }
  function stageOrder() { return stageListAll().map(function (s) { return s.value; }); }
  function engineMeta(key) {
    var list = (state.config && state.config.engines) || [];
    for (var i = 0; i < list.length; i++) if (list[i].value === key) return list[i];
    return { value: key, label: key, short: key, description: '' };
  }
  function engineShort(key) { var m = engineMeta(key); return m.short || m.label || key || '—'; }
  function engineLabel(key) { var m = engineMeta(key); return m.label || key || '—'; }
  function engineColor(key) { return ENGINE_COLORS[key] || '#0ea5e9'; }
  function metricLabel(key) {
    var ml = (state.config && state.config.metric_labels) || {};
    if (ml[key]) return ml[key];
    for (var i = 0; i < CORE_METRICS.length; i++) if (CORE_METRICS[i].key === key) return CORE_METRICS[i].label;
    return key;
  }
  function metricUnit(key) {
    if (CORE_MAP[key]) return CORE_MAP[key].unit;
    if (key.indexOf('_pct') >= 0) return '%';
    if (key.indexOf('_um') >= 0) return 'µm';
    return '';
  }
  function metricValue(res, key) {
    var a = res && res.analysis; if (!a) return null;
    var pf = a.phase_fractions || {};
    switch (key) {
      case 'equiaxed_alpha_pct': return isNum(pf.equiaxed_alpha) ? Number(pf.equiaxed_alpha) : null;
      case 'equiaxed_mean_ecd_um': return isNum(a.equiaxed_alpha && a.equiaxed_alpha.stats && a.equiaxed_alpha.stats.mean_ecd_um) ? Number(a.equiaxed_alpha.stats.mean_ecd_um) : null;
      case 'equiaxed_median_ecd_um': return isNum(a.equiaxed_alpha && a.equiaxed_alpha.stats && a.equiaxed_alpha.stats.median_ecd_um) ? Number(a.equiaxed_alpha.stats.median_ecd_um) : null;
      case 'grain_count': return isNum(a.equiaxed_alpha && a.equiaxed_alpha.grain_count) ? Number(a.equiaxed_alpha.grain_count) : null;
      case 'secondary_alpha_pct': return isNum(pf.secondary_alpha) ? Number(pf.secondary_alpha) : null;
      case 'secondary_mean_width_um': return isNum(a.secondary_alpha && a.secondary_alpha.width && a.secondary_alpha.width.mean_um) ? Number(a.secondary_alpha.width.mean_um) : null;
      case 'secondary_median_width_um': return isNum(a.secondary_alpha && a.secondary_alpha.width && a.secondary_alpha.width.median_um) ? Number(a.secondary_alpha.width.median_um) : null;
      case 'secondary_mean_length_um': return isNum(a.secondary_alpha && a.secondary_alpha.mean_length_um) ? Number(a.secondary_alpha.mean_length_um) : null;
      case 'beta_pct': return isNum(pf.beta) ? Number(pf.beta) : null;
      case 'alpha_total_pct': return isNum(pf.alpha_total) ? Number(pf.alpha_total) : null;
      default: return null;
    }
  }
  function secLabelOf(res) {
    if (res) {
      if (res.analysis && res.analysis.secondary_alpha && res.analysis.secondary_alpha.label) return res.analysis.secondary_alpha.label;
      if (res.sample && res.sample.secondary_label) return res.sample.secondary_label;
    }
    return '片层α';
  }

  /* ------------------------------------------------------------ dataset helpers */
  function samplesOf(source) {
    var src = source || state.source;
    var ds = state.datasets[src];
    return (ds && ds.samples) || [];
  }
  function activeId() { return state.activeId[state.source]; }
  function activeSample() {
    var id = activeId();
    if (!id) return null;
    var arr = samplesOf();
    for (var i = 0; i < arr.length; i++) if (arr[i].id === id) return arr[i];
    return null;
  }
  function sampleById(id, source) {
    var arr = samplesOf(source);
    for (var i = 0; i < arr.length; i++) if (arr[i].id === id) return arr[i];
    return null;
  }
  function sampleShort(s) { return (s && (s.short_name || s.field || s.id)) || '—'; }
  function sampleLabel(s) {
    if (!s) return '—';
    return sampleShort(s) + ' · ' + (s.stage || '—');
  }
  function sampleAxisLabel(s) {
    if (!s) return '—';
    return sampleShort(s) + '·' + (s.stage_key || s.stage || '');
  }
  function sortSamples(list) {
    var tOrd = tissueOrder(), sOrd = stageOrder();
    return (list || []).slice().sort(function (a, b) {
      var ta = tOrd.indexOf(a.tissue_type), tb = tOrd.indexOf(b.tissue_type);
      if (ta < 0) ta = 99; if (tb < 0) tb = 99;
      if (ta !== tb) return ta - tb;
      var sa = sOrd.indexOf(a.stage), sb = sOrd.indexOf(b.stage);
      if (sa < 0) sa = 99; if (sb < 0) sb = 99;
      if (sa !== sb) return sa - sb;
      var fa = String(a.field || a.short_name || ''), fb = String(b.field || b.short_name || '');
      return fa.localeCompare(fb, 'zh-CN', { numeric: true });
    });
  }
  function orderedSamples() { return sortSamples(samplesOf()); }
  function selectedSet(source) {
    var src = source || state.source;
    if (!state.selection[src]) state.selection[src] = new Set();
    return state.selection[src];
  }
  function matchesFilters(s) {
    if (state.stageFilter && !state.stageFilter.has(s.stage || '')) return false;
    if (state.tissueFilter !== 'all' && s.tissue_type !== state.tissueFilter) return false;
    return true;
  }
  function effectiveIds() {
    var sel = selectedSet();
    return samplesOf().filter(function (s) { return sel.has(s.id) && matchesFilters(s); }).map(function (s) { return s.id; });
  }
  function effectiveSet() { return new Set(effectiveIds()); }
  function ensureSelection(source, samples) {
    var ids = samples.map(function (s) { return s.id; });
    var idset = new Set(ids);
    var known = state.knownIds[source] || (state.knownIds[source] = new Set());
    var sel = state.selection[source];
    if (!sel) {
      sel = new Set(ids);
      state.selection[source] = sel;
      ids.forEach(function (id) { known.add(id); });
      return;
    }
    Array.from(sel).forEach(function (id) { if (!idset.has(id)) sel.delete(id); });
    ids.forEach(function (id) { if (!known.has(id)) { sel.add(id); known.add(id); } });
    Array.from(known).forEach(function (id) { if (!idset.has(id)) known.delete(id); });
  }
  function stageList() {
    var cfg = stageOrder(), extra = [];
    samplesOf().forEach(function (s) { if (cfg.indexOf(s.stage) < 0 && extra.indexOf(s.stage) < 0) extra.push(s.stage); });
    return cfg.concat(extra);
  }
  function hasFreshResult(id) {
    var r = state.results[resultKey(id)];
    return !!(r && r._paramsKey === paramsKey());
  }
  function resultOf(id) {
    var r = state.results[resultKey(id)];
    return (r && r._paramsKey === paramsKey()) ? r : null;
  }

  /* ------------------------------------------------------------ toast / modal / confirm */
  function toast(msg, type, ms) {
    var box = $('#toastContainer');
    if (!box) return;
    type = type || 'info';
    var div = document.createElement('div');
    div.className = 'toast ' + type;
    var icon = type === 'success' ? '✓' : type === 'error' ? '!' : type === 'warn' ? '!' : 'i';
    div.innerHTML = '<span class="t-icon">' + icon + '</span><span class="t-msg">' + esc(msg) + '</span><button type="button" class="t-close" aria-label="关闭提示">×</button>';
    box.appendChild(div);
    while (box.children.length > 5) box.removeChild(box.firstChild);
    var timer = setTimeout(close, ms || (type === 'error' ? 6500 : 3800));
    function close() {
      clearTimeout(timer);
      if (!div.parentNode) return;
      div.classList.add('out');
      setTimeout(function () { if (div.parentNode) div.parentNode.removeChild(div); }, 240);
    }
    div.querySelector('.t-close').addEventListener('click', close);
  }
  function openModal(id) {
    var el = document.getElementById(id);
    if (!el) return;
    el.classList.remove('hidden');
    if (state.modalStack.indexOf(id) < 0) state.modalStack.push(id);
    document.body.classList.add('modal-open');
  }
  function closeModal(id) {
    var el = document.getElementById(id);
    if (!el || el.classList.contains('hidden')) return;
    el.classList.add('hidden');
    state.modalStack = state.modalStack.filter(function (x) { return x !== id; });
    if (!state.modalStack.length) document.body.classList.remove('modal-open');
    if (id === 'confirmModal' && state.confirmResolve) {
      var r = state.confirmResolve;
      state.confirmResolve = null;
      r(false);
    }
  }
  function confirmDialog(opts) {
    opts = opts || {};
    return new Promise(function (resolve) {
      state.confirmResolve = resolve;
      $('#confirmTitle').textContent = opts.title || '确认操作';
      $('#confirmMessage').textContent = opts.message || '';
      $('#confirmOk').textContent = opts.okText || '确定';
      $('#confirmOk').className = 'btn ' + (opts.danger === false ? 'primary' : 'danger');
      openModal('confirmModal');
    });
  }
  function settleConfirm(val) {
    var r = state.confirmResolve;
    state.confirmResolve = null;
    if (val && r) {
      closeModal('confirmModal');
      r(true);
    } else {
      closeModal('confirmModal');
    }
  }
  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).then(function () { return true; }).catch(function () { return legacyCopy(text); });
    }
    return Promise.resolve(legacyCopy(text));
  }
  function legacyCopy(text) {
    try {
      var ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      var ok = document.execCommand('copy');
      document.body.removeChild(ta);
      return ok;
    } catch (e) { return false; }
  }

  /* ------------------------------------------------------------ status / boot */
  function setStatus(text, kind) {
    var t = $('#topStatusText'), d = $('#topStatusDot');
    if (t) t.textContent = text;
    if (d) d.className = 'status-dot' + (kind ? ' ' + kind : '');
  }
  function setBootText(text) { var el = $('#bootText'); if (el) el.textContent = text; }
  function hideBoot() {
    var el = $('#bootOverlay');
    if (el) el.classList.add('hidden');
    if (state.bootTimer) { clearInterval(state.bootTimer); state.bootTimer = null; }
  }
  function showBootError(err) {
    var e = $('#bootError'), s = $('#bootStatus'), t = $('#bootErrorText');
    if (s) s.classList.add('hidden');
    if (e) e.classList.remove('hidden');
    if (t) t.textContent = '无法连接分析服务：' + (err && err.message ? err.message : '未知错误') + '。请确认后端已启动（默认 http://127.0.0.1:8770），然后点击“重新连接”。';
    setStatus('无法连接分析服务', 'error');
  }

  /* ============================================================ PARAMS */
  function applyDefaultParamsToForm() {
    var d = (state.config && state.config.default_params) || {};
    var form = $('#paramForm');
    if (!form) return;
    state.applyingParams = true;
    $$('[data-param]', form).forEach(function (el) {
      var k = el.getAttribute('data-param');
      if (!(k in d)) return;
      var v = d[k];
      if (el.type === 'checkbox') el.checked = !!v;
      else if (k === 'tissue_type_override') el.value = v || '';
      else if (k === 'engine') el.value = v || 'hybrid';
      else if (el.tagName === 'SELECT') {
        var sv = String(v == null ? '' : v);
        if (!Array.from(el.options).some(function (o) { return o.value === sv; })) {
          var op = document.createElement('option');
          op.value = sv; op.textContent = sv;
          el.appendChild(op);
        }
        el.value = sv;
      } else el.value = (v === null || v === undefined) ? '' : String(v);
    });
    state.applyingParams = false;
    syncParamBadges();
  }
  function initFormFromConfig() {
    var cfg = state.config || {};
    var eng = $('#paramEngine');
    if (eng) {
      eng.innerHTML = '';
      (cfg.engines || []).forEach(function (e) {
        var o = document.createElement('option');
        o.value = e.value; o.textContent = e.label;
        eng.appendChild(o);
      });
    }
    refreshTissueOverrideSelect();
    var mw = $('#paramMaxWidth');
    if (mw) {
      var dv = String((cfg.default_params || {}).analysis_max_width || 2400);
      if (!Array.from(mw.options).some(function (o) { return o.value === dv; })) {
        var o2 = document.createElement('option');
        o2.value = dv; o2.textContent = dv;
        mw.appendChild(o2);
      }
    }
    applyDefaultParamsToForm();
    syncParamBadges();
  }
  function readParamsFromForm() {
    var p = {};
    $$('#paramForm [data-param]').forEach(function (el) {
      var k = el.getAttribute('data-param');
      if (el.type === 'checkbox') p[k] = !!el.checked;
      else if (k === 'tissue_type_override') p[k] = el.value || null;
      else if (k === 'engine') p[k] = el.value || 'hybrid';
      else if (k === 'analysis_max_width') p[k] = parseInt(el.value, 10) || 2400;
      else if (el.type === 'range' || el.type === 'number') {
        var v = Number(el.value);
        p[k] = isFinite(v) ? v : 0;
      } else p[k] = el.value;
    });
    var d = (state.config && state.config.default_params) || {};
    Object.keys(d).forEach(function (k) { if (!(k in p)) p[k] = d[k]; });
    return p;
  }
  function syncParamBadges() {
    var r = $('#betaSensRange');
    var v = r ? Number(r.value) : 0;
    var out = $('#betaSensVal');
    if (out) {
      out.textContent = (v > 0 ? '+' : '') + v.toFixed(2);
      out.style.color = v > 0 ? '#b45309' : (v < 0 ? '#1d4ed8' : '#1d4ed8');
    }
    var eng = $('#paramEngine');
    var hint = $('#engineHint');
    if (eng && hint) {
      var m = engineMeta(eng.value);
      hint.textContent = m.description || '';
    }
    updateParamActiveInfo();
  }
  function updateParamActiveInfo() {
    var el = $('#paramActiveInfo');
    if (!el) return;
    var s = activeSample();
    el.value = s ? sampleLabel(s) : '—';
  }
  function onParamFormEvent(ev) {
    if (state.applyingParams) return;
    var t = ev.target;
    if (t && t.id === 'betaSensRange') syncParamBadges();
    if (t && t.id === 'paramEngine') syncParamBadges();
    clearTimeout(state.paramTimer);
    state.paramTimer = setTimeout(function () { state.paramTimer = null; applyParamChange(); }, 350);
  }
  function resetParams() {
    applyDefaultParamsToForm();
    state.paramTimer = null;
    applyParamChange(true);
    toast('参数已恢复默认值', 'info', 2200);
  }
  function applyParamChange(force) {
    var next = readParamsFromForm();
    var nextKey = paramsKeyOf(next);
    if (!force && nextKey === paramsKey()) return;
    state.params = next;
    state.paramsEpoch++;
    state.results = {};
    state.batch = { key: '', items: [], stats: null, errors: [], loading: false, error: null, epoch: -1 };
    state.batchSeq++;
    state.sens = { key: '', rows: null, loading: false, error: null };
    state.lastError = null;
    state.analyzing = false;
    state.analyzeSeq++;
    renderSidebar();
    renderFilters();
    renderViewMeta();
    updateTopMeta();
    if (!activeSample()) { renderNoSamplesState(); return; }
    analyzeActive({ keepCurrent: true });
    if (state.view === 'batch' || state.view === 'stats') scheduleBatch(90);
  }
  function paramsSummaryText() {
    var p = state.params || {};
    var parts = [];
    parts.push('引擎 ' + engineShort(p.engine || 'hybrid'));
    parts.push('β 灵敏度 ' + fmtSigned(p.beta_sensitivity == null ? 0 : p.beta_sensitivity, 2));
    parts.push('等轴最小厚度 ' + fmtNum(p.equiaxed_min_thickness_um, 1) + ' µm');
    parts.push('最小晶粒面积 ' + fmtNum(p.min_grain_area_um2, 0) + ' µm²');
    parts.push('分辨率 ' + (p.analysis_max_width || 2400) + ' px');
    parts.push('交叉校验 ' + (p.cross_check ? '开' : '关'));
    if (p.tissue_type_override) parts.push('组织覆盖 ' + tissueMeta(p.tissue_type_override).short);
    if (p.border_grains_excluded === false) parts.push('含边界晶粒');
    if (p.intensity_normalize === false) parts.push('未归一化');
    if (Math.abs(Number(p.beta_sensitivity || 0)) < 1e-9) { /* keep */ }
    return parts.join(' · ');
  }

  /* ============================================================ SIDEBAR & FILTERS */
  function renderSourceSwitch() {
    $$('#sourceSwitch button').forEach(function (b) {
      b.classList.toggle('active', b.getAttribute('data-source') === state.source);
    });
    var nB = samplesOf('builtin').length;
    var nU = samplesOf('uploads').length;
    var bBtn = $('#sourceSwitch button[data-source="builtin"]');
    var uBtn = $('#sourceSwitch button[data-source="uploads"]');
    if (bBtn) bBtn.textContent = '内置 ' + (nB || 0) + ' 图';
    if (uBtn) uBtn.textContent = '上传图像' + (nU ? ' · ' + nU : '');
  }
  function renderDatasetInfo() {
    var el = $('#datasetInfo');
    if (!el) return;
    var samples = samplesOf();
    var ds = state.datasets[state.source];
    if (state.source === 'builtin') {
      var elN = samples.filter(function (s) { return s.tissue_type === 'equiaxed_lamellar'; }).length;
      var ebN = samples.filter(function (s) { return s.tissue_type === 'equiaxed_basketweave'; }).length;
      var widths = [];
      samples.forEach(function (s) { if (isNum(s.field_width_um) && widths.indexOf(Number(s.field_width_um)) < 0) widths.push(Number(s.field_width_um)); });
      widths.sort(function (a, b) { return a - b; });
      var wTxt = widths.length ? (widths.length === 1 ? widths[0] + ' µm' : widths[0] + '–' + widths[widths.length - 1] + ' µm') : '—';
      el.innerHTML =
        '<div class="di-row"><span>数据集</span><b>SEM · ' + samples.length + ' 张</b></div>' +
        '<div class="di-row"><span>组织</span><b>EL ' + elN + ' · EB ' + ebN + '</b></div>' +
        '<div class="di-row"><span>视场 / 阶段</span><b>' + wTxt + ' · ' + stageList().length + ' 阶段</b></div>';
    } else if (!samples.length) {
      el.innerHTML = '<div class="di-row"><span>上传图像</span><b>0 张</b></div><div style="margin-top:3px;line-height:1.6;">尚未上传图像。点击右上角“导入图像”上传 SEM 原图，或切换至内置数据体验。</div>';
    } else {
      el.innerHTML =
        '<div class="di-row"><span>上传样本</span><b>' + samples.length + ' 张</b></div>' +
        '<div class="di-row"><span>存储位置</span><b>data/uploads/</b></div>' +
        '<div style="margin-top:3px;line-height:1.6;">上传图像按各自标尺与裁切参数分析；可随时删除或清空。</div>';
    }
    var um = $('#uploadManage');
    if (um) um.classList.toggle('hidden', !(state.source === 'uploads' && samples.length));
    var ver = $('#datasetVersion');
    if (ver && state.config) ver.textContent = 'v' + state.config.version;
  }
  function qcBadgeHtml(id, pending) {
    var r = resultOf(id);
    if (!r) {
      if (pending) return '<span class="qc-badge pending" title="正在分析">…</span>';
      return '<span class="qc-badge pending">待分析</span>';
    }
    var qc = (r.analysis && r.analysis.qc) || {};
    var st = qc.status || 'ok';
    var manual = r.manual && r.manual.edited;
    return '<span class="qc-badge ' + esc(st) + '" title="质控状态：' + esc(STATUS_TEXT[st] || st) + (isNum(qc.score) ? ' · 评分 ' + qc.score : '') + '">' + esc(STATUS_SHORT[st] || st) + '</span>' +
      (manual ? '<span class="qc-badge manual" title="已应用人工修正">✎ 修正</span>' : '');
  }
  function renderSidebar() {
    renderSourceSwitch();
    renderDatasetInfo();
    var samples = samplesOf();
    var sel = selectedSet();
    var pending = !!(state.batch.loading || state.analyzing);
    var count = $('#sampleCount');
    if (count) count.textContent = String(samples.length);
    var hint = $('#selectHint');
    if (hint) hint.textContent = samples.length ? (sel.size + '/' + samples.length + ' 已选') : '勾选参与统计/导出';
    var list = $('#sampleList');
    var empty = $('#sampleListEmpty');
    if (!list) return;
    if (!samples.length) {
      list.innerHTML = '';
      if (empty) { empty.classList.remove('hidden'); empty.textContent = state.source === 'uploads' ? '尚未上传图像，点击“导入图像”开始。' : '暂无样本'; }
      updateParamActiveInfo();
      updateTopMeta();
      return;
    }
    if (empty) empty.classList.add('hidden');
    var groups = tissueOrder();
    samples.forEach(function (s) { if (groups.indexOf(s.tissue_type) < 0) groups.push(s.tissue_type); });
    var html = '';
    groups.forEach(function (tt) {
      var gs = sortSamples(samples.filter(function (s) { return s.tissue_type === tt; }));
      if (!gs.length) return;
      var tm = tissueMeta(tt);
      var gsel = gs.filter(function (s) { return sel.has(s.id); }).length;
      html += '<div class="group-head" style="--gc:' + esc(tm.color || '#64748b') + '"><span class="group-dot" style="background:' + esc(tm.color || '#64748b') + '"></span><span>' + esc(tm.label) + ' · ' + esc(tm.short) + '</span><span class="group-count">' + gsel + '/' + gs.length + '</span></div>';
      gs.forEach(function (s) {
        var checked = sel.has(s.id);
        var active = activeId() === s.id;
        var sm = stageMeta(s.stage);
        var isUp = state.source === 'uploads';
        html += '<div class="sample-item' + (active ? ' is-active' : '') + (checked ? '' : ' is-unchecked') + (isUp ? ' is-upload' : '') + '" data-id="' + esc(s.id) + '" role="button" tabindex="0" title="' + esc(s.name || s.id) + '" aria-pressed="' + (active ? 'true' : 'false') + '">' +
          '<input type="checkbox" class="sample-check" data-check="' + esc(s.id) + '"' + (checked ? ' checked' : '') + ' aria-label="选择 ' + esc(s.name || s.id) + '">' +
          '<div class="sample-main">' +
          '<div class="sample-name"><span class="sn-short">' + esc(sampleShort(s)) + '</span><span class="stage-chip" style="--stage-color:' + esc(sm.color || '#64748b') + '">' + esc(sm.label || s.stage || '—') + '</span></div>' +
          '<div class="sample-sub"><span>' + esc((tm.short || '') + ' · ' + (s.field || s.id)) + '</span>' + qcBadgeHtml(s.id, pending) + '</div>' +
          '</div>' +
          (isUp ? '<button type="button" class="sample-del" data-del="' + esc(s.id) + '" title="删除上传样本" aria-label="删除上传样本">×</button>' : '') +
          '</div>';
      });
    });
    list.innerHTML = html;
    updateParamActiveInfo();
    updateTopMeta();
  }
  function updateTopMeta() {
    var el = $('#topMeta');
    if (!el) return;
    var samples = samplesOf();
    var sel = selectedSet();
    var eff = effectiveIds().length;
    var s = activeSample();
    var parts = [SOURCE_LABEL[state.source] + ' ' + samples.length + ' 图', '已选 ' + sel.size, '参与统计 ' + eff];
    if (s) parts.push('当前 ' + sampleShort(s));
    el.textContent = parts.join(' · ');
  }

  function renderChips(container, kind) {
    if (!container) return;
    var samples = samplesOf();
    var sel = selectedSet();
    var html = '';
    if (kind === 'stage') {
      var stages = stageList();
      var total = samples.filter(function (s) { return sel.has(s.id) && (state.tissueFilter === 'all' || s.tissue_type === state.tissueFilter); }).length;
      html += '<button type="button" class="chip' + (state.stageFilter === null ? ' active' : '') + '" data-chip-stage="__all__"><span>全部阶段</span><span class="chip-n">' + total + '</span></button>';
      stages.forEach(function (st) {
        var sm = stageMeta(st);
        var c = samples.filter(function (s) { return s.stage === st && sel.has(s.id) && (state.tissueFilter === 'all' || s.tissue_type === state.tissueFilter); }).length;
        var active = state.stageFilter === null || state.stageFilter.has(st);
        html += '<button type="button" class="chip' + (active ? ' active' : '') + '" data-chip-stage="' + esc(st) + '" style="--c:' + esc(sm.color || '#64748b') + '"><span class="chip-dot"></span><span>' + esc(sm.label || st) + '</span><span class="chip-n">' + c + '</span></button>';
      });
    } else {
      var allN = samples.filter(function (s) { return sel.has(s.id) && (state.stageFilter === null || state.stageFilter.has(s.stage || '')); }).length;
      html += '<button type="button" class="chip' + (state.tissueFilter === 'all' ? ' active' : '') + '" data-chip-tissue="all"><span>全部</span><span class="chip-n">' + allN + '</span></button>';
      tissueList().forEach(function (t) {
        var c = samples.filter(function (s) { return s.tissue_type === t.value && sel.has(s.id) && (state.stageFilter === null || state.stageFilter.has(s.stage || '')); }).length;
        html += '<button type="button" class="chip' + (state.tissueFilter === t.value ? ' active' : '') + '" data-chip-tissue="' + esc(t.value) + '" style="--c:' + esc(t.color || '#64748b') + '"><span class="chip-dot"></span><span>' + esc(t.label) + ' ' + esc(t.short) + '</span><span class="chip-n">' + c + '</span></button>';
      });
    }
    container.innerHTML = html;
  }
  function filterSummaryHtml() {
    var samples = samplesOf();
    var sel = selectedSet();
    var eff = effectiveIds();
    var stageDesc = state.stageFilter === null ? '全部' : (state.stageFilter.size ? Array.from(state.stageFilter).map(function (s) { return stageMeta(s).label || s; }).join('、') : '无');
    var tissueDesc = state.tissueFilter === 'all' ? '全部' : tissueMeta(state.tissueFilter).label;
    return '参与统计 <b>' + eff.length + '</b> / ' + samples.length + ' 张 · 已勾选 <b>' + sel.size + '</b> · 阶段：<b>' + esc(stageDesc) + '</b> · 组织：<b>' + esc(tissueDesc) + '</b>';
  }
  function renderFilters() {
    renderChips($('#batchStageChips'), 'stage');
    renderChips($('#statsStageChips'), 'stage');
    renderChips($('#batchTissueChips'), 'tissue');
    renderChips($('#statsTissueChips'), 'tissue');
    var h = filterSummaryHtml();
    var a = $('#batchFilterSummary'), b = $('#statsFilterSummary');
    if (a) a.innerHTML = h;
    if (b) b.innerHTML = h;
    updateTopMeta();
  }
  function onChipClick(ev) {
    var btn = ev.target.closest('button.chip');
    if (!btn) return;
    if (btn.hasAttribute('data-chip-stage')) {
      var st = btn.getAttribute('data-chip-stage');
      if (st === '__all__') state.stageFilter = null;
      else {
        var all = stageList();
        var cur = state.stageFilter ? new Set(state.stageFilter) : new Set(all);
        if (cur.has(st)) cur.delete(st); else cur.add(st);
        state.stageFilter = (cur.size === all.length) ? null : cur;
      }
    } else if (btn.hasAttribute('data-chip-tissue')) {
      state.tissueFilter = btn.getAttribute('data-chip-tissue') || 'all';
    }
    afterFilterChange();
  }
  function afterFilterChange() {
    state.sens = { key: '', rows: null, loading: false, error: null };
    renderFilters();
    renderSidebar();
    if (state.view === 'batch') { renderBatchView(); scheduleBatch(0); }
    else if (state.view === 'stats') { renderStatsView(); scheduleBatch(0); }
    else if (!state.batchWarmed) scheduleBatch(280);
    renderViewMeta();
  }
  function setSelectionForAll(checked) {
    var samples = samplesOf();
    var sel = selectedSet();
    if (checked) samples.forEach(function (s) { sel.add(s.id); });
    else sel.clear();
    afterSelectionChange();
  }
  function toggleSelection(id, checked) {
    var sel = selectedSet();
    if (checked) sel.add(id); else sel.delete(id);
    afterSelectionChange();
  }
  function afterSelectionChange() {
    renderSidebar();
    renderFilters();
    if (state.view === 'batch') { renderBatchView(); scheduleBatch(0); }
    else if (state.view === 'stats') { renderStatsView(); scheduleBatch(0); }
    else if (!state.batchWarmed) scheduleBatch(280);
    renderViewMeta();
  }

  /* ============================================================ SOURCE / DATASET */
  async function loadDataset(source) {
    var data = await api('/api/dataset?source=' + encodeURIComponent(source));
    state.datasets[source] = data;
    var samples = data.samples || [];
    ensureSelection(source, samples);
    if (state.stageFilter) {
      var avail = new Set();
      samples.forEach(function (s) { avail.add(s.stage || ''); });
      var keep = new Set(Array.from(state.stageFilter).filter(function (s) { return avail.has(s); }));
      if (!keep.size) state.stageFilter = null; else if (keep.size === avail.size) state.stageFilter = null; else state.stageFilter = keep;
    }
    if (state.tissueFilter !== 'all') {
      var tset = new Set(samples.map(function (s) { return s.tissue_type; }));
      if (!tset.has(state.tissueFilter)) state.tissueFilter = 'all';
    }
    var ids = samples.map(function (s) { return s.id; });
    if (!state.activeId[source] || ids.indexOf(state.activeId[source]) < 0) state.activeId[source] = ids[0] || null;
    return data;
  }
  async function switchSource(source) {
    if (!source || source === state.source) return;
    state.source = source;
    state.stageFilter = null;
    state.tissueFilter = 'all';
    state.current = null;
    state.viewerApplied = null;
    state.lastError = null;
    state.analyzing = false;
    state.analyzeSeq++;
    state.batchSeq++;
    state.batch = { key: '', items: [], stats: null, errors: [], loading: false, error: null, epoch: -1 };
    state.batchWarmed = false;
    state.sens = { key: '', rows: null, loading: false, error: null };
    state.exportResult = null;
    state.exportSel = null;
    try {
      await loadDataset(source);
    } catch (err) {
      state.source = source === 'builtin' ? 'uploads' : 'builtin';
      renderAll();
      toast('切换数据源失败：' + err.message, 'error', 6500);
      return;
    }
    renderAll();
    var active = activeSample();
    if (active) {
      await selectSample(active.id);
    } else {
      renderNoSamplesState();
    }
    if (state.view === 'batch' || state.view === 'stats') ensureBatch();
  }
  function renderAll() {
    renderSourceSwitch();
    renderDatasetInfo();
    renderSidebar();
    renderFilters();
    renderSingle();
    renderBatchView();
    renderStatsView();
    renderQcView();
    renderViewMeta();
    updateTopMeta();
  }
  function renderNoSamplesState() {
    state.current = null;
    state.viewerApplied = null;
    state.analyzing = false;
    state.lastError = null;
    state.analyzeSeq++;
    state.batchSeq++;
    state.batch = { key: '', items: [], stats: null, errors: [], loading: false, error: null, epoch: -1 };
    state.sens = { key: '', rows: null, loading: false, error: null };
    TMSViewer.showEmpty('暂无上传图像', '点击右上角“导入图像”上传 SEM 原图。');
    renderSingle();
    renderBatchView();
    renderStatsView();
    renderQcView();
    renderSidebar();
    renderFilters();
    renderViewMeta();
    updateTopMeta();
    setStatus('就绪 · 暂无样本', 'ok');
  }

  /* ============================================================ ANALYZE / BATCH */
  async function selectSample(id, opts) {
    opts = opts || {};
    var sample = sampleById(id);
    if (!sample) return;
    state.activeId[state.source] = id;
    state.lastError = null;
    var key = resultKey(id);
    var cached = state.results[key];
    if (cached && cached._paramsKey === paramsKey()) {
      state.current = cached;
      state.viewerApplied = null;
      state.lastError = null;
      state.analyzing = false;
      setStatus('分析就绪 · ' + sampleLabel(sample) + ' · ' + fmtElapsed(cached), 'ok');
      renderAfterResult();
      return;
    }
    state.current = null;
    state.viewerApplied = null;
    state.analyzing = true;
    renderSidebar();
    renderSingle();
    renderViewMeta();
    TMSViewer.beginLoading('正在分析 ' + sampleLabel(sample) + ' …');
    await analyzeActive();
  }
  async function analyzeActive(opts) {
    opts = opts || {};
    var sample = activeSample();
    if (!sample) return null;
    var key = resultKey(sample.id);
    var pKey = paramsKey();
    if (!opts.force) {
      var cached = state.results[key];
      if (cached && cached._paramsKey === pKey) {
        state.current = cached;
        state.viewerApplied = null;
        renderAfterResult();
        return cached;
      }
    }
    var seq = ++state.analyzeSeq;
    var epoch = state.paramsEpoch;
    var source = state.source;
    state.analyzing = true;
    state.lastError = null;
    setStatus('正在分析 ' + sampleLabel(sample) + ' …', 'busy');
    setSingleLoading(true);
    if (state.current) TMSViewer.showLoading('正在重新分析…');
    else { TMSViewer.beginLoading('正在分析 ' + sampleLabel(sample) + ' …'); state.viewerApplied = null; }
    renderViewMeta();
    updateTopMeta();
    try {
      var res = await api('/api/analyze', { method: 'POST', body: { source: source, sample_id: sample.id, params: state.params } });
      if (seq !== state.analyzeSeq || epoch !== state.paramsEpoch || state.source !== source) return null;
      res._paramsKey = pKey;
      state.results[key] = res;
      state.current = res;
      state.viewerApplied = null;
      state.analyzing = false;
      setSingleLoading(false);
      setStatus('分析就绪 · ' + sampleLabel(sample) + ' · ' + fmtElapsed(res), 'ok');
      renderAfterResult();
      if (state.view === 'batch' || state.view === 'stats') scheduleBatch(60);
      else if (!state.batchWarmed) scheduleBatch(500);
      return res;
    } catch (err) {
      if (seq !== state.analyzeSeq || epoch !== state.paramsEpoch) return null;
      state.analyzing = false;
      state.lastError = err.message || '分析失败';
      setSingleLoading(false);
      setStatus('分析失败：' + state.lastError, 'error');
      toast('分析失败：' + state.lastError, 'error', 6500);
      if (!state.current) {
        state.viewerApplied = null;
        TMSViewer.showError(state.lastError);
        renderSingle();
      } else {
        TMSViewer.hideLoading();
        renderSingle();
      }
      return null;
    }
  }
  function setSingleLoading(on) {
    var v = $('#view-single');
    if (v) v.classList.toggle('is-loading', !!on);
  }
  function batchKey(ids) { return state.source + '|' + state.paramsEpoch + '|' + ids.join(','); }
  function scheduleBatch(delay) {
    clearTimeout(state.batchTimer);
    state.batchTimer = setTimeout(function () {
      state.batchTimer = null;
      fetchBatchForCurrent();
    }, delay == null ? 300 : delay);
  }
  function fetchBatchForCurrent() {
    var need = state.view === 'batch' || state.view === 'stats';
    if (!need && state.batchWarmed) return;
    ensureBatch();
  }
  async function ensureBatch(force) {
    var ids = effectiveIds();
    var key = batchKey(ids);
    if (!ids.length) {
      state.batchSeq++;
      state.batch = { key: key, items: [], stats: null, errors: [], loading: false, error: null, epoch: state.paramsEpoch };
      renderBatchView();
      renderStatsView();
      return;
    }
    var allFresh = ids.every(function (id) { return hasFreshResult(id); });
    if (!force && state.batch.key === key && state.batch.epoch === state.paramsEpoch && !state.batch.loading && !state.batch.error && allFresh) {
      renderBatchView();
      renderStatsView();
      return;
    }
    if (state.batch.loading && state.batch.key === key && state.batch.epoch === state.paramsEpoch) {
      renderBatchView();
      renderStatsView();
      return;
    }
    var seq = ++state.batchSeq;
    var source = state.source;
    var epoch = state.paramsEpoch;
    state.batch = { key: key, items: [], stats: null, errors: [], loading: true, error: null, epoch: epoch, ids: ids.slice() };
    renderBatchView();
    renderStatsView();
    renderViewMeta();
    try {
      var data = await api('/api/batch', { method: 'POST', body: { source: source, sample_ids: ids, params: state.params } });
      if (seq !== state.batchSeq) return;
      if (state.source !== source || state.paramsEpoch !== epoch || state.batch.key !== key) return;
      var pKey = paramsKey();
      var items = data.items || [];
      items.forEach(function (r) { r._paramsKey = pKey; if (r.sample && r.sample.id) state.results[source + '|' + r.sample.id] = r; });
      state.batch = { key: key, items: items, stats: data.stats || null, errors: data.errors || [], loading: false, error: null, epoch: epoch, ids: ids.slice() };
      state.batchWarmed = true;
      var active = activeSample();
      if (active && !state.analyzing && !(state.viewer && state.viewer.isEditing && state.viewer.isEditing())) {
        var r = resultOf(active.id);
        if (r && (!state.current || state.current._paramsKey !== pKey)) {
          state.current = r;
          state.viewerApplied = null;
          renderSingle();
        }
      }
      renderSidebar();
      renderBatchView();
      renderStatsView();
      if (state.view === 'qc') renderQcView();
      renderViewMeta();
      updateTopMeta();
      if (state.view === 'batch' || state.view === 'stats') {
        requestAnimationFrame(function () { CH.resizeAll(); });
      }
    } catch (err) {
      if (seq !== state.batchSeq) return;
      if (state.source !== source || state.paramsEpoch !== epoch) return;
      state.batch = { key: key, items: [], stats: null, errors: [], loading: false, error: err.message || '批量分析失败', epoch: epoch, ids: ids.slice() };
      renderBatchView();
      renderStatsView();
      toast('批量分析失败：' + (err.message || '未知错误'), 'error', 6500);
    }
  }
  function invalidateBatchAndSchedule(delay) {
    state.batch = { key: '', items: [], stats: null, errors: [], loading: false, error: null, epoch: -1 };
    state.batchSeq++;
    renderFilters();
    renderSidebar();
    renderViewMeta();
    updateTopMeta();
    if (state.view === 'batch') { renderBatchView(); scheduleBatch(delay == null ? 200 : delay); }
    else if (state.view === 'stats') { renderStatsView(); scheduleBatch(delay == null ? 200 : delay); }
    else if (!state.batchWarmed) scheduleBatch(delay == null ? 450 : delay);
  }

  /* ============================================================ VIEW SWITCH & META */
  function switchView(view) {
    if (['single', 'batch', 'stats', 'qc'].indexOf(view) < 0) return;
    state.view = view;
    $$('#viewTabs .tab').forEach(function (b) {
      var on = b.getAttribute('data-view') === view;
      b.classList.toggle('active', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    $$('.view').forEach(function (v) { v.classList.toggle('hidden', v.id !== 'view-' + view); });
    renderViewMeta();
    if (view === 'single') {
      renderSingle();
      requestAnimationFrame(function () { TMSViewer.onVisible(); CH.resizeAll(); });
      // charts are rendered by renderSingle when view === 'single'
    } else if (view === 'batch') {
      renderBatchView();
      ensureBatch();
      requestAnimationFrame(function () { CH.resizeAll(); renderBatchCharts(); });
    } else if (view === 'stats') {
      renderStatsView();
      ensureBatch();
      requestAnimationFrame(function () { CH.resizeAll(); renderStatsCharts(); });
    } else if (view === 'qc') {
      renderQcView();
      requestAnimationFrame(function () { CH.resizeAll(); renderQcCharts(); });
    }
    window.scrollTo({ top: 0, behavior: 'auto' });
  }
  function renderAfterResult() {
    renderSidebar();
    renderSingle();
    if (state.view === 'batch') renderBatchView();
    else if (state.view === 'stats') renderStatsView();
    else if (state.view === 'qc') renderQcView();
    renderViewMeta();
    updateTopMeta();
  }
  function renderViewMeta() {
    var el = $('#viewMeta');
    if (!el) return;
    var res = state.current;
    var sample = activeSample();
    var eff = effectiveIds().length;
    var total = samplesOf().length;
    var html = '';
    if (!sample) {
      html = '<span class="vm-item">' + esc(SOURCE_LABEL[state.source]) + ' · ' + total + ' 图</span>';
    } else {
      html += '<span class="vm-item"><b>' + esc(sampleLabel(sample)) + '</b></span>';
      if (res) {
        var qc = (res.analysis && res.analysis.qc) || {};
        var st = qc.status || 'ok';
        html += '<span class="vm-sep"></span><span class="vm-item">' + esc(engineShort((res.engine && res.engine.key) || (res.params && res.params.engine) || 'hybrid')) + '</span>';
        html += '<span class="vm-item">' + esc(fmtElapsed(res)) + '</span>';
        html += '<span class="vm-pill ' + esc(st) + '">QC ' + esc(STATUS_TEXT[st] || st) + (isNum(qc.score) ? ' · ' + qc.score : '') + '</span>';
        if (res.manual && res.manual.edited) html += '<span class="vm-pill">✎ 人工修正</span>';
      } else if (state.analyzing) {
        html += '<span class="vm-sep"></span><span class="vm-item"><span class="spinner sm" style="vertical-align:-2px;"></span> 分析中…</span>';
      } else if (state.lastError) {
        html += '<span class="vm-sep"></span><span class="vm-pill warn">分析失败</span>';
      }
      if (state.view === 'batch' || state.view === 'stats') {
        html += '<span class="vm-sep"></span><span class="vm-item">参与统计 <b>' + eff + '</b>/' + total + '</span>';
      }
      if (state.view === 'qc' && res && res.analysis && res.analysis.qc && res.analysis.qc.cross_check) {
        html += '<span class="vm-sep"></span><span class="vm-item">最大偏差 <b>' + fmtNum(res.analysis.qc.cross_check.max_delta_pp, 1) + ' pp</b></span>';
      }
    }
    el.innerHTML = html;
  }

  /* ============================================================ VIEWER HEADER / KPI / REFINE */
  function renderViewerHeader(res, sample) {
    var dot = $('#viewerTissueDot'), tl = $('#viewerTissueLabel'), sl = $('#viewerStageLabel');
    var title = $('#viewerTitle'), tags = $('#viewerTags');
    if (!sample) {
      if (dot) dot.style.background = '#94a3b8';
      if (tl) tl.textContent = '—';
      if (sl) sl.textContent = '样本信息';
      if (title) title.textContent = '尚未选择样本';
      if (tags) tags.innerHTML = '';
      updateLegendLabels('片层α');
      return;
    }
    var tm = tissueMeta(sample.tissue_type);
    var sm = stageMeta(sample.stage);
    if (dot) dot.style.background = tm.color || '#64748b';
    if (tl) tl.textContent = tm.label + ' · ' + tm.short;
    if (sl) sl.textContent = sm.label || sample.stage || '—';
    if (title) title.textContent = sample.name || sample.id;
    var secLabel = res ? secLabelOf(res) : (sample.secondary_label || tm.secondary_label || '片层α');
    updateLegendLabels(secLabel);
    if (tags) {
      var t = [];
      if (isNum(sample.field_width_um)) t.push('<span class="tag blue">视场 ' + fmtNum(sample.field_width_um, 1) + ' µm</span>');
      if (isNum(sample.scale_um_per_px)) t.push('<span class="tag">' + Number(sample.scale_um_per_px).toFixed(4) + ' µm/px</span>');
      if (res && res.analysis) t.push('<span class="tag">分析 ' + res.analysis.width + '×' + res.analysis.height + ' px</span>');
      if (res) {
        var engKey = (res.engine && res.engine.key) || (res.params && res.params.engine) || 'hybrid';
        t.push('<span class="tag">' + esc(engineShort(engKey)) + '</span>');
        var bs = res.params && isNum(res.params.beta_sensitivity) ? Number(res.params.beta_sensitivity) : 0;
        if (Math.abs(bs) > 1e-9) t.push('<span class="tag amber">β 灵敏度 ' + fmtSigned(bs, 2) + '</span>');
        if (res.params && res.params.cross_check === false) t.push('<span class="tag">交叉校验关</span>');
        if (res.params && res.params.tissue_type_override) t.push('<span class="tag amber">组织覆盖 ' + esc(tissueMeta(res.params.tissue_type_override).short) + '</span>');
        if (res.analysis && res.analysis.field_width_um && isNum(sample.field_width_um) && Math.abs(res.analysis.field_width_um - sample.field_width_um) > 0.01) t.push('<span class="tag">有效视场 ' + fmtNum(res.analysis.field_width_um, 1) + ' µm</span>');
        if (res.manual && res.manual.edited) t.push('<span class="tag amber">✎ 人工修正 ' + fmtNum(res.manual.edited_pixels_pct, 2) + '%</span>');
      }
      var srcTxt = sample.source === 'uploads' ? '上传' : '内置';
      t.push('<span class="tag mono">' + esc(sample.id) + '</span>');
      tags.innerHTML = t.join('');
    }
  }
  function updateLegendLabels(secLabel) {
    var v = secLabel || '片层α';
    var els = { legendSecLabel: v, brushSecLabel: v };
    Object.keys(els).forEach(function (id) { var e = document.getElementById(id); if (e) e.textContent = els[id]; });
    var wh = $('#widthHistTitle'); if (wh) wh.textContent = v + '宽度分布';
    var ws = $('#widthStatsTitle'); if (ws) ws.textContent = v + '宽度统计';
  }
  function renderLegend(res) {
    if (!res) {
      ['legendEq', 'legendSec', 'legendBeta'].forEach(function (id) { var e = document.getElementById(id); if (e) e.textContent = '—'; });
      var lr = $('#viewerLegendRight'); if (lr) lr.textContent = '—';
      return;
    }
    var pf = res.analysis.phase_fractions || {};
    var e1 = $('#legendEq'), e2 = $('#legendSec'), e3 = $('#legendBeta'), lr = $('#viewerLegendRight');
    if (e1) e1.textContent = fmtNum(pf.equiaxed_alpha, 1) + '%';
    if (e2) e2.textContent = fmtNum(pf.secondary_alpha, 1) + '%';
    if (e3) e3.textContent = fmtNum(pf.beta, 1) + '%';
    var a = res.analysis;
    if (lr) lr.textContent = '视场 ' + fmtNum(a.field_width_um, 1) + ' µm · ' + Number(a.scale_um_per_px || 0).toFixed(4) + ' µm/px · ' + a.width + '×' + a.height + ' px';
  }
  function setViewerBadge(res) {
    var el = $('#viewerBadge');
    if (!el) return;
    if (!res) { el.classList.add('hidden'); return; }
    el.classList.remove('hidden');
    el.textContent = (res.sample.name || res.sample.id) + ' · ' + res.analysis.width + '×' + res.analysis.height + ' px · 视场 ' + fmtNum(res.analysis.field_width_um, 1) + ' µm';
  }
  function renderKpiSkeleton() {
    var row = $('#kpiRow');
    if (!row) return;
    var labels = ['等轴α含量', '等轴α平均晶粒尺寸', '片层/网篮α含量', '片层/网篮α平均宽度', 'β相含量'];
    var colors = [PHASE.eq, PHASE.eq, PHASE.sec, PHASE.sec, PHASE.beta];
    var units = ['%', 'µm', '%', 'µm', '%'];
    var html = '';
    for (var i = 0; i < 5; i++) {
      html += '<div class="kpi-card skeleton" style="--accent:' + colors[i] + '">' +
        '<div class="kpi-top"><span class="kpi-dot"></span><span class="kpi-label">' + labels[i] + '</span><span class="kpi-idx">0' + (i + 1) + '</span></div>' +
        '<div class="kpi-value"><span class="kpi-num sk sk-num"></span><span class="kpi-unit">' + units[i] + '</span></div>' +
        '<div class="kpi-sub"><span class="sk sk-line" style="width:86%"></span></div>' +
        '<div class="kpi-bar"><i style="width:0%"></i></div>' +
        '</div>';
    }
    row.innerHTML = html;
  }
  function renderKpiError() {
    var row = $('#kpiRow');
    if (!row) return;
    var labels = ['等轴α含量', '等轴α平均晶粒尺寸', '片层/网篮α含量', '片层/网篮α平均宽度', 'β相含量'];
    var colors = [PHASE.eq, PHASE.eq, PHASE.sec, PHASE.sec, PHASE.beta];
    var units = ['%', 'µm', '%', 'µm', '%'];
    row.innerHTML = labels.map(function (l, i) {
      return '<div class="kpi-card" style="--accent:' + colors[i] + '"><div class="kpi-top"><span class="kpi-dot"></span><span class="kpi-label">' + l + '</span><span class="kpi-idx">0' + (i + 1) + '</span></div><div class="kpi-value"><span class="kpi-num" style="color:#94a3b8;">—</span><span class="kpi-unit">' + units[i] + '</span></div><div class="kpi-sub">分析失败或数据不可用</div></div>';
    }).join('');
  }
  function renderKpis(res) {
    var row = $('#kpiRow');
    if (!row) return;
    var a = res.analysis, pf = a.phase_fractions || {}, areas = a.phase_areas_um2 || {};
    var eq = a.equiaxed_alpha || {}, st = eq.stats || {};
    var sec = a.secondary_alpha || {}, w = sec.width || {};
    var secLabel = secLabelOf(res);
    var eqShare = isNum(pf.alpha_total) && Number(pf.alpha_total) > 0 ? (Number(pf.equiaxed_alpha) / Number(pf.alpha_total) * 100) : null;
    var cards = [
      {
        idx: '01', label: '等轴α含量', color: PHASE.eq, value: fmtNum(pf.equiaxed_alpha, 1), unit: '%',
        sub: (eqShare != null ? '占 α 总量 ' + fmtNum(eqShare, 1) + '%' : 'α 相组成') + ' · 面积 ' + fmtNum(areas.equiaxed_alpha, 1) + ' µm²',
        bar: clamp(Number(pf.equiaxed_alpha) || 0, 0, 100)
      },
      {
        idx: '02', label: '等轴α平均晶粒尺寸', color: PHASE.eq, value: fmtNum(st.mean_ecd_um, 1), unit: 'µm',
        sub: '中位 ' + fmtNum(st.median_ecd_um, 2) + ' µm · n=' + (st.count == null ? '—' : st.count) + '（剔除边界 ' + (eq.border_grain_count == null ? '—' : eq.border_grain_count) + '）',
        bar: null
      },
      {
        idx: '03', label: secLabel + '含量', color: PHASE.sec, value: fmtNum(pf.secondary_alpha, 1), unit: '%',
        sub: (sec.component_count == null ? '—' : sec.component_count) + ' 个连通域 · 面积 ' + fmtNum(areas.secondary_alpha, 1) + ' µm²',
        bar: clamp(Number(pf.secondary_alpha) || 0, 0, 100)
      },
      {
        idx: '04', label: secLabel + '平均宽度', color: PHASE.sec, value: fmtNum(w.mean_um, 2), unit: 'µm',
        sub: '中位 ' + fmtNum(w.median_um, 2) + ' µm · IQR ' + fmtNum(w.iqr_um, 2) + ' µm · n=' + (w.n == null ? '—' : w.n),
        bar: null
      },
      {
        idx: '05', label: 'β相含量', color: PHASE.beta, value: fmtNum(pf.beta, 1), unit: '%',
        sub: '面积 ' + fmtNum(areas.beta, 1) + ' µm² · α 总量 ' + fmtNum(pf.alpha_total, 1) + '%',
        bar: clamp(Number(pf.beta) || 0, 0, 100)
      }
    ];
    row.innerHTML = cards.map(function (c) {
      return '<div class="kpi-card" style="--accent:' + c.color + '">' +
        '<div class="kpi-top"><span class="kpi-dot"></span><span class="kpi-label">' + esc(c.label) + '</span><span class="kpi-idx">' + c.idx + '</span></div>' +
        '<div class="kpi-value"><span class="kpi-num">' + esc(c.value) + '</span><span class="kpi-unit">' + esc(c.unit) + '</span></div>' +
        '<div class="kpi-sub" title="' + esc(c.sub) + '">' + esc(c.sub) + '</div>' +
        (c.bar != null ? '<div class="kpi-bar"><i style="width:' + c.bar.toFixed(1) + '%;background:' + c.color + '"></i></div>' : '<div class="kpi-bar" style="visibility:hidden"><i></i></div>') +
        '</div>';
    }).join('');
  }
  function updateRefineHeader(res) {
    var manual = !!(res && res.manual && res.manual.edited);
    var mb = $('#manualBadge'), rb = $('#btnResetRefine');
    if (mb) mb.classList.toggle('hidden', !manual);
    if (rb) rb.classList.toggle('hidden', !manual);
    var editing = !!(state.viewer && state.viewer.isEditing && state.viewer.isEditing());
    var dirty = !!(state.viewer && state.viewer.hasStrokes && state.viewer.hasStrokes());
    var db = $('#dirtyBadge');
    if (db) db.classList.toggle('hidden', !dirty);
    var btn = $('#btnRefineToggle'), lbl = $('#btnRefineLabel');
    if (btn) btn.classList.toggle('active', editing);
    if (lbl) lbl.textContent = editing ? '退出修正' : '人工修正';
  }
  function renderSingleError(msg) {
    renderViewerHeader(null, activeSample());
    renderKpiError();
    var bodies = ['qcBody', 'crossCheckBody', 'grainStatsBody', 'widthStatsBody'];
    bodies.forEach(function (id) {
      var el = document.getElementById(id);
      if (el) el.innerHTML = '<div class="empty-inline">分析失败：' + esc(msg) + '<br>请调整参数后重试，或查看原图/参数设置。</div>';
    });
    var tb = $('#grainTableBody');
    if (tb) tb.innerHTML = '<tr class="empty-row"><td colspan="9">分析失败，暂无晶粒明细。' + esc(msg) + '</td></tr>';
    var gc = $('#grainTableCount'); if (gc) gc.textContent = '0';
    ['grainHistBox', 'widthHistBox'].forEach(function (id) { var b = document.getElementById(id); if (b) b.classList.add('empty'); });
    var gm = $('#grainHistMeta'), wm = $('#widthHistMeta');
    if (gm) gm.textContent = '—';
    if (wm) wm.textContent = '—';
    renderLegend(null);
    updateLegendLabels((activeSample() && activeSample().secondary_label) || '片层α');
    updateRefineHeader(null);
  }
  function renderPanelsPlaceholder(sample) {
    var bodies = ['qcBody', 'crossCheckBody', 'grainStatsBody', 'widthStatsBody'];
    bodies.forEach(function (id) {
      var el = document.getElementById(id);
      if (el) el.innerHTML = '<div class="empty-inline"><span class="spinner sm" style="vertical-align:-2px;"></span> 正在分析样本…</div>';
    });
    var tb = $('#grainTableBody');
    if (tb) tb.innerHTML = '<tr class="empty-row"><td colspan="9">正在分析，稍候显示晶粒明细…</td></tr>';
    var gc = $('#grainTableCount'); if (gc) gc.textContent = '0';
    ['grainHistBox', 'widthHistBox'].forEach(function (id) { var b = document.getElementById(id); if (b) b.classList.add('empty'); });
    var gm = $('#grainHistMeta'), wm = $('#widthHistMeta');
    if (gm) gm.textContent = '—';
    if (wm) wm.textContent = '—';
    renderLegend(null);
    updateLegendLabels((sample && sample.secondary_label) || '片层α');
  }
  function clearPanelsForNoSample() {
    var bodies = ['qcBody', 'crossCheckBody', 'grainStatsBody', 'widthStatsBody'];
    bodies.forEach(function (id) {
      var el = document.getElementById(id);
      if (el) el.innerHTML = '<div class="empty-inline">暂无样本，请先选择或导入图像。</div>';
    });
    var tb = $('#grainTableBody');
    if (tb) tb.innerHTML = '<tr class="empty-row"><td colspan="9">暂无晶粒明细。请选择样本或导入图像。</td></tr>';
    var gc = $('#grainTableCount'); if (gc) gc.textContent = '0';
    ['grainHistBox', 'widthHistBox'].forEach(function (id) { var b = document.getElementById(id); if (b) b.classList.add('empty'); });
    var gm = $('#grainHistMeta'), wm = $('#widthHistMeta');
    if (gm) gm.textContent = '—';
    if (wm) wm.textContent = '—';
    renderLegend(null);
    updateLegendLabels('片层α');
  }
  function renderSingle() {
    var res = state.current;
    var sample = activeSample();
    if (res && (!sample || !res.sample || res.sample.id !== sample.id)) {
      res = null;
    }
    if (!res) {
      renderViewerHeader(null, sample);
      updateLegendLabels((sample && sample.secondary_label) || '片层α');
      if (!sample) {
        renderKpiSkeleton();
        clearPanelsForNoSample();
        updateRefineHeader(null);
        renderViewMeta();
        return;
      }
      if (state.lastError) {
        renderSingleError(state.lastError);
        renderViewMeta();
        return;
      }
      renderKpiSkeleton();
      renderPanelsPlaceholder(sample);
      updateRefineHeader(null);
      renderViewMeta();
      return;
    }
    renderViewerHeader(res, res.sample);
    renderKpis(res);
    renderPanels(res);
    if (state.viewerApplied !== res) {
      state.viewerApplied = res;
      setViewerBadge(res);
      TMSViewer.setResult(res);
    }
    updateRefineHeader(res);
    renderViewMeta();
  }
  function renderPanels(res) {
    renderQcSide(res);
    renderCrossCheck(res);
    renderGrainStats(res);
    renderWidthStats(res);
    renderGrainTable(res);
    renderHistograms(res, state.view === 'single');
    renderLegend(res);
    updateLegendLabels(secLabelOf(res));
  }

  /* ------------------------------------------------------------ side panels */
  function flagHtml(f) {
    var lvl = (f && f.level === 'warn') ? 'warn' : 'info';
    return '<div class="flag-item ' + lvl + '"><span class="flag-ico">' + (lvl === 'warn' ? '!' : 'i') + '</span><span>' + esc(f && f.message ? f.message : '') + '</span></div>';
  }
  function renderQcSide(res) {
    var el = $('#qcBody');
    if (!el) return;
    var qc = (res.analysis && res.analysis.qc) || {};
    var st = qc.status || 'ok';
    var flags = qc.flags || [];
    var img = qc.image || {};
    var manual = res.manual || {};
    var html = '';
    html += '<div class="qc-head"><span class="qc-status ' + esc(st) + '"><span class="qc-dot"></span>' + esc(STATUS_TEXT[st] || st) + '</span><span class="qc-score"><b>' + (isNum(qc.score) ? fmtNum(qc.score, 0) : '—') + '</b>/100 质控评分</span></div>';
    html += '<div class="qc-bar ' + esc(st) + '"><i style="width:' + clamp(Number(qc.score) || 0, 0, 100) + '%"></i></div>';
    if (flags.length) html += '<div class="flag-list">' + flags.map(flagHtml).join('') + '</div>';
    else html += '<div class="empty-inline">未触发质控提示，图像质量与跨引擎一致性处于可接受范围。</div>';
    if (manual.edited) {
      html += '<div class="panel-note" style="background:#eff6ff;border:1px solid #bfdbfe;border-radius:8px;padding:6px 8px;color:#1d4ed8;margin-top:8px;">✎ 已应用人工修正：改动 ' + fmtNum(manual.edited_pixels_pct, 2) + '% 像素；特征基于修正后标签全图重算。</div>';
    }
    html += '<div class="mini-stats">' +
      '<div class="ms-item"><span class="ms-label">动态范围</span><span class="ms-value">' + fmtNum(img.dynamic_range, 0) + '</span></div>' +
      '<div class="ms-item"><span class="ms-label">饱和比例</span><span class="ms-value">' + fmtNum(img.saturation_pct, 2) + '%</span></div>' +
      '<div class="ms-item"><span class="ms-label">估计 SNR</span><span class="ms-value">' + fmtNum(img.snr, 1) + '</span></div>' +
      '<div class="ms-item"><span class="ms-label">p05 灰度</span><span class="ms-value">' + fmtNum(img.p05, 0) + '</span></div>' +
      '<div class="ms-item"><span class="ms-label">p50 灰度</span><span class="ms-value">' + fmtNum(img.p50, 0) + '</span></div>' +
      '<div class="ms-item"><span class="ms-label">p95 灰度</span><span class="ms-value">' + fmtNum(img.p95, 0) + '</span></div>' +
      '</div>';
    html += '<p class="panel-note">QC 为启发式规则评分（图像质量 + 分割合理性 + 跨引擎一致性），用于提示复核，不等同于真值验证。详见“方法质控”。</p>';
    el.innerHTML = html;
  }
  function renderCrossCheck(res) {
    var el = $('#crossCheckBody');
    if (!el) return;
    var qc = (res.analysis && res.analysis.qc) || {};
    var cc = qc.cross_check;
    var mainKey = (res.engine && res.engine.key) || (res.params && res.params.engine) || 'hybrid';
    if (!cc || !cc.engines || !Object.keys(cc.engines).length) {
      el.innerHTML = '<div class="empty-inline">未运行跨引擎交叉校验。<br>可在左侧“分析参数”开启“运行 GMM / Otsu 交叉校验”后自动重算。</div>';
      return;
    }
    var pf = res.analysis.phase_fractions || {};
    var rows = [{ key: mainKey, label: engineShort(mainKey) + '（主）', beta: pf.beta, eq: pf.equiaxed_alpha, sec: pf.secondary_alpha, dice: null, agr: null, isMain: true }];
    var order = ['hybrid', 'gmm', 'otsu'];
    Object.keys(cc.engines).sort(function (a, b) {
      var ia = order.indexOf(a), ib = order.indexOf(b);
      if (ia < 0) ia = 99; if (ib < 0) ib = 99;
      return ia - ib;
    }).forEach(function (k) {
      if (k === mainKey) return;
      var e = cc.engines[k] || {};
      rows.push({ key: k, label: engineShort(k), beta: e.beta_pct, eq: e.equiaxed_alpha_pct, sec: e.secondary_alpha_pct, dice: e.beta_dice, agr: e.overall_agreement_pct });
    });
    var delta = cc.max_delta_pp;
    var deltaEngine = cc.max_delta_engine ? engineShort(cc.max_delta_engine) : '';
    var cls = 'ok', note = '跨引擎一致性良好';
    if (isNum(delta)) {
      if (Number(delta) > 12) { cls = 'warn'; note = 'β 含量分歧较大，建议复核'; }
      else if (Number(delta) >= 6) { cls = 'review'; note = '存在中等分歧，需关注'; }
    }
    var html = '<div class="cc-delta ' + cls + '"><span>' + (cls === 'ok' ? '✓' : '!') + '</span><span>最大相含量偏差 <b>' + fmtNum(delta, 1) + ' pp</b>' + (deltaEngine ? '（' + esc(deltaEngine) + '）' : '') + ' · ' + esc(note) + '</span></div>';
    html += '<table class="cc-table"><thead><tr><th>引擎</th><th>β %</th><th>等轴α %</th><th>二次α %</th><th>Dice</th><th>一致率</th></tr></thead><tbody>';
    rows.forEach(function (r) {
      var diceCls = '';
      if (isNum(r.dice)) diceCls = Number(r.dice) >= 0.85 ? 'dice-good' : (Number(r.dice) >= 0.75 ? 'dice-mid' : 'dice-bad');
      html += '<tr' + (r.isMain ? ' class="main"' : '') + '><td>' + esc(r.label) + '</td><td>' + fmtNum(r.beta, 1) + '</td><td>' + fmtNum(r.eq, 1) + '</td><td>' + fmtNum(r.sec, 1) + '</td><td class="' + diceCls + '">' + (r.dice == null ? '—' : fmtNum(r.dice, 2)) + '</td><td>' + (r.agr == null ? '—' : fmtNum(r.agr, 1) + '%') + '</td></tr>';
    });
    html += '</tbody></table>';
    html += '<p class="panel-note">β Dice / 总体一致率衡量像素级一致性；Δpp 为 β 含量差的百分点绝对值。无人工金标准，交叉校验仅作一致性参考。</p>';
    html += '<button type="button" class="link-btn" data-goto="qc" style="margin-top:6px;">查看完整交叉校验与方法局限 →</button>';
    el.innerHTML = html;
  }
  function renderGrainStats(res) {
    var el = $('#grainStatsBody');
    if (!el) return;
    var eq = (res.analysis && res.analysis.equiaxed_alpha) || {};
    var st = eq.stats || {};
    var grains = eq.grains || [];
    if (!grains.length && !isNum(st.mean_ecd_um)) {
      el.innerHTML = '<div class="empty-inline">未识别到等轴α晶粒。可尝试降低“等轴α最小厚度”或“最小晶粒面积”，或使用人工修正补充。</div>';
      return;
    }
    var html = '';
    html += '<div class="stat-highlight"><span class="sh-k">平均 ECD</span><span class="sh-v">' + fmtNum(st.mean_ecd_um, 2) + ' <small style="font-size:10px;font-weight:500;color:var(--muted)">µm</small></span></div>';
    html += '<div class="stat-grid">';
    function row(k, v, cls) { return '<div class="stat-row' + (cls ? ' ' + cls : '') + '"><span class="stat-label">' + k + '</span><span class="stat-value">' + v + '</span></div>'; }
    html += row('中位 ECD', fmtNum(st.median_ecd_um, 2) + ' <small>µm</small>');
    html += row('标准差', fmtNum(st.std_ecd_um, 2) + ' <small>µm</small>');
    html += row('D10 / D50', fmtNum(st.d10_um, 2) + ' / ' + fmtNum(st.d50_um, 2));
    html += row('D90', fmtNum(st.d90_um, 2) + ' <small>µm</small>');
    html += row('最小 / 最大', fmtNum(st.min_ecd_um, 2) + ' / ' + fmtNum(st.max_ecd_um, 2));
    html += row('面积加权均值', fmtNum(st.area_weighted_mean_ecd_um, 2) + ' <small>µm</small>');
    html += row('变异系数 CV', fmtNum(st.cv, 2));
    html += row('平均圆度', fmtNum(st.mean_circularity, 2));
    html += row('平均长宽比', fmtNum(st.mean_aspect_ratio, 2));
    html += row('有效 / 边界 / 总', (st.count == null ? '—' : st.count) + ' / ' + (eq.border_grain_count == null ? '—' : eq.border_grain_count) + ' / ' + (eq.grain_count == null ? '—' : eq.grain_count));
    html += row('晶粒面积', fmtNum(eq.area_um2, 1) + ' <small>µm²</small>');
    html += row('ASTM G 估算', fmtNum(st.astm_g_equiv, 2));
    html += '</div>';
    html += '<p class="stat-note">ECD = 2√(A/π)，二维截面等效圆直径（非截线法）；默认剔除接触视场边界的晶粒；ASTM G 按等效圆直径估算，仅作参考。</p>';
    el.innerHTML = html;
  }
  function renderWidthStats(res) {
    var el = $('#widthStatsBody');
    if (!el) return;
    var sec = (res.analysis && res.analysis.secondary_alpha) || {};
    var w = sec.width || {};
    var secLabel = secLabelOf(res);
    if (!isNum(w.mean_um)) {
      el.innerHTML = '<div class="empty-inline">未获得' + esc(secLabel) + '骨架宽度样本。可尝试降低“最小二次α面积”或调整 β 灵敏度。</div>';
      return;
    }
    var html = '';
    html += '<div class="stat-highlight"><span class="sh-k">平均宽度</span><span class="sh-v">' + fmtNum(w.mean_um, 2) + ' <small style="font-size:10px;font-weight:500;color:var(--muted)">µm</small></span></div>';
    html += '<div class="stat-grid">';
    function row(k, v) { return '<div class="stat-row"><span class="stat-label">' + k + '</span><span class="stat-value">' + v + '</span></div>'; }
    html += row('中位宽度', fmtNum(w.median_um, 2) + ' <small>µm</small>');
    html += row('标准差', fmtNum(w.std_um, 2) + ' <small>µm</small>');
    html += row('P10 / P25', fmtNum(w.p10_um, 2) + ' / ' + fmtNum(w.p25_um, 2));
    html += row('P75 / P90', fmtNum(w.p75_um, 2) + ' / ' + fmtNum(w.p90_um, 2));
    html += row('IQR', fmtNum(w.iqr_um, 2) + ' <small>µm</small>');
    html += row('变异系数 CV', fmtNum(w.cv, 2));
    html += row('骨架样本 n', w.n == null ? '—' : w.n);
    html += row('连通域数', sec.component_count == null ? '—' : sec.component_count);
    html += row('平均长度', fmtNum(sec.mean_length_um, 2) + ' <small>µm</small>');
    html += row('骨架总长', fmtNum(sec.total_skeleton_length_um, 1) + ' <small>µm</small>');
    html += row('面积', fmtNum(sec.area_um2, 1) + ' <small>µm²</small>');
    html += row('二次α占比', fmtNum(res.analysis.phase_fractions.secondary_alpha, 2) + ' <small>%</small>');
    html += '</div>';
    html += '<p class="stat-note">宽度 = ' + esc(secLabel) + '掩膜骨架处 2×距离变换局部厚度；宽度样本按骨架像素计，未做 3D 体视学修正。</p>';
    el.innerHTML = html;
  }

  /* ------------------------------------------------------------ grain table */
  function grainSortValue(g, key) {
    if (key === 'border') return g.border ? 1 : 0;
    if (key === 'id') return Number(g.id) || 0;
    var v = g[key];
    return isNum(v) ? Number(v) : -Infinity;
  }
  function renderGrainTable(res) {
    var eq = (res.analysis && res.analysis.equiaxed_alpha) || {};
    var grains = eq.grains || [];
    var tbody = $('#grainTableBody');
    var countEl = $('#grainTableCount');
    if (!tbody) return;
    var ths = $$('#grainTable th.sortable');
    ths.forEach(function (th) {
      th.classList.remove('sort-asc', 'sort-desc');
      if (th.getAttribute('data-sort') === state.grainSort.key) th.classList.add(state.grainSort.dir === 'asc' ? 'sort-asc' : 'sort-desc');
    });
    var list = grains.slice();
    if (state.grainOnlyValid) list = list.filter(function (g) { return !g.border; });
    var key = state.grainSort.key, dir = state.grainSort.dir === 'asc' ? 1 : -1;
    list.sort(function (a, b) {
      var va = grainSortValue(a, key), vb = grainSortValue(b, key);
      if (va < vb) return -1 * dir;
      if (va > vb) return 1 * dir;
      return (Number(a.id) || 0) - (Number(b.id) || 0);
    });
    if (countEl) countEl.textContent = String(list.length);
    if (!list.length) {
      tbody.innerHTML = '<tr class="empty-row"><td colspan="9">' + (grains.length ? '当前筛选下没有晶粒（已勾选“仅有效晶粒”）。' : '未识别到等轴α晶粒。可尝试降低“等轴α最小厚度”或“最小晶粒面积”，或使用人工修正补充。') + '</td></tr>';
      return;
    }
    tbody.innerHTML = list.map(function (g) {
      var border = !!g.border;
      return '<tr class="' + (border ? 'is-border' : '') + '">' +
        '<td><b>#' + esc(g.id) + '</b></td>' +
        '<td class="num">' + fmtNum(g.area_um2, 1) + '</td>' +
        '<td class="num">' + fmtNum(g.ecd_um, 2) + '</td>' +
        '<td class="num">' + fmtNum(g.major_um, 2) + '</td>' +
        '<td class="num">' + fmtNum(g.minor_um, 2) + '</td>' +
        '<td class="num">' + fmtNum(g.aspect_ratio, 2) + '</td>' +
        '<td class="num">' + fmtNum(g.circularity, 2) + '</td>' +
        '<td class="num">' + fmtNum(g.cx_um, 1) + ', ' + fmtNum(g.cy_um, 1) + '</td>' +
        '<td>' + (border ? '<span class="tag-border">边界</span>' : '<span class="tag-valid">有效</span>') + '</td>' +
        '</tr>';
    }).join('');
  }

  /* ------------------------------------------------------------ histograms */
  function renderHistograms(res, doCharts) {
    var hist = (res.analysis && res.analysis.histograms) || {};
    var gh = hist.grain_ecd || {}, wh = hist.secondary_width || {};
    var st = (res.analysis.equiaxed_alpha && res.analysis.equiaxed_alpha.stats) || {};
    var w = (res.analysis.secondary_alpha && res.analysis.secondary_alpha.width) || {};
    var gm = $('#grainHistMeta'), wm = $('#widthHistMeta');
    if (gm) gm.textContent = (gh.counts && gh.counts.length ? (st.count == null ? '—' : st.count) + ' 晶粒' : '无数据') + ' · 均值 ' + fmtNum(st.mean_ecd_um, 2) + ' µm';
    if (wm) wm.textContent = (wh.counts && wh.counts.length ? (w.n == null ? '—' : w.n) + ' 样本' : '无数据') + ' · 均值 ' + fmtNum(w.mean_um, 2) + ' µm';
    var gbox = $('#grainHistBox'), wbox = $('#widthHistBox');
    var gOk = !!(gh.edges_um && gh.edges_um.length > 1 && gh.counts && gh.counts.length);
    var wOk = !!(wh.edges_um && wh.edges_um.length > 1 && wh.counts && wh.counts.length);
    if (gbox) gbox.classList.toggle('empty', !gOk);
    if (wbox) wbox.classList.toggle('empty', !wOk);
    if (!doCharts) return;
    if (gOk) {
      CH.histogram($('#chartGrainHist'), {
        edges: gh.edges_um, counts: gh.counts, mean: st.mean_ecd_um, color: PHASE.eq,
        xName: 'ECD (µm)', digits: 1, unit: 'µm', name: 'grain_size_hist', seriesName: '晶粒数',
        countLabel: '晶粒数', countUnit: '个晶粒', rangeLabel: 'ECD', meanLabel: '均值 ' + fmtNum(st.mean_ecd_um, 2) + ' µm',
        note: '仅有效晶粒（剔除边界）；共 ' + (st.count == null ? '—' : st.count) + ' 个；均值 ' + fmtNum(st.mean_ecd_um, 2) + ' µm，中位 ' + fmtNum(st.median_ecd_um, 2) + ' µm'
      });
    }
    if (wOk) {
      CH.histogram($('#chartWidthHist'), {
        edges: wh.edges_um, counts: wh.counts, mean: w.mean_um, color: PHASE.sec,
        xName: '宽度 (µm)', digits: 2, unit: 'µm', name: 'secondary_width_hist', seriesName: '骨架样本',
        countLabel: '骨架样本', countUnit: '个', rangeLabel: '宽度', meanLabel: '均值 ' + fmtNum(w.mean_um, 2) + ' µm',
        note: '骨架处 2×距离变换局部厚度；共 ' + (w.n == null ? '—' : w.n) + ' 个样本；均值 ' + fmtNum(w.mean_um, 2) + ' µm，中位 ' + fmtNum(w.median_um, 2) + ' µm'
      });
    }
  }

  /* ============================================================ BATCH VIEW */
  function renderBatchCharts() {
    if (state.view !== 'batch') return;
    var items = (state.batch && state.batch.items) || [];
    var stats = state.batch && state.batch.stats;
    var pBox = $('#phaseBarBox'), sBox = $('#scatterBox'), eBox = $('#stageEvoBox');
    var pm = $('#phaseBarMeta'), sm = $('#scatterMeta');
    if (pm) pm.textContent = items.length ? 'n=' + items.length : '—';
    if (sm) sm.textContent = items.length ? 'n=' + items.length : '—';
    if (pBox) {
      var ok = items.length > 0;
      pBox.classList.toggle('empty', !ok);
      if (ok) CH.phaseStacked($('#chartPhaseBar'), items, { secondaryLabel: '片层/网篮α' });
      if (pBox.classList.contains('empty') && pBox.querySelector('.chart-empty')) pBox.querySelector('.chart-empty').textContent = '暂无样本数据';
    }
    if (sBox) {
      var ok2 = items.length > 0;
      sBox.classList.toggle('empty', !ok2);
      if (ok2) {
        var res = CH.ecdWidthScatter($('#chartScatter'), items, { tissueOrder: tissueOrder(), stageOrder: stageOrder(), tissueTypes: tissueList() });
        if (res === false) sBox.classList.add('empty');
      }
    }
    if (eBox) {
      var metric = CORE_MAP[state.stageMetric] || CORE_METRICS[0];
      var ok3 = !!(stats && stats.stage_trends && stats.stage_trends.length);
      eBox.classList.toggle('empty', !ok3);
      if (ok3) CH.stageEvolution($('#chartStageEvo'), stats, metric, { stageOrder: stageOrder(), tissueTypes: tissueList() });
    }
    $$('#stageMetricTabs button').forEach(function (b) { b.classList.toggle('active', b.getAttribute('data-metric') === state.stageMetric); });
  }
  function renderBatchView() {
    renderFilters();
    var samples = orderedSamples();
    var sel = selectedSet();
    var eff = effectiveSet();
    var batch = state.batch || {};
    var loading = !!batch.loading;
    var errList = (batch.errors || []).filter(function (e) { return e && e.sample_id !== '__stats__'; });
    var errText = batch.error || (errList.length ? '部分样本分析失败：' + errList.map(function (e) { return (sampleById(e.sample_id) ? sampleLabel(sampleById(e.sample_id)) : e.sample_id) + '（' + e.message + '）'; }).join('；') : '');
    var lEl = $('#batchLoading'), eEl = $('#batchError'), eTxt = $('#batchErrorText');
    if (lEl) lEl.classList.toggle('hidden', !(loading && samples.length > 0));
    if (eEl) { eEl.classList.toggle('hidden', !errText); if (eTxt) eTxt.textContent = errText; }
    var tbody = $('#batchTableBody');
    var meta = $('#batchTableMeta');
    if (meta) meta.textContent = samples.length ? ('共 ' + samples.length + ' 样本 · 纳入统计 ' + eff.size + ' · 已勾选 ' + sel.size + (loading ? ' · 批量分析中…' : '')) : '—';
    var emptyEl = $('#batchEmpty');
    if (!samples.length) {
      if (tbody) tbody.innerHTML = '';
      if (emptyEl) {
        emptyEl.classList.remove('hidden');
        emptyEl.querySelector('.es-title').textContent = state.source === 'uploads' ? '上传图像为空' : '暂无样本';
        emptyEl.querySelector('.es-sub').textContent = state.source === 'uploads' ? '请点击右上角“导入图像”上传 SEM 图像；上传后将自动切换并分析。' : '当前数据源暂无样本。';
      }
      if ($('#batchTableWrap')) $('#batchTableWrap').classList.add('hidden');
      renderBatchChartsEmpty();
      return;
    }
    if (emptyEl) emptyEl.classList.add('hidden');
    if ($('#batchTableWrap')) $('#batchTableWrap').classList.remove('hidden');
    var pending = loading || state.analyzing;
    var html = '';
    samples.forEach(function (s) {
      var r = resultOf(s.id);
      var isSel = sel.has(s.id);
      var inEff = eff.has(s.id);
      var isActive = activeId() === s.id;
      var tm = tissueMeta(s.tissue_type);
      var sm = stageMeta(s.stage);
      var pf = r ? (r.analysis.phase_fractions || {}) : null;
      var eqS = r ? ((r.analysis.equiaxed_alpha && r.analysis.equiaxed_alpha.stats) || {}) : {};
      var wS = r ? ((r.analysis.secondary_alpha && r.analysis.secondary_alpha.width) || {}) : {};
      var gc = r ? ((r.analysis.equiaxed_alpha && r.analysis.equiaxed_alpha.grain_count) != null ? r.analysis.equiaxed_alpha.grain_count : '—') : '—';
      function cell(v, d, unit) { return r && isNum(v) ? '<span class="bt-num">' + fmtNum(v, d) + '</span>' : '<span class="bt-dim">' + (pending && !r ? '…' : '—') + '</span>'; }
      html += '<tr class="' + (inEff ? '' : 'is-excluded') + (isActive ? ' is-active' : '') + '" data-row-id="' + esc(s.id) + '">' +
        '<td class="col-check"><input type="checkbox" data-batch-check="' + esc(s.id) + '"' + (isSel ? ' checked' : '') + ' aria-label="选择 ' + esc(s.name || s.id) + '"></td>' +
        '<td><div class="bt-sample"><span class="sn">' + esc(sampleShort(s)) + '</span><span class="bt-sub">' + esc(s.id) + '</span>' + (inEff ? '' : '<span class="excl-tag">筛选外</span>') + '</div></td>' +
        '<td>' + tissueTagHtml(s.tissue_type, tm.short) + '</td>' +
        '<td><span class="stage-chip" style="--stage-color:' + esc(sm.color || '#64748b') + '">' + esc(sm.label || s.stage || '—') + '</span></td>' +
        '<td class="num">' + cell(pf && pf.equiaxed_alpha, 1) + '</td>' +
        '<td class="num">' + cell(eqS.mean_ecd_um, 2) + '</td>' +
        '<td class="num">' + cell(pf && pf.secondary_alpha, 1) + '</td>' +
        '<td class="num">' + cell(wS.mean_um, 2) + '</td>' +
        '<td class="num">' + cell(pf && pf.beta, 1) + '</td>' +
        '<td class="num">' + (r ? '<span class="bt-num">' + esc(gc) + '</span>' : '<span class="bt-dim">' + (pending ? '…' : '—') + '</span>') + '</td>' +
        '<td>' + qcBadgeHtml(s.id, pending) + '</td>' +
        '<td class="col-op"><button type="button" class="row-btn" data-locate="' + esc(s.id) + '">定位 →</button></td>' +
        '</tr>';
    });
    if (tbody) tbody.innerHTML = html;
    var all = $('#batchCheckAll');
    if (all) {
      all.checked = samples.length > 0 && samples.every(function (s) { return sel.has(s.id); });
      all.indeterminate = samples.some(function (s) { return sel.has(s.id); }) && !all.checked;
    }
    renderBatchCharts();
  }
  function renderBatchChartsEmpty() {
    if (state.view !== 'batch') {
      // chart boxes are static; just ensure empty state flags
    }
    var items = (state.batch && state.batch.items) || [];
    if (items.length) { renderBatchCharts(); return; }
    ['phaseBarBox', 'scatterBox', 'stageEvoBox'].forEach(function (id) {
      var b = document.getElementById(id);
      if (b) {
        b.classList.add('empty');
        var e = b.querySelector('.chart-empty');
        if (e) e.textContent = state.source === 'uploads' ? '上传图像并分析后显示图表' : '暂无样本数据';
      }
    });
    var pm = $('#phaseBarMeta'), sm = $('#scatterMeta');
    if (pm) pm.textContent = '—';
    if (sm) sm.textContent = '—';
    $$('#stageMetricTabs button').forEach(function (b) { b.classList.toggle('active', b.getAttribute('data-metric') === state.stageMetric); });
  }
  function locateSample(id) {
    selectSample(id);
    if (state.view !== 'single') switchView('single');
    else window.scrollTo({ top: 0, behavior: 'auto' });
  }

  /* ============================================================ STATS VIEW */
  function renderStatsCharts() {
    if (state.view !== 'stats') return;
    var stats = state.batch && state.batch.stats;
    var data = state.compareData || [];
    data.forEach(function (cfg) {
      var dom = document.getElementById('compareChart_' + cfg.metric.key);
      if (!dom) return;
      var box = dom.closest('.chart-box');
      var has = (cfg.el.points && cfg.el.points.length) || (cfg.eb.points && cfg.eb.points.length);
      if (box) box.classList.toggle('empty', !has);
      if (has) CH.groupCompare(dom, cfg);
    });
    var corrBox = $('#corrBox');
    var corr = stats && stats.correlations;
    var hasCorr = !!(corr && corr.metrics && corr.metrics.length && corr.spearman && corr.spearman.length);
    if (corrBox) corrBox.classList.toggle('empty', !hasCorr);
    if (hasCorr) CH.corrHeatmap($('#chartCorr'), stats, state.corrMode, { shortLabels: SHORT_LABELS });
    renderCorrInsights(stats);
  }
  function renderGroupCards(stats) {
    var el = $('#groupCards');
    if (!el) return;
    var groups = (stats && stats.groups) || [];
    if (!groups.length) { el.innerHTML = '<div class="empty-inline">暂无可分组统计的样本。</div>'; return; }
    var order = tissueOrder();
    groups = groups.slice().sort(function (a, b) {
      var ia = order.indexOf(a.key), ib = order.indexOf(b.key);
      if (ia < 0) ia = 99; if (ib < 0) ib = 99;
      return ia - ib;
    });
    var html = '';
    groups.forEach(function (g) {
      var tm = tissueMeta(g.key);
      var color = tm.color || '#64748b';
      var metrics = g.metrics || {};
      html += '<div class="group-card" style="--gc:' + esc(color) + '"><div class="group-card-head"><span class="group-dot" style="background:' + esc(color) + '"></span><span class="group-title">' + esc(g.label || tm.label) + ' · ' + esc(tm.short || '') + '</span><span class="group-n">n = ' + esc(g.n == null ? '—' : g.n) + ' 张</span></div><div class="group-metrics"><div class="gm-row gm-head"><span>指标</span><span>均值 ± SD</span><span>中位 [IQR]</span></div>';
      CORE_METRICS.forEach(function (m) {
        var mm = metrics[m.key] || {};
        var meanTxt = isNum(mm.mean) ? fmtNum(mm.mean, m.digits) + ' ± ' + (isNum(mm.std) ? fmtNum(mm.std, m.digits) : '—') : '—';
        var medTxt = isNum(mm.median) ? fmtNum(mm.median, m.digits) + (isNum(mm.iqr) ? ' [' + fmtNum(mm.iqr, m.digits) + ']' : '') : '—';
        html += '<div class="gm-row"><span class="gm-label">' + esc(m.label) + ' <span style="color:#94a3b8">(' + esc(m.unit) + ')</span></span><span class="gm-value">' + esc(meanTxt) + '</span><span class="gm-sub">' + esc(medTxt) + '</span></div>';
      });
      html += '</div></div>';
    });
    el.innerHTML = html;
  }
  function renderCompareGrid(stats, items) {
    var grid = $('#compareGrid');
    if (!grid) return;
    CH.disposeWithin(grid);
    var groupMap = {};
    ((stats && stats.groups) || []).forEach(function (g) { groupMap[g.key] = g; });
    var pts = { el: {}, eb: {} };
    (items || []).forEach(function (r) {
      var tt = r.sample.tissue_type;
      // 组间对比图固定为 EL vs EB；自定义组织类型样本不进入对比图（仍参与分组卡片/趋势/相关性）。
      if (tt !== 'equiaxed_lamellar' && tt !== 'equiaxed_basketweave') return;
      var bucket = tt === 'equiaxed_basketweave' ? pts.eb : pts.el;
      CORE_METRICS.forEach(function (m) {
        var v = metricValue(r, m.key);
        if (!isNum(v)) return;
        if (!bucket[m.key]) bucket[m.key] = [];
        bucket[m.key].push({ id: r.sample.id, name: r.sample.name || r.sample.id, short: sampleShort(r.sample), value: Number(v) });
      });
    });
    state.compareData = [];
    var html = '';
    CORE_METRICS.forEach(function (m) {
      var gEl = groupMap['equiaxed_lamellar'] || {}, gEb = groupMap['equiaxed_basketweave'] || {};
      var me = (gEl.metrics || {})[m.key] || {};
      var mb = (gEb.metrics || {})[m.key] || {};
      var elPts = pts.el[m.key] || [], ebPts = pts.eb[m.key] || [];
      var elMean = isNum(me.mean) ? Number(me.mean) : (elPts.length ? avg(elPts.map(function (p) { return p.value; })) : null);
      var ebMean = isNum(mb.mean) ? Number(mb.mean) : (ebPts.length ? avg(ebPts.map(function (p) { return p.value; })) : null);
      var elSd = isNum(me.std) ? Number(me.std) : (elPts.length > 1 ? std(elPts.map(function (p) { return p.value; })) : 0);
      var ebSd = isNum(mb.std) ? Number(mb.std) : (ebPts.length > 1 ? std(ebPts.map(function (p) { return p.value; })) : 0);
      var cfg = {
        metric: { key: m.key, label: m.label, unit: m.unit },
        el: { label: '等轴+片层 EL', color: '#d97706', mean: elMean, sd: elSd, n: elPts.length, points: elPts },
        eb: { label: '等轴+网篮 EB', color: '#2563eb', mean: ebMean, sd: ebSd, n: ebPts.length, points: ebPts },
        digits: m.unit === '%' ? 1 : 2
      };
      state.compareData.push(cfg);
      var has = elPts.length || ebPts.length;
      html += '<div class="compare-cell"><div class="compare-head"><span class="compare-title">' + esc(m.label) + ' <span style="color:#94a3b8;font-weight:500">(' + esc(m.unit) + ')</span></span><span class="compare-n">EL ' + elPts.length + ' · EB ' + ebPts.length + '</span></div><div class="chart-box' + (has ? '' : ' empty') + '" id="compareBox_' + m.key + '"><div class="chart" id="compareChart_' + m.key + '"></div><div class="chart-empty">当前筛选下无足够数据</div></div></div>';
    });
    grid.innerHTML = html;
  }
  function renderTestsTable(stats) {
    var tb = $('#testsTableBody');
    if (!tb) return;
    var comps = (stats && stats.comparisons) || [];
    var hasGroupSamples = comps.some(function (c) { return (Number(c.n_a) || 0) > 0 || (Number(c.n_b) || 0) > 0; });
    if (!comps.length || !hasGroupSamples) {
      tb.innerHTML = '<tr class="empty-row"><td colspan="8">当前筛选下没有 EL 或 EB 样本：组间检验固定比较等轴+片层（EL）与等轴+网篮（EB），不包含自定义组织类型；自定义分组请查看上方分组卡片与阶段趋势。</td></tr>';
      return;
    }
    var groups = {};
    ((stats && stats.groups) || []).forEach(function (g) { groups[g.key] = g; });
    var html = '';
    comps.forEach(function (c) {
      var key = c.metric;
      var unit = c.unit || metricUnit(key);
      var label = c.label || metricLabel(key);
      var digits = unit === '%' ? 1 : 2;
      var ga = groups[c.group_a] || {}, gb = groups[c.group_b] || {};
      var ma = (ga.metrics || {})[key] || {}, mb = (gb.metrics || {})[key] || {};
      var meanA = isNum(c.mean_a) ? Number(c.mean_a) : (isNum(ma.mean) ? Number(ma.mean) : null);
      var meanB = isNum(c.mean_b) ? Number(c.mean_b) : (isNum(mb.mean) ? Number(mb.mean) : null);
      var sdA = isNum(ma.std) ? Number(ma.std) : null, sdB = isNum(mb.std) ? Number(mb.std) : null;
      var nA = c.n_a != null ? c.n_a : (ma.n != null ? ma.n : '—');
      var nB = c.n_b != null ? c.n_b : (mb.n != null ? mb.n : '—');
      var diff = isNum(c.diff_a_minus_b) ? Number(c.diff_a_minus_b) : (isNum(meanA) && isNum(meanB) ? meanA - meanB : null);
      var pMW = c.p_mannwhitney != null ? c.p_mannwhitney : null;
      var pW = c.p_welch != null ? c.p_welch : null;
      var delta = c.cliffs_delta != null ? c.cliffs_delta : null;
      var eff = c.effect || '';
      var effCls = 'negligible';
      if (eff.indexOf('大') >= 0) effCls = 'large';
      else if (eff.indexOf('中') >= 0) effCls = 'medium';
      else if (eff.indexOf('小') >= 0) effCls = 'small';
      else if (eff.indexOf('可忽略') >= 0) effCls = 'negligible';
      else if (isNum(delta)) {
        var ad = Math.abs(Number(delta));
        effCls = ad < 0.147 ? 'negligible' : (ad < 0.33 ? 'small' : (ad < 0.474 ? 'medium' : 'large'));
      }
      var effTxt = eff || ({ negligible: '可忽略', small: '小', medium: '中等', large: '大' }[effCls] || '—');
      function pCell(p) {
        if (p == null || !isNum(p)) return '<span class="p-na">—</span>';
        var n = Number(p);
        var cls = n < 0.05 ? 'p-sig' : '';
        return '<span class="' + cls + '" title="' + (n < 0.05 ? 'p<0.05（探索性）' : '') + '">' + fmtP(n) + '</span>';
      }
      var deltaCls = isNum(delta) ? (Number(delta) > 0 ? 'delta-pos' : (Number(delta) < 0 ? 'delta-neg' : '')) : '';
      html += '<tr>' +
        '<td>' + esc(label) + '<span class="t-unit">(' + esc(unit) + ')</span></td>' +
        '<td class="num">' + (isNum(meanA) ? '<b>' + fmtNum(meanA, digits) + '</b> ± ' + (sdA == null ? '—' : fmtNum(sdA, digits)) : '—') + ' <span class="t-group">(n=' + esc(nA) + ')</span></td>' +
        '<td class="num">' + (isNum(meanB) ? '<b>' + fmtNum(meanB, digits) + '</b> ± ' + (sdB == null ? '—' : fmtNum(sdB, digits)) : '—') + ' <span class="t-group">(n=' + esc(nB) + ')</span></td>' +
        '<td class="num"><span class="delta-badge ' + deltaCls + '">' + (isNum(diff) ? fmtSigned(diff, digits) : '—') + '</span></td>' +
        '<td class="num">' + pCell(pMW) + '</td>' +
        '<td class="num">' + pCell(pW) + '</td>' +
        '<td class="num"><span class="' + deltaCls + '">' + (isNum(delta) ? fmtSigned(delta, 2) : '—') + '</span></td>' +
        '<td><span class="effect-badge effect-' + effCls + '" title="Cliff\'s δ 效应量：|δ|<0.147 可忽略，<0.33 小，<0.474 中等，其余大">' + esc(effTxt) + '</span></td>' +
        '</tr>';
    });
    tb.innerHTML = html;
  }
  function renderStageTrends(stats) {
    var wrap = $('#stageTrendsWrap');
    if (!wrap) return;
    var trends = (stats && stats.stage_trends) || [];
    if (!trends.length) {
      wrap.innerHTML = '<div class="empty-inline">暂无阶段趋势数据（需要至少一个阶段内存在样本）。</div>';
      var pw0 = $('#pairedWrap'); if (pw0) pw0.innerHTML = '';
      return;
    }
    var order = tissueOrder();
    trends = trends.slice().sort(function (a, b) {
      var ia = order.indexOf(a.tissue_type), ib = order.indexOf(b.tissue_type);
      if (ia < 0) ia = 99; if (ib < 0) ib = 99;
      return ia - ib;
    });
    var html = '';
    trends.forEach(function (tr) {
      var tm = tissueMeta(tr.tissue_type);
      var color = tm.color || '#64748b';
      html += '<div class="trend-card"><div class="trend-card-head"><span class="group-dot" style="background:' + esc(color) + '"></span><span>' + esc(tr.label || tm.label) + '</span><span class="tn">n = ' + (tr.stages || []).reduce(function (s, x) { return s + (Number(x.n) || 0); }, 0) + ' 张</span></div><div class="trend-scroll"><table class="trend-table"><thead><tr><th>阶段</th><th>n</th><th>等轴α%</th><th>等轴尺寸 µm</th><th>二次α%</th><th>二次宽度 µm</th><th>β%</th></tr></thead><tbody>';
      (tr.stages || []).forEach(function (st) {
        var sm = stageMeta(st.stage);
        html += '<tr><td><span class="stage-chip" style="--stage-color:' + esc(sm.color || '#64748b') + '">' + esc(sm.label || st.stage) + '</span></td><td class="tn-col">' + (st.n == null ? '—' : st.n) + '</td>';
        CORE_METRICS.forEach(function (m) {
          var mm = (st.metrics || {})[m.key] || {};
          if (isNum(mm.mean)) {
            html += '<td><span class="val">' + fmtNum(mm.mean, m.digits) + '</span><span class="tsd">± ' + (isNum(mm.std) ? fmtNum(mm.std, m.digits) : '—') + '</span></td>';
          } else html += '<td>—</td>';
        });
        html += '</tr>';
      });
      html += '</tbody></table></div></div>';
    });
    wrap.innerHTML = html;

    // paired changes (core metrics)
    var pairs = [];
    trends.forEach(function (tr) {
      (tr.paired_changes || []).forEach(function (pc) {
        if (!CORE_MAP[pc.metric]) return;
        pairs.push({ tissue: tr.tissue_type, tissueLabel: tr.label || tmLabelSafe(tr.tissue_type), pc: pc });
      });
    });
    var pw = $('#pairedWrap');
    if (!pw) return;
    if (!pairs.length) { pw.innerHTML = ''; return; }
    var ph = '<div class="paired-title">同场次相邻阶段配对变化 <span class="pt-tag">仅描述性 · 每对为同一 field 的场次内变化</span></div><div class="paired-list"><div class="paired-row paired-head"><span>组织</span><span>指标</span><span>阶段变化</span><span style="text-align:right">n 对</span><span>平均 Δ · 场次明细</span></div>';
    pairs.forEach(function (item) {
      var tm = tissueMeta(item.tissue);
      var m = CORE_MAP[item.pc.metric];
      var pc = item.pc;
      var unit = m.unit;
      var d = isNum(pc.mean_delta) ? Number(pc.mean_delta) : null;
      var cls = d == null ? '' : (d > 0 ? 'pos' : (d < 0 ? 'neg' : ''));
      var pairTxt = (pc.pairs || []).map(function (p) {
        var pv = isNum(p.delta) ? Number(p.delta) : null;
        return (p.field || '—') + ' ' + (pv == null ? '—' : fmtSigned(pv, 2));
      }).join(' · ');
      var deltaTxt = d == null ? '—' : fmtSigned(d, 2) + (unit === '%' ? ' pp' : ' µm');
      ph += '<div class="paired-row"><span class="paired-tissue"><i style="background:' + esc(tm.color || '#64748b') + '"></i>' + esc(tm.short || '') + '</span><span class="paired-metric">' + esc(m.short || m.label) + '</span><span class="paired-stage">' + esc(pc.from || '—') + ' → ' + esc(pc.to || '—') + '</span><span class="paired-n">' + (pc.n_pairs == null ? '—' : pc.n_pairs) + '</span><span class="paired-pairs" title="' + esc(pairTxt) + '"><span class="paired-delta ' + cls + '">' + esc(deltaTxt) + '</span> · ' + esc(pairTxt || '—') + '</span></div>';
    });
    ph += '</div>';
    pw.innerHTML = ph;
  }
  function tmLabelSafe(key) { return tissueMeta(key).label || key; }
  function renderCorrInsights(stats) {
    var el = $('#corrInsights');
    if (!el) return;
    var corr = stats && stats.correlations;
    if (!corr || !corr.metrics || !corr.metrics.length) {
      el.innerHTML = '<div class="ci-title">相关性要点</div><div class="empty-inline">样本不足，暂无法计算相关性（至少需要 3 个样本）。</div>';
      return;
    }
    var metrics = corr.metrics;
    var mat = state.corrMode === 'pearson' ? corr.pearson : corr.spearman;
    var pmat = corr.p_spearman || [];
    if (!mat || !mat.length) { el.innerHTML = '<div class="ci-title">相关性要点</div><div class="empty-inline">当前模式无可用相关矩阵。</div>'; return; }
    var pairs = [];
    for (var i = 0; i < metrics.length; i++) {
      for (var j = i + 1; j < metrics.length; j++) {
        var v = mat[i] && mat[i][j];
        if (!isNum(v)) continue;
        pairs.push({ i: i, j: j, r: Number(v), p: pmat[i] && pmat[i][j] });
      }
    }
    pairs.sort(function (a, b) { return Math.abs(b.r) - Math.abs(a.r); });
    var top = pairs.slice(0, 6);
    var labelOf = function (m) { return SHORT_LABELS[m.key] || m.label || m.key; };
    var html = '<div class="ci-title">相关性要点 <span style="font-weight:500;color:var(--muted);font-size:9.5px;">' + (state.corrMode === 'pearson' ? 'Pearson' : 'Spearman') + ' · 按 |r| 排序</span></div>';
    if (!top.length) html += '<div class="empty-inline">样本量不足，无有效相关对。</div>';
    top.forEach(function (p) {
      var a = metrics[p.i], b = metrics[p.j];
      var strong = Math.abs(p.r) >= 0.7 ? '强' : (Math.abs(p.r) >= 0.4 ? '中等' : (Math.abs(p.r) >= 0.2 ? '弱' : '极弱'));
      var dir = p.r > 0 ? '正相关' : (p.r < 0 ? '负相关' : '无相关');
      html += '<div class="ci-item"><div class="ci-top"><span class="ci-pair">' + esc(labelOf(a)) + ' × ' + esc(labelOf(b)) + '</span><span class="ci-r ' + (p.r >= 0 ? 'pos' : 'neg') + '">r = ' + fmtSigned(p.r, 2) + '</span></div><div class="ci-meta">' + strong + dir + (isNum(p.p) ? ' · Spearman p = ' + fmtP(p.p) : '') + '</div></div>';
    });
    html += '<div class="ci-note">α总量 = 等轴α + 二次α，与两项含量存在结构性相关；n = ' + (stats.n_samples == null ? '—' : stats.n_samples) + '，小样本相关系数仅作探索性线索。</div>';
    el.innerHTML = html;
  }
  function renderStatsView() {
    renderFilters();
    var samples = samplesOf();
    var ids = effectiveIds();
    var batch = state.batch || {};
    var stats = batch.stats;
    var items = batch.items || [];
    var loading = !!batch.loading;
    var errText = batch.error || ((batch.errors || []).filter(function (e) { return e && e.sample_id !== '__stats__'; }).length ? '部分样本分析失败，统计仅基于成功样本。' : '');
    var lEl = $('#statsLoading'), eEl = $('#statsError'), eTxt = $('#statsErrorText');
    if (lEl) lEl.classList.toggle('hidden', !(loading && ids.length > 0));
    if (eEl) { eEl.classList.toggle('hidden', !errText); if (eTxt) eTxt.textContent = errText; }
    var emptyEl = $('#statsEmpty'), contentEl = $('#statsContent');
    function setEmpty(show, title, sub) {
      if (emptyEl) {
        emptyEl.classList.toggle('hidden', !show);
        if (show) {
          emptyEl.querySelector('.es-title').textContent = title;
          emptyEl.querySelector('.es-sub').textContent = sub;
        }
      }
      if (contentEl) contentEl.classList.toggle('hidden', show);
    }
    if (!samples.length) {
      setEmpty(true, state.source === 'uploads' ? '上传图像为空' : '暂无样本', state.source === 'uploads' ? '请点击右上角“导入图像”上传 SEM 图像。' : '当前数据源暂无样本。');
      return;
    }
    if (!ids.length) {
      setEmpty(true, '当前筛选下没有可统计的样本', '请调整阶段/组织类型筛选，或在左侧勾选更多样本。');
      return;
    }
    if (!stats || !items.length) {
      if (loading) { setEmpty(false); return; }
      if (errText) { setEmpty(true, '统计分析失败', errText); return; }
      setEmpty(true, '暂无可统计数据', '正在等待批量分析结果，请稍候或检查样本选择。');
      return;
    }
    setEmpty(false);
    var nEl = $('#statsN'); if (nEl) nEl.textContent = String(stats.n_samples == null ? items.length : stats.n_samples);
    renderGroupCards(stats);
    renderCompareGrid(stats, items);
    renderTestsTable(stats);
    renderStageTrends(stats);
    renderCorrInsights(stats);
    if (state.view === 'stats') renderStatsCharts();
  }

  /* ============================================================ QC VIEW */
  function buildEngineRows(res) {
    var cc = (res.analysis && res.analysis.qc && res.analysis.qc.cross_check) || {};
    var pf = (res.analysis && res.analysis.phase_fractions) || {};
    var mainKey = (res.engine && res.engine.key) || (res.params && res.params.engine) || 'hybrid';
    var rows = [{ key: mainKey, label: engineShort(mainKey) + '（主）', color: engineColor(mainKey), beta: pf.beta, eq: pf.equiaxed_alpha, sec: pf.secondary_alpha, dice: null, agreement: null, isMain: true }];
    var order = ['hybrid', 'gmm', 'otsu'];
    Object.keys(cc.engines || {}).sort(function (a, b) {
      var ia = order.indexOf(a), ib = order.indexOf(b);
      if (ia < 0) ia = 99; if (ib < 0) ib = 99;
      return ia - ib;
    }).forEach(function (k) {
      if (k === mainKey) return;
      var e = cc.engines[k] || {};
      rows.push({ key: k, label: engineShort(k), color: engineColor(k), beta: e.beta_pct, eq: e.equiaxed_alpha_pct, sec: e.secondary_alpha_pct, dice: e.beta_dice, agreement: e.overall_agreement_pct });
    });
    return rows;
  }
  function renderQcOverview(res) {
    var qc = (res.analysis && res.analysis.qc) || {};
    var st = qc.status || 'ok';
    var score = isNum(qc.score) ? Number(qc.score) : 0;
    var ringColor = st === 'ok' ? '#10b981' : (st === 'warn' ? '#ef4444' : '#f59e0b');
    var r = 37, circ = 2 * Math.PI * r;
    var off = circ * (1 - clamp(score, 0, 100) / 100);
    var desc = st === 'ok' ? '未触发警告级质控标志；图像动态范围、晶粒数量与跨引擎一致性处于可接受范围。' : (st === 'review' ? '存在提示级质控标志，建议结合原图与交叉校验结果复核分割质量。' : '存在警告级质控标志，当前结果建议人工复核、调参或人工修正后再用于统计。');
    var h = '';
    h += '<div class="score-ring"><svg viewBox="0 0 88 88"><circle cx="44" cy="44" r="' + r + '" fill="none" stroke="#eef2f7" stroke-width="8"></circle><circle cx="44" cy="44" r="' + r + '" fill="none" stroke="' + ringColor + '" stroke-width="8" stroke-linecap="round" stroke-dasharray="' + circ.toFixed(1) + '" stroke-dashoffset="' + off.toFixed(1) + '"></circle></svg><div class="score-ring-val"><b>' + (isNum(qc.score) ? fmtNum(qc.score, 0) : '—') + '</b><span>质控评分 /100</span></div></div>';
    h += '<div class="qc-overview-text"><div class="qc-status-line"><span class="qc-status ' + esc(st) + '"><span class="qc-dot"></span>' + esc(STATUS_TEXT[st] || st) + '</span><span class="qc-title">' + esc(res.sample.name || res.sample.id) + '</span>' + (res.manual && res.manual.edited ? '<span class="manual-badge">✎ 已人工修正</span>' : '') + '</div>';
    h += '<div class="qc-desc">' + esc(desc) + (res.manual && res.manual.edited ? ' 已应用人工修正（改动 ' + fmtNum(res.manual.edited_pixels_pct, 2) + '% 像素），特征基于修正标签全图重算。' : '') + '</div>';
    h += '<div class="qc-overview-meta"><span>引擎 <b>' + esc(engineLabel((res.engine && res.engine.key) || 'hybrid')) + '</b></span><span>耗时 <b>' + esc(fmtElapsed(res)) + '</b></span><span>分析尺寸 <b>' + res.analysis.width + '×' + res.analysis.height + ' px</b></span><span>标尺 <b>' + Number(res.analysis.scale_um_per_px || 0).toFixed(4) + ' µm/px</b></span><span>分析编号 <b style="font-family:var(--mono);font-size:9.5px;">' + esc(res.analysis_id || '—') + '</b></span></div></div>';
    var el = $('#qcOverview');
    if (el) el.innerHTML = h;
  }
  function renderQcFlow() {
    var el = $('#qcFlow');
    if (!el) return;
    el.innerHTML = FLOW_STEPS.map(function (s, i) {
      return '<div class="flow-step"><div class="flow-num">' + (i + 1 < 10 ? '0' : '') + (i + 1) + '</div><div class="flow-title">' + esc(s[0]) + '</div><div class="flow-desc">' + esc(s[1]) + '</div></div>';
    }).join('');
  }
  function renderQcStatic() {
    var pe = $('#qcParamEffects');
    if (pe) pe.innerHTML = PARAM_EFFECTS.map(function (p) { return '<div class="pe-row"><span class="pe-name">' + esc(p[0]) + '</span><span class="pe-dir">' + p[1] + '</span></div>'; }).join('');
    var lim = $('#qcLimitations');
    if (lim) lim.innerHTML = LIMITATIONS.map(function (t) { return '<div class="lim-item"><span>' + esc(t) + '</span></div>'; }).join('');
    var rd = $('#qcRoadmap');
    if (rd) {
      var lit = (state.config && state.config.literature) || [];
      var h = '<div class="ai-card placeholder"><div class="ai-title">ONNX 有监督模型接口（预留）<span class="ai-badge">规划中</span></div><div class="ai-note">为 U-Net / DeepLabV3+ / SegFormer / SAM 等 ONNX 权重预留接入位；本工作台的人工修正结果可作为标注起点。ONNX Runtime 为可选依赖，未安装时仅显示说明、不影响当前分析。</div></div>';
      h += '<div class="ai-card"><div class="ai-title">AI 训练集导出（已可用）<span class="ai-badge">dataset</span></div><div class="ai-note">在“导出结果”中勾选“AI 训练集（图像 + 掩膜 ZIP）”，可导出图像 + 三相位纯相图掩膜 + manifest/README（按 field 划分 train/val），作为 U-Net / SegFormer 等有监督模型的标注起点；人工修正结果会同步体现在掩膜中。</div></div>';

      lit.forEach(function (item) {
        h += '<div class="ai-card"><div class="ai-title">' + esc(item.title || '文献参考') + '<span class="ai-badge">文献</span></div><div class="ai-note">' + esc(item.note || '') + '</div></div>';
      });
      rd.innerHTML = h;
    }
  }
  function renderQcFlags(res) {
    var qc = (res.analysis && res.analysis.qc) || {};
    var flags = qc.flags || [];
    var el = $('#qcFlags');
    if (el) {
      el.innerHTML = flags.length ? flags.map(flagHtml).join('') : '<div class="empty-inline">未触发质控提示（无 info / warn 标志）。</div>';
    }
    var img = qc.image || {};
    var ie = $('#qcImageStats');
    if (ie) {
      ie.innerHTML = [
        ['p05 灰度', fmtNum(img.p05, 0)], ['p50 灰度', fmtNum(img.p50, 0)], ['p95 灰度', fmtNum(img.p95, 0)],
        ['动态范围', fmtNum(img.dynamic_range, 0)], ['饱和像素比例', fmtNum(img.saturation_pct, 2) + '%'], ['估计 SNR', fmtNum(img.snr, 1)]
      ].map(function (p) { return '<div class="ms-item"><span class="ms-label">' + p[0] + '</span><span class="ms-value">' + p[1] + '</span></div>'; }).join('');
    }
  }
  function renderQcCross(res) {
    var qc = (res.analysis && res.analysis.qc) || {};
    var cc = qc.cross_check;
    var rows = buildEngineRows(res);
    var mainBeta = isNum(res.analysis.phase_fractions.beta) ? Number(res.analysis.phase_fractions.beta) : null;
    var tb = $('#qcCrossTableBody');
    var deltaEl = $('#qcCrossDelta');
    var noteEl = $('#qcCrossNote');
    var box = $('#qcCrossChartBox');
    var hasCC = !!(cc && cc.engines && Object.keys(cc.engines).length);
    if (tb) {
      var html = '';
      rows.forEach(function (r) {
        var diff = (r.isMain || mainBeta == null || !isNum(r.beta)) ? null : Number(r.beta) - mainBeta;
        var diceCls = '';
        if (isNum(r.dice)) diceCls = Number(r.dice) >= 0.85 ? 'dice-good' : (Number(r.dice) >= 0.75 ? 'dice-mid' : 'dice-bad');
        html += '<tr' + (r.isMain ? ' class="main"' : '') + '><td>' + esc(r.label) + '</td><td class="num">' + fmtNum(r.beta, 2) + '</td><td class="num">' + fmtNum(r.eq, 2) + '</td><td class="num">' + fmtNum(r.sec, 2) + '</td><td class="num ' + diceCls + '">' + (r.dice == null ? '—' : fmtNum(r.dice, 3)) + '</td><td class="num">' + (r.agreement == null ? '—' : fmtNum(r.agreement, 1) + '%') + '</td><td class="num">' + (diff == null ? '—' : fmtSigned(diff, 2)) + '</td></tr>';
      });
      tb.innerHTML = html;
    }
    if (deltaEl) {
      if (hasCC && isNum(cc.max_delta_pp)) {
        var dv = Number(cc.max_delta_pp);
        var cls = dv > 12 ? 'danger' : (dv >= 6 ? 'warn' : 'ok');
        deltaEl.className = 'badge ' + cls;
        deltaEl.textContent = '最大偏差 ' + fmtNum(dv, 1) + ' pp' + (cc.max_delta_engine ? ' · ' + engineShort(cc.max_delta_engine) : '');
      } else {
        deltaEl.className = 'badge subtle';
        deltaEl.textContent = '未启用';
      }
    }
    if (box) box.classList.toggle('empty', !hasCC);
    if (noteEl) {
      if (hasCC) {
        var dv2 = cc.max_delta_pp, eng2 = cc.max_delta_engine ? engineShort(cc.max_delta_engine) : '';
        var verdict = '';
        if (isNum(dv2)) {
          if (Number(dv2) > 12) verdict = 'β 含量跨引擎分歧 > 12 pp，已触发警告级 QC 标志，建议复核原图与 β 阈值。';
          else if (Number(dv2) >= 6) verdict = 'β 含量跨引擎分歧 6–12 pp，触发提示级 QC 标志，建议关注。';
          else verdict = '跨引擎 β 含量分歧 < 6 pp、β Dice 与总体一致率处于可接受范围。';
        }
        noteEl.innerHTML = '最大相含量偏差 <b>' + fmtNum(dv2, 1) + ' pp</b>' + (eng2 ? '（' + esc(eng2) + '）' : '') + '。' + esc(verdict) + ' β Dice 衡量 β 相像素重叠，总体一致率衡量三相位逐像素一致比例；Δpp 为 β 含量差的百分点绝对值。';
      } else {
        noteEl.innerHTML = '当前样本未运行交叉校验。可在左侧“分析参数”中开启“运行 GMM / Otsu 交叉校验”后自动重算；主引擎为 <b>' + esc(engineLabel((res.engine && res.engine.key) || 'hybrid')) + '</b>。';
      }
    }
  }
  function renderSensUI() {
    var res = state.current;
    var key = res ? sensKey(res) : '';
    var s = state.sens || {};
    var btn = $('#btnSensScan'), emptyEl = $('#sensEmpty'), resEl = $('#sensResult'), tb = $('#sensTableBody'), box = $('#sensBox');
    var active = !!(res && s.key === key);
    var rows = active ? s.rows : null;
    var loading = active && s.loading;
    var err = active ? s.error : null;
    if (btn) {
      btn.disabled = !res || loading;
      btn.textContent = loading ? '正在扫描（−1 / 0 / +1）…' : '运行 β 灵敏度扫描（−1 / 0 / +1）';
    }
    if (!res || (!active && (!s.loading || s.key !== key))) {
      // show initial hint
    }
    var showRows = !!(rows && rows.length);
    if (resEl) resEl.classList.toggle('hidden', !showRows);
    if (emptyEl) {
      emptyEl.classList.toggle('hidden', showRows);
      if (loading) emptyEl.innerHTML = '<span class="spinner sm" style="vertical-align:-2px;"></span> 正在对当前样本以 −1 / 0 / +1 三档灵敏度重算（约 2–6 秒）…';
      else if (err) emptyEl.innerHTML = '<span style="color:#b91c1c;">扫描失败：' + esc(err) + '</span>';
      else emptyEl.textContent = '尚未运行扫描';
    }
    if (showRows) {
      if (tb) tb.innerHTML = rows.map(function (r) {
        return '<tr><td><b>' + (r.s > 0 ? '+' : '') + Number(r.s).toFixed(1) + '</b>' + (r.s === 0 ? ' 默认' : '') + '</td><td class="num">' + fmtNum(r.beta, 2) + '</td><td class="num">' + fmtNum(r.eq, 2) + '</td><td class="num">' + fmtNum(r.sec, 2) + '</td><td class="num">' + fmtNum(r.ecd, 2) + '</td><td class="num">' + fmtNum(r.width, 2) + '</td></tr>';
      }).join('');
      if (box) box.classList.remove('empty');
    } else if (box) box.classList.add('empty');
  }
  function sensKey(res) {
    return resultKey(res.sample.id) + '|' + paramsKey() + '|' + (res.analysis_id || '');
  }
  function renderQcCharts() {
    if (state.view !== 'qc') return;
    var res = state.current;
    if (!res) return;
    var cc = res.analysis && res.analysis.qc && res.analysis.qc.cross_check;
    var box = $('#qcCrossChartBox');
    var hasCC = !!(cc && cc.engines && Object.keys(cc.engines).length);
    if (box) box.classList.toggle('empty', !hasCC);
    if (hasCC) CH.crossCheckBar($('#chartQcCross'), buildEngineRows(res));
    var s = state.sens || {};
    if (s.rows && s.rows.length && s.key === sensKey(res)) {
      $('#sensBox').classList.remove('empty');
      CH.sensitivityChart($('#chartSens'), s.rows);
    } else {
      $('#sensBox').classList.add('empty');
    }
  }
  function renderQcView() {
    if (!state.config) return;
    var res = state.current;
    var sample = activeSample();
    var emptyEl = $('#qcViewEmpty'), contentEl = $('#qcViewContent');
    if (!res || !sample) {
      if (emptyEl) {
        emptyEl.classList.remove('hidden');
        var et = emptyEl.querySelector('.es-title'), es = emptyEl.querySelector('.es-sub');
        if (!sample) {
          if (et) et.textContent = state.source === 'uploads' ? '暂无上传图像' : '尚未选择样本';
          if (es) es.textContent = state.source === 'uploads' ? '请先导入上传图像，或切换至内置数据。' : '从左侧选择一个已分析样本，查看其质控与交叉校验详情。';
        } else if (state.analyzing) {
          if (et) et.textContent = '正在分析当前样本…';
          if (es) es.textContent = '分析完成后将自动显示质控、交叉校验与方法说明。';
        } else {
          if (et) et.textContent = state.lastError ? '当前样本分析失败' : '暂无质控数据';
          if (es) es.textContent = state.lastError ? state.lastError : '请先在“单图分析”中完成当前样本分析。';
        }
      }
      if (contentEl) contentEl.classList.add('hidden');
      return;
    }
    if (emptyEl) emptyEl.classList.add('hidden');
    if (contentEl) contentEl.classList.remove('hidden');
    var sm = stageMeta(sample.stage), tm = tissueMeta(sample.tissue_type);
    var head = $('#qcSampleHead');
    if (head) {
      head.innerHTML = tissueTagHtml(sample.tissue_type, tm.label + ' · ' + tm.short) + '<span class="tag">' + esc(sm.label || sample.stage) + '</span><span class="tag mono">' + esc(sample.id) + '</span>';
    }
    renderQcOverview(res);
    renderQcFlags(res);
    renderQcCross(res);
    renderQcStatic();
    renderQcFlow();
    renderSensUI();
    if (state.view === 'qc') renderQcCharts();
  }
  async function runSensitivityScan() {
    var res = state.current;
    var sample = activeSample();
    if (!res || !sample) { toast('请先选择并分析一个样本。', 'warn'); return; }
    if (state.sens.loading) return;
    var key = sensKey(res);
    state.sens = { key: key, rows: null, loading: true, error: null };
    renderSensUI();
    var base = Object.assign({}, state.params);
    var curS = isNum(base.beta_sensitivity) ? Number(base.beta_sensitivity) : 0;
    var rows = [];
    try {
      var targets = [-1, 0, 1];
      for (var i = 0; i < targets.length; i++) {
        var sv = targets[i];
        var r;
        if (Math.abs(curS - sv) < 1e-6) r = res;
        else {
          r = await api('/api/analyze', { method: 'POST', body: { source: state.source, sample_id: sample.id, params: Object.assign({}, base, { beta_sensitivity: sv }) } });
        }
        if (!r || !r.analysis) throw new Error('扫描结果不完整');
        var a = r.analysis;
        rows.push({
          s: sv,
          beta: a.phase_fractions ? a.phase_fractions.beta : null,
          eq: a.phase_fractions ? a.phase_fractions.equiaxed_alpha : null,
          sec: a.phase_fractions ? a.phase_fractions.secondary_alpha : null,
          ecd: a.equiaxed_alpha && a.equiaxed_alpha.stats ? a.equiaxed_alpha.stats.mean_ecd_um : null,
          width: a.secondary_alpha && a.secondary_alpha.width ? a.secondary_alpha.width.mean_um : null
        });
      }
      if (state.sens.key !== key) return;
      state.sens = { key: key, rows: rows, loading: false, error: null };
      renderSensUI();
      if (state.view === 'qc') renderQcCharts();
      toast('β 灵敏度扫描完成（−1 / 0 / +1）', 'success', 3000);
    } catch (err) {
      if (state.sens.key !== key) return;
      state.sens = { key: key, rows: null, loading: false, error: err.message || '扫描失败' };
      renderSensUI();
      toast('灵敏度扫描失败：' + (err.message || '未知错误'), 'error', 6500);
    }
  }

  /* ============================================================ REFINE ACTIONS */
  async function applyRefine() {
    var res = state.current;
    var sample = activeSample();
    if (!res || !sample) { toast('请先选择并分析样本。', 'warn'); return; }
    if (state.refining) return;
    if (!state.viewer || !state.viewer.hasStrokes()) { toast('尚未涂画任何修正，请先在图像上绘制目标相位。', 'warn'); return; }
    var png = state.viewer.getLabelsDataURL();
    if (!png) { toast('无法生成修正标签图，请重试。', 'error'); return; }
    state.refining = true;
    state.viewer.setBusy(true);
    setStatus('正在应用人工修正并重算特征…', 'busy');
    try {
      var out = await api('/api/refine', { method: 'POST', body: { source: state.source, sample_id: sample.id, params: state.params, labels_png_base64: png, analysis_id: res.analysis_id } });
      var newRes = out && out.result ? out.result : out;
      if (!newRes || !newRes.analysis) throw new Error('后端未返回修正结果');
      newRes._paramsKey = paramsKey();
      state.results[resultKey(sample.id)] = newRes;
      state.current = newRes;
      state.viewerApplied = null;
      state.sens = { key: '', rows: null, loading: false, error: null };
      state.refining = false;
      setStatus('人工修正已应用 · ' + sampleLabel(sample), 'ok');
      toast('人工修正已应用并重算特征（改动 ' + fmtNum(newRes.manual && newRes.manual.edited_pixels_pct, 2) + '% 像素）', 'success', 4500);
      renderAfterResult();
      invalidateBatchAndSchedule(350);
      if (state.view === 'qc') renderQcView();
    } catch (err) {
      state.refining = false;
      state.viewer.setBusy(false);
      setStatus('人工修正失败', 'error');
      toast('应用修正失败：' + (err.message || '未知错误'), 'error', 6500);
      updateRefineHeader(state.current);
    }
  }
  async function resetRefine() {
    var sample = activeSample();
    if (!sample) return;
    var ok = await confirmDialog({
      title: '恢复自动分析结果？',
      message: '将清除当前样本的人工修正（含未应用的涂画），并重新运行自动分割与特征量算。该操作不影响其他样本。',
      okText: '恢复自动',
      danger: true
    });
    if (!ok) return;
    setStatus('正在恢复自动分析…', 'busy');
    if (state.viewer) state.viewer.setBusy(true);
    try {
      var res = await api('/api/reset_refine', { method: 'POST', body: { source: state.source, sample_id: sample.id, params: state.params } });
      if (!res || !res.analysis) throw new Error('后端未返回分析结果');
      res._paramsKey = paramsKey();
      state.results[resultKey(sample.id)] = res;
      state.current = res;
      state.viewerApplied = null;
      state.sens = { key: '', rows: null, loading: false, error: null };
      setStatus('已恢复自动分析结果 · ' + sampleLabel(sample), 'ok');
      toast('已清除人工修正并恢复自动分析结果', 'success', 3500);
      renderAfterResult();
      invalidateBatchAndSchedule(350);
      if (state.view === 'qc') renderQcView();
    } catch (err) {
      if (state.viewer) state.viewer.setBusy(false);
      setStatus('恢复自动失败', 'error');
      toast('恢复自动失败：' + (err.message || '未知错误'), 'error', 6500);
    }
  }
  function toggleRefineMode() {
    if (!state.current) { toast('请先选择并分析一个样本，再进入人工修正。', 'warn'); return; }
    if (!state.viewer) return;
    if (state.viewer.isEditing()) {
      state.viewer.exitEdit();
      return;
    }
    var ok = state.viewer.enterEdit();
    if (ok) {
      toast('已进入人工修正模式：选择相位后在图像上涂画；完成后点击“应用修正”。', 'info', 4200);
      updateRefineHeader(state.current);
    }
  }

  /* ============================================================ UPLOAD MODAL */
  /* ---- custom tissue types (metadata step) ---- */
  function customTissueTypes() {
    return tissueList().filter(function (t) { return !!t.is_custom; });
  }
  function nextTissueColor() {
    var pal = (state.config && state.config.custom_tissue_palette) || ['#0d9488', '#7c3aed', '#db2777', '#65a30d', '#0891b2', '#ea580c', '#4f46e5', '#be123c'];
    var used = {};
    tissueList().forEach(function (t) { if (t.color) used[String(t.color).toLowerCase()] = true; });
    for (var i = 0; i < pal.length; i++) if (!used[String(pal[i]).toLowerCase()]) return pal[i];
    return pal[tissueList().length % pal.length];
  }
  function applyTissuePayload(payload) {
    if (!payload) return;
    var cfg = state.config || (state.config = {});
    if (payload.tissue_types) cfg.tissue_types = payload.tissue_types;
    if (payload.custom) cfg.custom_tissue_types = payload.custom;
    if (payload.builtin) cfg.builtin_tissue_types = payload.builtin;
    if (payload.limits) cfg.tissue_type_limits = payload.limits;
    if (payload.palette) cfg.custom_tissue_palette = payload.palette;
    refreshTissueOverrideSelect();
  }
  function rebuildUploadTissueSelect(selected) {
    var ts = $('#uploadTissue');
    if (!ts) return;
    var cur = selected || ts.value || 'equiaxed_lamellar';
    ts.innerHTML = '';
    tissueList().forEach(function (t) {
      var o = document.createElement('option');
      o.value = t.value;
      o.textContent = (t.is_custom ? '【自定义】' : '') + t.label + '（' + t.short + '，二次α称“' + t.secondary_label + '”）';
      ts.appendChild(o);
    });
    var oc = document.createElement('option');
    oc.value = '__custom__'; oc.textContent = '＋ 新建自定义组织类型…';
    ts.appendChild(oc);
    var has = tissueList().some(function (t) { return t.value === cur; });
    ts.value = has ? cur : ((tissueList()[0] && tissueList()[0].value) || 'equiaxed_lamellar');
    syncTissueCustomUI();
  }
  function renderCustomTissueList() {
    var box = $('#uploadCustomTissueList');
    if (!box) return;
    var list = customTissueTypes();
    if (!list.length) { box.classList.add('hidden'); box.innerHTML = ''; return; }
    box.classList.remove('hidden');
    box.innerHTML = '<div class="ctm-title"><b>已添加的自定义组织类型（' + list.length + '）</b><span>删除前需先移除使用它的上传样本</span></div>' +
      list.map(function (t) {
        return '<div class="ctm-row"><span class="ctm-dot" style="background:' + esc(t.color) + '"></span>' +
          '<span class="ctm-name" title="' + esc(t.label) + '">' + esc(t.label) + '</span>' +
          '<span class="ctm-meta">简称 ' + esc(t.short) + ' · 二次α称“' + esc(t.secondary_label) + '”</span>' +
          '<button type="button" class="ctm-del" data-tissue-del="' + esc(t.value) + '" title="删除该自定义组织类型" aria-label="删除 ' + esc(t.label) + '">×</button></div>';
      }).join('');
  }
  function syncTissueCustomUI() {
    var ts = $('#uploadTissue');
    if (!ts) return;
    var isCustom = ts.value === '__custom__';
    var wrap = $('#uploadCustomTissueWrap');
    if (wrap) wrap.classList.toggle('hidden', !isCustom);
    var hint = $('#uploadTissueHint');
    if (hint) {
      if (isCustom) hint.textContent = '填写后点击“保存并选用”；保存后即可上传并分析';
      else {
        var meta = tissueMeta(ts.value);
        hint.textContent = '当前：' + (meta.label || ts.value) + ' · 二次α称“' + (meta.secondary_label || '二次α') + '”';
      }
    }
    renderCustomTissueList();
  }
  function openCustomTissuePanel() {
    var ts = $('#uploadTissue');
    if (!ts) return;
    state.uploadTissuePrev = (ts.value && ts.value !== '__custom__') ? ts.value : (state.uploadTissuePrev || 'equiaxed_lamellar');
    ts.value = '__custom__';
    ['customTissueLabel', 'customTissueShort', 'customTissueSecondary', 'customTissueDesc'].forEach(function (id) {
      var el = $('#' + id); if (el) el.value = '';
    });
    var color = $('#customTissueColor');
    if (color) { color.value = nextTissueColor(); color.dataset.touched = ''; }
    var msg = $('#customTissueMsg'); if (msg) { msg.textContent = ''; msg.classList.remove('err'); }
    syncTissueCustomUI();
    var lbl = $('#customTissueLabel'); if (lbl) lbl.focus();
  }
  function closeCustomTissuePanel() {
    var ts = $('#uploadTissue');
    if (!ts) return;
    var back = state.uploadTissuePrev;
    var ok = back && tissueList().some(function (t) { return t.value === back; });
    ts.value = ok ? back : ((tissueList()[0] && tissueList()[0].value) || 'equiaxed_lamellar');
    state.uploadTissuePrev = null;
    var msg = $('#customTissueMsg'); if (msg) { msg.textContent = ''; msg.classList.remove('err'); }
    syncTissueCustomUI();
  }
  async function saveCustomTissue() {
    var btn = $('#btnCustomTissueSave');
    var label = (($('#customTissueLabel') && $('#customTissueLabel').value) || '').trim();
    var short = (($('#customTissueShort') && $('#customTissueShort').value) || '').trim();
    var secondary = (($('#customTissueSecondary') && $('#customTissueSecondary').value) || '').trim();
    var color = ($('#customTissueColor') && $('#customTissueColor').value) || '';
    var desc = (($('#customTissueDesc') && $('#customTissueDesc').value) || '').trim();
    var msg = $('#customTissueMsg');
    function fail(t, focusId) {
      if (msg) { msg.textContent = t; msg.classList.add('err'); }
      toast(t, 'warn', 4200);
      if (focusId && $('#' + focusId)) $('#' + focusId).focus();
    }
    if (!label) { fail('请填写组织名称，如“等轴+针状”。', 'customTissueLabel'); return; }
    if (label.length > 24) { fail('组织名称不超过 24 个字符。', 'customTissueLabel'); return; }
    if (!secondary) { fail('请填写二次α名称，如“针状α / 片状α”。', 'customTissueSecondary'); return; }
    if (secondary.length > 12) { fail('二次α名称不超过 12 个字符。', 'customTissueSecondary'); return; }
    if (short.length > 8) { fail('简称不超过 8 个字符。', 'customTissueShort'); return; }
    if (state.tissueSaving) return;
    state.tissueSaving = true;
    if (btn) { btn.disabled = true; btn.textContent = '保存中…'; }
    if (msg) { msg.textContent = ''; msg.classList.remove('err'); }
    try {
      var payload = await api('/api/tissue-types', { method: 'POST', body: { label: label, short: short, secondary_label: secondary, color: color, description: desc } });
      applyTissuePayload(payload);
      state.tissueSaving = false;
      if (btn) { btn.disabled = false; btn.textContent = '保存并选用'; }
      rebuildUploadTissueSelect(payload.tissue_type && payload.tissue_type.value);
      toast(payload.message || ('已添加自定义组织类型「' + label + '」'), 'success', 3800);
      if (state.booted) { renderFilters(); renderSidebar(); }
    } catch (e) {
      state.tissueSaving = false;
      if (btn) { btn.disabled = false; btn.textContent = '保存并选用'; }
      var detail = (e && e.data && e.data.detail) || (e && e.message) || '保存失败';
      if (msg) { msg.textContent = detail; msg.classList.add('err'); }
      toast('保存失败：' + detail, 'error', 5400);
    }
  }
  async function deleteCustomTissue(tid) {
    var meta = tissueMeta(tid);
    var ok = await confirmDialog({
      title: '删除自定义组织类型？',
      message: '将删除「' + meta.label + '」的配置（名称、二次α称呼与配色）。若仍有上传样本使用该类型，需先删除对应样本；内置 EL/EB 不可删除。',
      okText: '删除类型',
      danger: true
    });
    if (!ok) return;
    try {
      var payload = await api('/api/tissue-types/' + encodeURIComponent(tid), { method: 'DELETE' });
      var overrideWasTid = !!(state.params && state.params.tissue_type_override === tid);
      applyTissuePayload(payload);
      var sel = $('#uploadTissue');
      rebuildUploadTissueSelect(sel && sel.value === tid ? null : (sel ? sel.value : null));
      if (state.tissueFilter === tid) state.tissueFilter = 'all';
      toast(payload.message || '已删除自定义组织类型', 'success', 3400);
      if (state.booted) {
        renderFilters(); renderSidebar(); renderViewMeta();
        if (state.view === 'batch' || state.view === 'stats') ensureBatch();
        if (overrideWasTid) {
          var ov = $('#paramTissueOverride'); if (ov) ov.value = '';
          state.params.tissue_type_override = null;
          applyParamChange(true);
        }
      }
    } catch (e) {
      var detail = (e && e.data && e.data.detail) || (e && e.message) || '删除失败';
      toast('删除失败：' + detail, 'error', 6200);
    }
  }
  function initUploadForm() {
    var cfg = state.config || {};
    state.uploadTissuePrev = null;
    rebuildUploadTissueSelect('equiaxed_lamellar');
    var cw = $('#uploadCustomTissueWrap'); if (cw) cw.classList.add('hidden');
    var cmsg = $('#customTissueMsg'); if (cmsg) { cmsg.textContent = ''; cmsg.classList.remove('err'); }
    ['customTissueLabel', 'customTissueShort', 'customTissueSecondary', 'customTissueDesc'].forEach(function (id) {
      var el = $('#' + id); if (el) el.value = '';
    });
    var st = $('#uploadStage');
    if (st) {
      st.innerHTML = '';
      stageListAll().forEach(function (s) {
        var o = document.createElement('option');
        o.value = s.value; o.textContent = s.label || s.value;
        st.appendChild(o);
      });
      var oc = document.createElement('option');
      oc.value = '__custom__'; oc.textContent = '自定义阶段…';
      st.appendChild(oc);
    }
    var sw = $('#uploadStageCustomWrap'); if (sw) sw.classList.add('hidden');
    var ci = $('#uploadStageCustom'); if (ci) ci.value = '';
    var crop = $('#uploadCrop'); if (crop) crop.value = '0';
    var notes = $('#uploadNotes'); if (notes) notes.value = '';
    state.uploadScaleMode = 'field';
    state.uploadScale = { field: '100', px: String((cfg.default_scale_um_per_px || 0.05)) };
    updateUploadScaleUI();
    state.uploadFiles = [];
    renderUploadFiles();
    var dims = $('#uploadDims'); if (dims) dims.value = '—';
  }
  function updateUploadScaleUI() {
    var mode = state.uploadScaleMode;
    $$('#uploadScaleMode button').forEach(function (b) { b.classList.toggle('active', b.getAttribute('data-scale-mode') === mode); });
    var label = $('#uploadScaleLabel'), input = $('#uploadScaleValue'), hint = $('#uploadScaleHint');
    if (label) label.textContent = mode === 'field' ? '视场宽度 (µm)' : '像素尺寸 (µm/px)';
    if (input) {
      input.value = state.uploadScale[mode] || '';
      input.step = mode === 'field' ? '0.1' : '0.0001';
      input.min = mode === 'field' ? '0.1' : '0.0001';
    }
    if (hint) {
      hint.innerHTML = mode === 'field'
        ? '默认按视场宽 100 µm 折算：scale = 视场宽 ÷ 图像宽度。若已知图像实际对应视场宽，请如实填写。'
        : 'scale = 每像素对应的实际长度（µm/px），将直接用于尺寸与宽度换算；请以标尺/采集信息为准。';
    }
  }
  function uploadFileStatusHtml(f) {
    var map = { pending: '待上传', uploading: '上传中…', success: '已上传', error: '失败', rejected: '已拒绝' };
    return '<span class="uf-status ' + f.status + '">' + (map[f.status] || f.status) + '</span>';
  }
  function renderUploadFiles() {
    var list = $('#uploadFileList'), cnt = $('#uploadFileCount'), btn = $('#btnUploadSubmit'), hint = $('#uploadFootHint');
    var files = state.uploadFiles || [];
    if (cnt) cnt.textContent = String(files.length);
    if (list) {
      if (!files.length) list.innerHTML = '<div class="mini-empty">尚未选择文件</div>';
      else {
        list.innerHTML = files.map(function (f) {
          return '<div class="upload-file-row" data-uid="' + f.uid + '">' +
            '<span class="uf-name" title="' + esc(f.file.name) + '">' + esc(f.file.name) + '</span>' +
            '<span class="uf-size">' + fmtSize(f.file.size) + '</span>' +
            uploadFileStatusHtml(f) +
            (f.message ? '<span class="uf-status error" title="' + esc(f.message) + '" style="max-width:90px;overflow:hidden;text-overflow:ellipsis;">' + esc(f.message) + '</span>' : '') +
            (state.uploadBusy ? '' : '<button type="button" class="uf-remove" data-uf-del="' + f.uid + '" title="移除" aria-label="移除">×</button>') +
            '</div>';
        }).join('');
      }
    }
    var valid = files.filter(function (f) { return f.status === 'pending' || f.status === 'error'; });
    var pendingN = files.filter(function (f) { return f.status === 'pending'; }).length;
    var okcN = files.filter(function (f) { return f.status === 'success'; }).length;
    var errcN = files.filter(function (f) { return f.status === 'error'; }).length;
    var rejN = files.filter(function (f) { return f.status === 'rejected'; }).length;
    if (btn) {
      btn.disabled = state.uploadBusy || !valid.length;
      btn.textContent = state.uploadBusy ? '正在上传并分析…' : (!valid.length ? '开始上传并分析' : ((pendingN ? '开始上传并分析（' + (pendingN + errcN) + '）' : '重试失败文件（' + errcN + '）')));
    }
    if (hint) {
      if (state.uploadBusy) hint.textContent = '正在上传文件并解析元数据，请稍候…';
      else if (!files.length) hint.textContent = '选择文件后点击“开始上传并分析”';
      else if (pendingN) hint.textContent = '待上传 ' + pendingN + ' 个' + (okcN ? ' · 已上传 ' + okcN + ' 个' : '') + (errcN ? ' · 失败 ' + errcN + ' 个' : '') + (rejN ? ' · 已拒绝 ' + rejN + ' 个' : '') + ' · 上传后自动切换至上传数据源并分析首张';
      else if (okcN) hint.textContent = '成功上传 ' + okcN + ' 个文件' + (errcN ? '，' + errcN + ' 个失败（可在列表中移除或重试）' : '') + (rejN ? '，' + rejN + ' 个被拒绝' : '') + '；已切换至“上传图像”并开始分析。';
      else if (errcN) hint.textContent = '上传失败：' + errcN + ' 个文件未成功，请查看错误信息后重试。';
      else hint.textContent = '所选文件均被拒绝，请检查格式/大小后重新选择。';
    }
  }
  function addUploadFiles(fileList) {
    var cfg = state.config || {};
    var exts = (cfg.upload_extensions || ['.tif', '.tiff', '.png', '.jpg', '.jpeg', '.bmp']).map(function (e) { return String(e).toLowerCase(); });
    var maxMB = Number(cfg.max_upload_mb || 200);
    var arr = Array.from(fileList || []);
    var added = 0;
    arr.forEach(function (file) {
      if (!file) return;
      var name = file.name || 'image';
      var dot = name.lastIndexOf('.');
      var ext = dot >= 0 ? name.slice(dot).toLowerCase() : '';
      var dup = state.uploadFiles.some(function (f) { return f.file.name === name && f.file.size === file.size; });
      if (dup) { toast('已跳过重复文件：' + name, 'info', 2600); return; }
      var uid = ++state.uploadSeq;
      var item = { uid: uid, file: file, status: 'pending', message: '' };
      if (exts.indexOf(ext) < 0) { item.status = 'rejected'; item.message = '不支持的文件类型'; }
      else if (file.size > maxMB * 1024 * 1024) { item.status = 'rejected'; item.message = '文件超过 ' + maxMB + ' MB'; }
      else if (file.size === 0) { item.status = 'rejected'; item.message = '空文件'; }
      state.uploadFiles.push(item);
      added++;
    });
    if (added) {
      renderUploadFiles();
      previewFirstUploadDims();
    }
  }
  function previewFirstUploadDims() {
    var dims = $('#uploadDims');
    if (!dims) return;
    var first = state.uploadFiles.filter(function (f) { return f.status === 'pending'; })[0];
    if (!first) { dims.value = '—'; return; }
    var name = first.file.name || '';
    if (!/\.(png|jpe?g|bmp|webp)$/i.test(name)) { dims.value = 'TIF 将由后端解析'; return; }
    try {
      var url = URL.createObjectURL(first.file);
      var img = new Image();
      img.onload = function () {
        dims.value = img.naturalWidth + ' × ' + img.naturalHeight + ' px';
        URL.revokeObjectURL(url);
      };
      img.onerror = function () { dims.value = '无法预览，将由后端解析'; URL.revokeObjectURL(url); };
      img.src = url;
    } catch (e) { dims.value = '—'; }
  }
  function renderUploadExisting() {
    var list = $('#uploadExistingList'), cnt = $('#uploadExistingCount');
    var samples = samplesOf('uploads');
    if (cnt) cnt.textContent = String(samples.length);
    if (!list) return;
    if (!samples.length) { list.innerHTML = '<div class="mini-empty">暂无上传样本</div>'; return; }
    list.innerHTML = sortSamples(samples).map(function (s) {
      return '<div class="upload-existing-row"><span class="ue-name" title="' + esc(s.name || s.id) + '">' + esc(s.name || s.id) + '</span><span class="ue-meta">' + esc(s.stage || '') + ' · ' + esc(s.tissue_label || '') + '</span><button type="button" class="uf-remove" data-ue-del="' + esc(s.id) + '" title="删除该上传样本" aria-label="删除">×</button></div>';
    }).join('');
  }
  async function openUploadModal() {
    initUploadForm();
    openModal('uploadModal');
    renderUploadExisting();
    try {
      if (!state.datasets.uploads) await loadDataset('uploads');
      renderUploadExisting();
    } catch (err) {
      // non-blocking
    }
  }
  async function doUpload() {
    if (state.uploadBusy) return;
    var targets = state.uploadFiles.filter(function (f) { return f.status === 'pending' || f.status === 'error'; });
    if (!targets.length) { toast('请先选择至少一个有效图像文件。', 'warn'); return; }
    var stageSel = $('#uploadStage');
    var stage = stageSel ? stageSel.value : '初始态';
    if (stage === '__custom__') {
      stage = ($('#uploadStageCustom') && $('#uploadStageCustom').value || '').trim();
      if (!stage) { toast('请填写自定义阶段名称。', 'warn'); if ($('#uploadStageCustom')) $('#uploadStageCustom').focus(); return; }
      if (stage.length > 24) { toast('自定义阶段名称不超过 24 个字符。', 'warn'); return; }
    }
    var tissue = ($('#uploadTissue') && $('#uploadTissue').value) || 'equiaxed_lamellar';
    if (tissue === '__custom__') {
      toast('请先点击“保存并选用”保存自定义组织类型，或从下拉列表选择一个已有类型。', 'warn', 4600);
      var cl = $('#customTissueLabel'); if (cl) cl.focus();
      return;
    }
    var scaleVal = Number($('#uploadScaleValue') && $('#uploadScaleValue').value);
    if (!isFinite(scaleVal) || scaleVal <= 0) { toast('请填写有效的标尺数值。', 'warn'); return; }
    var crop = Number($('#uploadCrop') && $('#uploadCrop').value);
    if (!isFinite(crop) || crop < 0 || crop > 40) { toast('底部信息栏裁切比例需在 0–40% 之间。', 'warn'); return; }
    var notes = ($('#uploadNotes') && $('#uploadNotes').value || '').trim();
    var fd = new FormData();
    targets.forEach(function (f) { fd.append('files', f.file, f.file.name); });
    fd.append('tissue_type', tissue);
    fd.append('stage', stage);
    if (state.uploadScaleMode === 'field') fd.append('field_width_um', String(scaleVal));
    else fd.append('scale_um_per_px', String(scaleVal));
    fd.append('crop_bottom_pct', String(crop));
    fd.append('notes', notes);
    state.uploadBusy = true;
    targets.forEach(function (f) { f.status = 'uploading'; f.message = ''; });
    renderUploadFiles();
    var hint = $('#uploadFootHint');
    if (hint) hint.textContent = '正在上传 ' + targets.length + ' 个文件并写入元数据，请稍候…';
    try {
      var data = await api('/api/upload', { method: 'POST', form: fd });
      var errors = (data && data.errors) || [];
      var errNames = {};
      errors.forEach(function (e) { if (e && e.filename) errNames[e.filename] = e.message || '上传失败'; });
      var remainingErr = Object.assign({}, errNames);
      targets.forEach(function (f) {
        var nm = f.file.name;
        if (remainingErr[nm]) { f.status = 'error'; f.message = remainingErr[nm]; delete remainingErr[nm]; }
        else { f.status = 'success'; f.message = ''; }
      });
      var uploaded = (data && data.uploaded) || [];
      state.uploadBusy = false;
      renderUploadFiles();
      renderUploadExisting();
      if (uploaded.length) {
        var ids = uploaded.map(function (s) { return s.id; });
        await refreshUploadsAfterUpload(uploaded);
        var hint2 = $('#uploadFootHint');
        if (hint2) hint2.textContent = '成功上传 ' + uploaded.length + ' 张' + (errors.length ? '，' + errors.length + ' 张失败（见列表）' : '') + '；已切换至上传数据源并开始分析第一张。';
        toast('成功上传 ' + uploaded.length + ' 张图像，已切换至“上传图像”并开始分析。', 'success', 4200);
        if (errors.length) toast(errors.length + ' 个文件上传失败：' + errors.map(function (e) { return e.filename + '（' + e.message + '）'; }).join('；'), 'error', 7000);
      } else {
        var hint3 = $('#uploadFootHint');
        if (hint3) hint3.textContent = '上传未成功，请查看文件列表中的错误信息后重试。';
        toast('上传失败：' + (errors.length ? errors.map(function (e) { return e.filename + '（' + e.message + '）'; }).join('；') : '未返回上传结果'), 'error', 7000);
      }
    } catch (err) {
      state.uploadBusy = false;
      targets.forEach(function (f) { if (f.status === 'uploading') { f.status = 'error'; f.message = err.message || '上传失败'; } });
      renderUploadFiles();
      var hint4 = $('#uploadFootHint');
      if (hint4) hint4.textContent = '上传失败：' + (err.message || '未知错误');
      toast('上传失败：' + (err.message || '未知错误'), 'error', 7000);
    } finally {
      state.uploadBusy = false;
      renderUploadFiles();
    }
  }
  async function refreshUploadsAfterUpload(uploaded) {
    try {
      var data = await api('/api/dataset?source=uploads');
      state.datasets.uploads = data;
      ensureSelection('uploads', data.samples || []);
      uploaded.forEach(function (s) { selectedSet('uploads').add(s.id); });
      state.source = 'uploads';
      state.stageFilter = null;
      state.tissueFilter = 'all';
      state.current = null;
      state.viewerApplied = null;
      state.lastError = null;
      state.analyzeSeq++;
      state.analyzing = false;
      state.batchSeq++;
      state.batch = { key: '', items: [], stats: null, errors: [], loading: false, error: null, epoch: -1 };
      state.batchWarmed = false;
      state.sens = { key: '', rows: null, loading: false, error: null };
      state.exportResult = null;
      var first = uploaded[0] && uploaded[0].id;
      if (first) state.activeId.uploads = first;
      renderAll();
      if (state.view !== 'single') switchView('single');
      if (first) {
        selectSample(first).catch(function () {});
      }
    } catch (err) {
      toast('刷新上传列表失败：' + (err.message || '未知错误'), 'error', 6000);
    }
  }
  async function deleteUpload(id) {
    var s = sampleById(id, 'uploads');
    var ok = await confirmDialog({
      title: '删除上传样本？',
      message: '将删除上传图像“' + (s ? (s.name || id) : id) + '”及其分析缓存；不影响本地图像与其他上传样本。',
      okText: '删除',
      danger: true
    });
    if (!ok) return;
    try {
      await api('/api/upload?id=' + encodeURIComponent(id), { method: 'DELETE' });
      toast('已删除上传样本', 'success', 2800);
      await resyncUploads(id);
      if (!$('#uploadModal').classList.contains('hidden')) renderUploadExisting();
    } catch (err) {
      toast('删除失败：' + (err.message || '未知错误'), 'error', 6500);
    }
  }
  async function clearUploads() {
    var n = samplesOf('uploads').length;
    if (!n) { toast('当前没有上传样本。', 'info', 2400); return; }
    var ok = await confirmDialog({
      title: '清空全部上传样本？',
      message: '将删除全部 ' + n + ' 张上传图像及其分析缓存；本地图像不受影响。此操作不可撤销。',
      okText: '清空上传',
      danger: true
    });
    if (!ok) return;
    try {
      await api('/api/uploads/clear', { method: 'POST' });
      toast('已清空全部上传样本', 'success', 3000);
      await resyncUploads(null);
      if (!$('#uploadModal').classList.contains('hidden')) renderUploadExisting();
    } catch (err) {
      toast('清空失败：' + (err.message || '未知错误'), 'error', 6500);
    }
  }
  async function resyncUploads(removedId) {
    var data;
    try { data = await api('/api/dataset?source=uploads'); }
    catch (err) { toast('刷新上传列表失败：' + (err.message || '未知错误'), 'error', 6000); return; }
    state.datasets.uploads = data;
    var samples = data.samples || [];
    ensureSelection('uploads', samples);
    var ids = samples.map(function (s) { return s.id; });
    Object.keys(state.results).forEach(function (k) {
      if (k.indexOf('uploads|') === 0 && ids.indexOf(k.slice(8)) < 0) delete state.results[k];
    });
    if (state.activeId.uploads && ids.indexOf(state.activeId.uploads) < 0) state.activeId.uploads = ids[0] || null;
    state.batch = { key: '', items: [], stats: null, errors: [], loading: false, error: null, epoch: -1 };
    state.batchSeq++;
    state.sens = { key: '', rows: null, loading: false, error: null };
    if (state.source === 'uploads') {
      state.exportResult = null;
      state.exportSel = null;
      if (!samples.length) {
        renderNoSamplesState();
      } else {
        var next = activeSample();
        if (state.current && next && state.current.sample && state.current.sample.id === next.id && state.current._paramsKey === paramsKey()) {
          renderAfterResult();
        } else {
          state.current = null;
          state.viewerApplied = null;
          selectSample(next.id).catch(function () {});
        }
        if (state.view === 'batch' || state.view === 'stats') ensureBatch();
        else if (!state.batchWarmed) scheduleBatch(300);
      }
    } else {
      renderSidebar();
      renderFilters();
      updateTopMeta();
    }
  }

  /* ============================================================ EXPORT MODAL */
  function renderExportSamples() {
    var list = $('#exportSampleList'), cnt = $('#exportSampleCount'), hint = $('#exportFootHint'), paramsEl = $('#exportParams');
    var samples = orderedSamples();
    var sel = state.exportSel || new Set();
    if (cnt) cnt.textContent = sel.size + ' / ' + samples.length;
    if (list) {
      if (!samples.length) list.innerHTML = '<div class="mini-empty">当前数据源暂无样本</div>';
      else {
        var html = '';
        tissueOrder().forEach(function (tt) {
          var gs = samples.filter(function (s) { return s.tissue_type === tt; });
          if (!gs.length) return;
          var tm = tissueMeta(tt);
          html += '<div class="group-head" style="--gc:' + esc(tm.color || '#64748b') + '"><span class="group-dot" style="background:' + esc(tm.color || '#64748b') + '"></span><span>' + esc(tm.label) + ' · ' + esc(tm.short) + '</span><span class="group-count">' + gs.length + '</span></div>';
          gs.forEach(function (s) {
            var sm = stageMeta(s.stage);
            html += '<label class="export-sample-row"><input type="checkbox" data-exp-id="' + esc(s.id) + '"' + (sel.has(s.id) ? ' checked' : '') + '><span class="ex-type">' + esc(tm.short) + '</span><span class="ex-name" title="' + esc(s.name || s.id) + '">' + esc(sampleShort(s)) + ' · ' + esc(s.name || s.id) + '</span><span class="ex-stage">' + esc(sm.label || s.stage) + '</span></label>';
          });
        });
        list.innerHTML = html;
      }
    }
    if (hint) hint.textContent = sel.size ? ('将导出 ' + sel.size + ' 张样本 · 按当前参数批量分析（命中缓存则很快）') : '请至少勾选 1 张样本';
    if (paramsEl) paramsEl.innerHTML = '<b>当前参数：</b>' + esc(paramsSummaryText()) + '<br><b>数据源：</b>' + esc(SOURCE_LABEL[state.source]) + ' · ' + samples.length + ' 张 · 输出至 <code>output/exports/</code>';
  }
  function openExportModal() {
    var samples = samplesOf();
    if (!samples.length) { toast('当前数据源暂无样本，请先导入图像或切换至内置数据。', 'warn'); return; }
    var eff = effectiveIds();
    var selSet = new Set(eff.length ? eff : (selectedSet().size ? Array.from(selectedSet()) : samples.map(function (s) { return s.id; })));
    state.exportSel = selSet;
    state.exportSource = state.source;
    state.exportResult = null;
    var resEl = $('#exportResult'); if (resEl) resEl.classList.add('hidden');
    var bodyEl = $('#exportBody'); if (bodyEl) bodyEl.classList.remove('hidden');
    var btn = $('#btnExportSubmit'); if (btn) { btn.disabled = false; btn.textContent = '生成导出'; }
    renderExportSamples();
    openModal('exportModal');
  }
  function updateExportSelFromList() {
    var sel = new Set();
    $$('#exportSampleList input[data-exp-id]').forEach(function (i) { if (i.checked) sel.add(i.getAttribute('data-exp-id')); });
    state.exportSel = sel;
    var cnt = $('#exportSampleCount');
    if (cnt) cnt.textContent = sel.size + ' / ' + samplesOf().length;
    var hint = $('#exportFootHint');
    if (hint) hint.textContent = sel.size ? ('将导出 ' + sel.size + ' 张样本 · 按当前参数批量分析（命中缓存则很快）') : '请至少勾选 1 张样本';
  }
  function setExportSelAll(checked) {
    state.exportSel = checked ? new Set(samplesOf().map(function (s) { return s.id; })) : new Set();
    renderExportSamples();
  }
  async function runExport() {
    var btn = $('#btnExportSubmit'), hint = $('#exportFootHint');
    if (!state.exportSel || !state.exportSel.size) { toast('请至少勾选 1 张样本再导出。', 'warn'); return; }
    var formats = $$('#exportFormats input:checked').map(function (i) { return i.value; });
    if (!formats.length) { toast('请至少选择一种导出格式。', 'warn'); return; }
    if (btn && btn.disabled) return;
    var ids = orderedSamples().map(function (s) { return s.id; }).filter(function (id) { return state.exportSel.has(id); });
    if (!ids.length) { toast('所选样本不在当前数据源中，请重新选择。', 'warn'); return; }
    if (btn) { btn.disabled = true; btn.textContent = '正在生成…'; }
    if (hint) hint.textContent = '正在批量分析并生成文件（首次可能需要 10–40 秒），请稍候…';
    var resEl = $('#exportResult');
    if (resEl) resEl.classList.add('hidden');
    try {
      var data = await api('/api/export', { method: 'POST', body: { source: state.source, sample_ids: ids, params: state.params, formats: formats } });
      state.exportResult = data;
      renderExportResult(data);
      toast('导出完成：共 ' + (data.files || []).length + ' 个文件', 'success', 4200);
      if (hint) hint.textContent = '导出完成，可逐项下载或点击“全部下载”。';
    } catch (err) {
      toast('导出失败：' + (err.message || '未知错误'), 'error', 7000);
      if (hint) hint.textContent = '导出失败：' + (err.message || '未知错误');
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = '重新生成导出'; }
    }
  }
  function renderExportResult(data) {
    var el = $('#exportResult');
    if (!el) return;
    var files = (data && data.files) || [];
    var dir = (data && data.dir) || '';
    var errs = (data && data.errors) || [];
    el.classList.remove('hidden');
    var meta = $('#exportResultMeta');
    if (meta) meta.textContent = (data.n_samples != null ? data.n_samples : '—') + ' 张样本 · ' + files.length + ' 个文件' + (errs.length ? ' · ' + errs.length + ' 个样本失败' : '');
    var de = $('#exportDir');
    if (de) { de.textContent = dir || '—'; de.title = dir || ''; }
    var fl = $('#exportFiles');
    if (fl) {
      if (!files.length) fl.innerHTML = '<div class="mini-empty">导出未产生文件，请检查后端日志或重试。</div>';
      else {
        fl.innerHTML = files.map(function (f) {
          var url = f.url || '';
          return '<div class="export-file-row"><span class="ef-kind">' + esc(f.kind || '') + '</span><span class="ef-name" title="' + esc(f.name || '') + '">' + esc(f.name || '') + '</span><span class="ef-size">' + fmtSize(f.size) + '</span>' + (url ? '<a class="ef-dl" href="' + esc(url) + '" download="' + esc(f.name || '') + '">下载</a>' : '') + '</div>';
        }).join('');
      }
    }
    var hint = $('#exportFootHint');
    if (hint) hint.textContent = '输出目录：' + (dir || '—');
  }
  function downloadAllExport() {
    var data = state.exportResult;
    var files = (data && data.files) || [];
    if (!files.length) { toast('暂无文件可下载。', 'warn'); return; }
    var i = 0;
    function next() {
      if (i >= files.length) return;
      var f = files[i++];
      if (f.url) {
        var a = document.createElement('a');
        a.href = f.url;
        a.download = f.name || '';
        a.style.display = 'none';
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
      }
      setTimeout(next, 220);
    }
    next();
    toast('开始逐个下载 ' + files.length + ' 个文件；若浏览器拦截，请逐项点击“下载”。', 'info', 4200);
  }

  /* ============================================================ HELP MODAL */
  function renderHelp() {
    var el = $('#helpBody');
    if (!el) return;
    var metrics = (state.config && state.config.metrics) || [];
    var engineLabels = (state.config && state.config.engines || []).map(function (e) { return e.short || e.label; }).join(' / ');
    var html = '';
    html += '<div class="help-section"><div class="help-h"><span class="hn">1</span>快速上手</div><div class="help-steps">' +
      '<div class="help-step"><span class="hs-n">1</span><div><div class="hs-title">选择样本</div><div class="hs-desc">在左侧“样本”中点击本地图像或上传图像；勾选框决定其是否参与批量统计与导出（默认全选）。</div></div></div>' +
      '<div class="help-step"><span class="hs-n">2</span><div><div class="hs-title">查看分割与量测</div><div class="hs-desc">在查看器切换 原图 / 分割叠加 / 纯相图 / 晶粒编号 / 置信度，调整不透明度，滚轮缩放、拖拽平移、双击适应、分屏对比；左下角比例尺随缩放动态变化。</div></div></div>' +
      '<div class="help-step"><span class="hs-n">3</span><div><div class="hs-title">调参并自动重算</div><div class="hs-desc">修改左侧参数后 350 ms 防抖自动重算当前样本；批量对比/分组统计/方法质控按需刷新。建议组间比较固定同一套参数。</div></div></div>' +
      '<div class="help-step"><span class="hs-n">4</span><div><div class="hs-title">人工修正</div><div class="hs-desc">点击“人工修正”进入画笔模式：选择等轴α / 片层·网篮α / β，在图像上涂画；撤销/清空后点击“应用修正”，后端按修正标签全图重算；“恢复自动”可清除修正。</div></div></div>' +
      '<div class="help-step"><span class="hs-n">5</span><div><div class="hs-title">批量与分组统计</div><div class="hs-desc">“批量对比”查看样本汇总、相组成堆叠、尺寸–宽度散点与阶段演化；“分组统计”查看均值±SD、Mann–Whitney/Welch/Cliff\'s δ、阶段趋势与 Spearman 热图。阶段/组织 chips 与勾选共同决定参与统计的样本。</div></div></div>' +
      '<div class="help-step"><span class="hs-n">6</span><div><div class="hs-title">质控与导出</div><div class="hs-desc">“方法质控”查看跨引擎交叉校验、QC 标志与 β 灵敏度实测；右上角“导出结果”可生成 Excel、CSV、图表 PNG、JSON 与可选 AI 训练集 ZIP，并逐项下载。</div></div></div>' +
      '</div></div>';

    html += '<div class="help-section"><div class="help-h"><span class="hn">2</span>指标定义</div><div class="help-metrics">' +
      (metrics.length ? metrics.map(function (m) {
        return '<div class="help-metric"><b>' + esc(m.label) + '（' + esc(m.unit || '') + '）</b><span>' + esc(m.description || '') + '</span></div>';
      }).join('') : '<div class="empty-inline">指标定义将在连接后端后加载。</div>') +
      '</div></div>';

    html += '<div class="help-section"><div class="help-h"><span class="hn">3</span>QC 状态、评分与交叉校验</div>' +
      '<table class="help-table"><thead><tr><th>状态</th><th>含义</th><th>建议</th></tr></thead><tbody>' +
      '<tr><td><span class="badge ok">通过 ok</span></td><td>未触发警告级 QC 标志，图像质量与跨引擎一致性处于可接受范围。</td><td>可直接用于统计；仍建议抽查原图与分割叠加。</td></tr>' +
      '<tr><td><span class="badge warn">建议复核 review</span></td><td>存在提示级（info）标志，如跨引擎 β 分歧 6–12 pp、边界晶粒比例偏高、片层样本偏少或阶段非初始态提示。</td><td>结合原图、置信度图与交叉校验判断是否需调参或人工修正。</td></tr>' +
      '<tr><td><span class="badge danger">需复核 warn</span></td><td>存在警告级（warn）标志，如低对比/低动态范围、跨引擎 β 分歧 &gt; 12 pp、晶粒数过少/过多等。</td><td>不建议直接用于统计；请复核原图、调整参数或人工修正后重算。</td></tr>' +
      '</tbody></table>' +
      '<p class="help-p" style="margin-top:8px;">质控评分 0–100 为启发式规则综合分（图像质量 + 分割合理性 + 跨引擎一致性），仅用于提示复核优先级，<b>不等同于真值验证</b>。交叉校验在 hybrid 主引擎之外独立运行 GMM K=3 与全局 Otsu，输出 β Dice、总体像素一致率与最大相含量偏差 Δpp。</p>' +
      '<div class="help-note">当前可用引擎：' + esc(engineLabels || 'Hybrid / GMM / Otsu') + '。主分析默认使用形态–灰度混合引擎（hybrid）；GMM 与 Otsu 用于交叉校验，也可在侧栏手动切换以对照。</div></div>';

    html += '<div class="help-section"><div class="help-h"><span class="hn">4</span>图像查看器与人工修正</div><div class="help-grid"><div>' +
      '<ul class="help-list">' +
      '<li><b>图层</b>：原图、分割叠加、纯相图（精确相位色）、晶粒编号（等轴晶粒随机着色）、置信度（越亮越可靠，启发式边界置信度）。</li>' +
      '<li><b>缩放</b>：滚轮以光标为中心缩放；<span class="kbd">+</span>/<span class="kbd">-</span> 缩放；<span class="kbd">0</span> 适应窗口；<span class="kbd">1</span> 1:1 像素；双击适应窗口；拖拽平移。</li>' +
      '<li><b>分屏对比</b>：左侧原图 / 右侧当前图层，拖动中线调整比例；<span class="kbd">Esc</span> 退出修正模式。</li>' +
      '<li><b>比例尺</b>：左下角比例尺按当前缩放动态换算，长度自动取整（0.2 / 0.5 / 1 / 2 / 5 / 10 / 20 / 50 µm 等）。</li>' +
      '</ul></div><div>' +
      '<ul class="help-list">' +
      '<li><b>进入修正</b>：点击卡片右上角“人工修正”。修正模式固定显示纯相图，不透明度 100%。</li>' +
      '<li><b>涂画</b>：选择相位（等轴α / 片层·网篮α / β）与笔刷大小，左键拖拽绘制；画笔直径按图像像素计，并显示对应 µm。</li>' +
      '<li><b>导航</b>：修正模式下用右键或空格+左键拖拽平移，滚轮缩放；<span class="kbd">Ctrl</span>+<span class="kbd">Z</span> 撤销上一笔。</li>' +
      '<li><b>应用与恢复</b>：“应用修正”会把 analysis 尺寸的纯相图 PNG 发送后端全图重算特征并更新产物；“清空改动”仅清空未应用涂画；“恢复自动”清除已应用修正并回到自动结果。</li>' +
      '</ul></div></div>' +
      '<div class="help-note blue">修正标签以精确相位 RGB（等轴α 249,115,22 / 片层·网篮α 59,130,246 / β 16,185,129）绘制；后端按最近邻颜色映射回三相位并全图重算，因此未编辑区域与自动结果保持一致。应用后改动像素占比会记录在 QC 与导出中。</div></div>';

    html += '<div class="help-section"><div class="help-h"><span class="hn">5</span>尺寸 / 统计口径与局限</div><div class="help-grid"><div><ul class="help-list">' +
      '<li><b>二维截面</b>：所有含量为二维面积分数，尺寸/宽度为截面统计量，未做体视学 3D 修正。</li>' +
      '<li><b>等轴α尺寸</b>：ECD = 2√(A/π)；默认剔除接触图像边界的晶粒（边界晶粒仍计入相含量与晶粒总数）。</li>' +
      '<li><b>二次α宽度</b>：二次α掩膜骨架处 2×距离变换局部厚度，按骨架像素统计；不等同于最大内切圆直径或截线宽度。</li>' +
      '<li><b>ASTM G</b>：按等效圆直径估算（G = −6.643856·log10(D_mm) − 3.288），仅供参考，非标准截线法评级。</li>' +
      '<li><b>统计检验</b>：Mann–Whitney U 双侧 + Welch t 双侧 + Cliff\'s δ；样本量小，p 值与效应量仅作探索性参考。</li>' +
      '</ul></div><div><ul class="help-list">' +
      '<li><b>无人工金标准</b>：当前为无监督/半监督物理先验引擎，非像素级真值训练模型；验证方式为全量视觉复核、跨引擎一致性、参数敏感性与统计学合理性。</li>' +
      '<li><b>阶段可比性</b>：p1–p99 归一化抑制阶段间亮度漂移；若成像条件显著变化，建议重新校准 β 阈值并检查交叉校验。</li>' +
      '<li><b>小样本相关性</b>：Spearman/Pearson 仅作探索性线索；α总量 = 等轴α + 二次α，存在结构性相关，不宜过度解读。</li>' +

      '<li><b>后续 AI 路线</b>：预留 ONNX 接口接入 U-Net / DeepLabV3+ / SegFormer / SAM；人工修正结果可作为标注起点。</li>' +
      '</ul></div></div></div>';

    html += '<div class="help-section"><div class="help-h"><span class="hn">6</span>参数建议与注意事项</div>' +
      '<table class="help-table"><thead><tr><th>参数</th><th>默认</th><th>调整建议 / 影响</th></tr></thead><tbody>' +
      '<tr><td>分析引擎</td><td>hybrid</td><td>常规分析使用 hybrid；对照实验可切换 GMM / Otsu，并保持交叉校验开启以观察一致性。</td></tr>' +
      '<tr><td>β 检出灵敏度</td><td>0.00</td><td>范围 −1…+1；正值更积极检出 β（β↑、α↓），每 ±1 约对应阈值 ∓18 归一化灰度级。出现 β 漏检时小幅上调（如 +0.2），过检时下调。</td></tr>' +
      '<tr><td>等轴α最小厚度</td><td>2.4 µm</td><td>等轴晶粒需局部厚度 ≥ 该值；调低会纳入更多细晶/短棒状α，调高则只保留粗大等轴晶。</td></tr>' +
      '<tr><td>最小晶粒面积</td><td>20 µm²</td><td>低于该面积的等轴连通域不视为晶粒；调高可抑制碎小晶粒噪声，但可能漏掉细晶。</td></tr>' +
      '<tr><td>分析分辨率</td><td>2400 px</td><td>2400 为精度/速度平衡；1600–2000 更快，3200 更细但耗时增加。切换分辨率会改变像素级阈值与宽度样本。</td></tr>' +
      '<tr><td>交叉校验</td><td>开启</td><td>额外运行 GMM 与 Otsu；用于 QC 标志与一致性判断，首次批量分析耗时略增。</td></tr>' +
      '<tr><td>高级参数</td><td>弱厚度 0.9 µm / h 0.9 µm / σ 1 px</td><td>一般无需修改。弱厚度门限影响二次α种子；h 影响晶粒合并；平滑 σ 过大会削弱细片层衬度。</td></tr>' +
      '</tbody></table>' +
      '<div class="help-note" style="margin-top:8px;"><b>注意事项：</b>① 组间比较请固定同一套参数，并在报告/导出中保留参数；② 上传图像必须给出正确标尺（视场宽或 µm/px），否则所有 µm 量测失真；③ 带信息栏的 SEM 原图请设置底部裁切（约 13%），干净裁切图保持 0；④ 上传的 TIF 原始 4K/6K 图会按标尺换算并缩放到分析分辨率，原图保留在 data/uploads/；⑤ 导出文件写入 output/exports/，可逐项下载，浏览器可能拦截多文件自动下载；⑥ 本工作台所有指标均由真实图像计算，无外链依赖，离线可用；⑦ 上传“元数据与标尺”中可点击“＋ 新建自定义组织类型”：填写组织名称、简称、二次α名称、标识色与说明后即可选用；自定义类型沿用同一套三相位（等轴α / 二次α / β相）分割算法，仅名称、二次α称呼、配色与分组不同，参与分组均值、阶段趋势、批量对比与导出，组间检验仍固定 EL vs EB；定义保存在 data/tissue_types.json，删除前需先移除使用它的上传样本。</div></div>';


    el.innerHTML = html;
  }
  function openHelp() {
    renderHelp();
    openModal('helpModal');
  }

  /* ============================================================ EVENTS */
  function initViewer() {
    if (state.viewer) return;
    state.viewer = TMSViewer.init({
      onEditingChange: function (editing) {
        updateRefineHeader(state.current);
      },
      onDirtyChange: function (dirty) {
        var db = $('#dirtyBadge');
        if (db) db.classList.toggle('hidden', !dirty);
        var rb = $('#btnResetRefine');
        if (rb) rb.classList.toggle('hidden', !(state.current && state.current.manual && state.current.manual.edited));
      },
      onApply: applyRefine,
      onRetry: function () { analyzeActive({ force: true }); }
    });
  }
  function bindGlobalEvents() {
    if (state.globalBound) return;
    state.globalBound = true;

    // topbar
    $('#btnHelp').addEventListener('click', openHelp);
    $('#btnUploadOpen').addEventListener('click', openUploadModal);
    $('#btnExportOpen').addEventListener('click', openExportModal);

    // source switch
    $('#sourceSwitch').addEventListener('click', function (ev) {
      var b = ev.target.closest('button[data-source]');
      if (!b) return;
      switchSource(b.getAttribute('data-source'));
    });
    $('#btnUploadMore').addEventListener('click', openUploadModal);
    $('#btnClearUploads').addEventListener('click', clearUploads);

    // sidebar selection
    $('#btnSelectAll').addEventListener('click', function () { setSelectionForAll(true); });
    $('#btnSelectNone').addEventListener('click', function () { setSelectionForAll(false); });
    $('#sampleList').addEventListener('click', function (ev) {
      var del = ev.target.closest('[data-del]');
      if (del) { ev.stopPropagation(); deleteUpload(del.getAttribute('data-del')); return; }
      var item = ev.target.closest('.sample-item');
      if (!item) return;
      if (ev.target.closest('.sample-check')) return;
      var id = item.getAttribute('data-id');
      if (id) selectSample(id);
    });
    $('#sampleList').addEventListener('change', function (ev) {
      var cb = ev.target.closest('input[data-check]');
      if (!cb) return;
      ev.stopPropagation();
      toggleSelection(cb.getAttribute('data-check'), cb.checked);
    });
    $('#sampleList').addEventListener('keydown', function (ev) {
      if (ev.key !== 'Enter' && ev.key !== ' ') return;
      var item = ev.target.closest('.sample-item');
      if (!item || ev.target.closest('input,button')) return;
      ev.preventDefault();
      var id = item.getAttribute('data-id');
      if (id) selectSample(id);
    });

    // params
    $('#paramForm').addEventListener('input', onParamFormEvent);
    $('#paramForm').addEventListener('change', onParamFormEvent);
    $('#btnResetParams').addEventListener('click', resetParams);

    // tabs
    $('#viewTabs').addEventListener('click', function (ev) {
      var b = ev.target.closest('button[data-view]');
      if (b) switchView(b.getAttribute('data-view'));
    });

    // viewer header & panels
    $('#btnRefineToggle').addEventListener('click', toggleRefineMode);
    $('#btnResetRefine').addEventListener('click', resetRefine);
    $('#btnGotoQc').addEventListener('click', function () { switchView('qc'); });
    document.addEventListener('click', function (ev) {
      var g = ev.target.closest('[data-goto]');
      if (g) switchView(g.getAttribute('data-goto'));
    });
    $('#grainOnlyValid').addEventListener('change', function (ev) {
      state.grainOnlyValid = !!ev.target.checked;
      if (state.current) renderGrainTable(state.current);
    });
    $('#grainTable').addEventListener('click', function (ev) {
      var th = ev.target.closest('th.sortable');
      if (!th) return;
      var key = th.getAttribute('data-sort');
      if (state.grainSort.key === key) state.grainSort.dir = state.grainSort.dir === 'asc' ? 'desc' : 'asc';
      else state.grainSort = { key: key, dir: ['id', 'border'].indexOf(key) >= 0 ? 'asc' : 'desc' };
      if (state.current) renderGrainTable(state.current);
    });

    // batch chips & table
    ['batchStageChips', 'statsStageChips', 'batchTissueChips', 'statsTissueChips'].forEach(function (id) {
      var el = document.getElementById(id);
      if (el) el.addEventListener('click', onChipClick);
    });
    $('#batchCheckAll').addEventListener('change', function (ev) { setSelectionForAll(!!ev.target.checked); });
    $('#batchTableBody').addEventListener('change', function (ev) {
      var cb = ev.target.closest('input[data-batch-check]');
      if (!cb) return;
      ev.stopPropagation();
      toggleSelection(cb.getAttribute('data-batch-check'), cb.checked);
    });
    $('#batchTableBody').addEventListener('click', function (ev) {
      if (ev.target.closest('input,button,label')) return;
      var tr = ev.target.closest('tr[data-row-id]');
      if (!tr) return;
      locateSample(tr.getAttribute('data-row-id'));
    });
    $('#stageMetricTabs').addEventListener('click', function (ev) {
      var b = ev.target.closest('button[data-metric]');
      if (!b) return;
      state.stageMetric = b.getAttribute('data-metric');
      $$('#stageMetricTabs button').forEach(function (x) { x.classList.toggle('active', x === b); });
      if (state.view === 'batch') renderBatchCharts();
    });

    // stats buttons
    $('#btnStatsSelectAll').addEventListener('click', function () { setSelectionForAll(true); });
    $('#btnStatsSelectNone').addEventListener('click', function () { setSelectionForAll(false); });
    $('#corrModeSwitch').addEventListener('click', function (ev) {
      var b = ev.target.closest('button[data-corr]');
      if (!b) return;
      state.corrMode = b.getAttribute('data-corr') === 'pearson' ? 'pearson' : 'spearman';
      $$('#corrModeSwitch button').forEach(function (x) { x.classList.toggle('active', x === b); });
      renderCorrInsights(state.batch && state.batch.stats);
      if (state.view === 'stats') renderStatsCharts();
    });

    // qc
    $('#btnSensScan').addEventListener('click', runSensitivityScan);

    // modal close (delegated) & confirm
    document.addEventListener('click', function (ev) {
      var c = ev.target.closest('[data-close]');
      if (c) {
        var id = c.getAttribute('data-close');
        if (id === 'confirmModal') settleConfirm(false);
        else closeModal(id);
      }
    });
    $('#confirmOk').addEventListener('click', function () { settleConfirm(true); });
    $('#confirmCancel').addEventListener('click', function () { settleConfirm(false); });

    // upload modal
    bindUploadEvents();
    // export modal
    bindExportEvents();

    // boot retry
    $('#btnBootRetry').addEventListener('click', boot);

    // keyboard esc for modals
    window.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape' && state.modalStack.length) {
        var top = state.modalStack[state.modalStack.length - 1];
        if (top === 'confirmModal') settleConfirm(false);
        else closeModal(top);
      }
    });

    // resize charts
    window.addEventListener('resize', debounce(function () { CH.resizeAll(); }, 140));
    // unhandled rejection safety net (no uncaught promise noise)
    window.addEventListener('unhandledrejection', function (ev) {
      ev.preventDefault();
      var msg = ev.reason && ev.reason.message ? ev.reason.message : '未知错误';
      toast('操作失败：' + msg, 'error', 6500);
    });
  }
  function bindUploadEvents() {
    var dz = $('#dropzone'), input = $('#uploadInput');
    if (!dz || !input) return;
    dz.addEventListener('click', function () { input.click(); });
    dz.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); input.click(); }
    });
    input.addEventListener('change', function () {
      addUploadFiles(input.files);
      input.value = '';
    });
    ['dragenter', 'dragover'].forEach(function (t) {
      dz.addEventListener(t, function (ev) { ev.preventDefault(); ev.stopPropagation(); dz.classList.add('dragover'); });
    });
    ['dragleave', 'dragend'].forEach(function (t) {
      dz.addEventListener(t, function (ev) { ev.preventDefault(); ev.stopPropagation(); dz.classList.remove('dragover'); });
    });
    dz.addEventListener('drop', function (ev) {
      ev.preventDefault(); ev.stopPropagation();
      dz.classList.remove('dragover');
      if (ev.dataTransfer && ev.dataTransfer.files) addUploadFiles(ev.dataTransfer.files);
    });
    document.addEventListener('dragover', function (ev) {
      if (!$('#uploadModal').classList.contains('hidden')) ev.preventDefault();
    });
    document.addEventListener('drop', function (ev) {
      if (!$('#uploadModal').classList.contains('hidden')) ev.preventDefault();
    });

    $('#uploadFileList').addEventListener('click', function (ev) {
      var b = ev.target.closest('[data-uf-del]');
      if (!b || state.uploadBusy) return;
      var uid = Number(b.getAttribute('data-uf-del'));
      state.uploadFiles = state.uploadFiles.filter(function (f) { return f.uid !== uid; });
      renderUploadFiles();
      previewFirstUploadDims();
    });
    $('#btnClearFileList').addEventListener('click', function () {
      if (state.uploadBusy) return;
      state.uploadFiles = [];
      renderUploadFiles();
      var dims = $('#uploadDims'); if (dims) dims.value = '—';
    });
    $('#uploadTissue').addEventListener('change', function () { syncTissueCustomUI(); });
    var btnTissueCustom = $('#btnTissueCustom');
    if (btnTissueCustom) btnTissueCustom.addEventListener('click', openCustomTissuePanel);
    var btnCustomSave = $('#btnCustomTissueSave');
    if (btnCustomSave) btnCustomSave.addEventListener('click', saveCustomTissue);
    var btnCustomCancel = $('#btnCustomTissueCancel');
    if (btnCustomCancel) btnCustomCancel.addEventListener('click', closeCustomTissuePanel);
    var customColor = $('#customTissueColor');
    if (customColor) customColor.addEventListener('input', function () { customColor.dataset.touched = '1'; });
    var customList = $('#uploadCustomTissueList');
    if (customList) customList.addEventListener('click', function (ev) {
      var b = ev.target.closest('[data-tissue-del]');
      if (b) deleteCustomTissue(b.getAttribute('data-tissue-del'));
    });
    ['customTissueLabel', 'customTissueShort', 'customTissueSecondary', 'customTissueDesc'].forEach(function (id) {
      var el = $('#' + id);
      if (el) el.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') { ev.preventDefault(); saveCustomTissue(); } });
    });
    $('#uploadStage').addEventListener('change', function () {
      var wrap = $('#uploadStageCustomWrap');
      var isCustom = $('#uploadStage').value === '__custom__';
      if (wrap) wrap.classList.toggle('hidden', !isCustom);
      if (isCustom && $('#uploadStageCustom')) $('#uploadStageCustom').focus();
    });
    $('#uploadScaleMode').addEventListener('click', function (ev) {
      var b = ev.target.closest('button[data-scale-mode]');
      if (!b) return;
      var next = b.getAttribute('data-scale-mode');
      if (next === state.uploadScaleMode) return;
      state.uploadScale[state.uploadScaleMode] = $('#uploadScaleValue').value;
      state.uploadScaleMode = next;
      updateUploadScaleUI();
    });
    $('#uploadScaleValue').addEventListener('input', function (ev) {
      state.uploadScale[state.uploadScaleMode] = ev.target.value;
    });
    $('#btnUploadSubmit').addEventListener('click', doUpload);
    $('#uploadExistingList').addEventListener('click', function (ev) {
      var b = ev.target.closest('[data-ue-del]');
      if (b) deleteUpload(b.getAttribute('data-ue-del'));
    });
    $('#btnClearUploadsModal').addEventListener('click', clearUploads);
  }
  function bindExportEvents() {
    $('#exportSampleList').addEventListener('change', updateExportSelFromList);
    $('#btnExportSelectAll').addEventListener('click', function () { setExportSelAll(true); });
    $('#btnExportSelectNone').addEventListener('click', function () { setExportSelAll(false); });
    $('#btnExportSubmit').addEventListener('click', runExport);
    $('#btnDownloadAll').addEventListener('click', downloadAllExport);
    $('#btnCopyExportDir').addEventListener('click', function () {
      var dir = (state.exportResult && state.exportResult.dir) || $('#exportDir') && $('#exportDir').textContent;
      if (!dir || dir === '—') { toast('暂无输出目录可复制。', 'warn'); return; }
      copyText(dir).then(function (ok) {
        if (ok) toast('输出目录已复制到剪贴板', 'success', 2400);
        else toast('复制失败，请手动复制：' + dir, 'warn', 4200);
      });
    });
    $('#exportSampleList').addEventListener('click', function (ev) {
      if (ev.target.tagName === 'INPUT') ev.stopPropagation();
    });
  }

  /* ============================================================ BOOT */
  async function boot() {
    if (state.booting) return;
    state.booting = true;
    var bo = $('#bootOverlay'), be = $('#bootError'), bs = $('#bootStatus');
    if (bo) bo.classList.remove('hidden');
    if (be) be.classList.add('hidden');
    if (bs) bs.classList.remove('hidden');
    setBootText('正在连接分析服务…');
    setStatus('正在连接分析服务…', 'busy');
    try {
      var results = await Promise.all([api('/api/health'), api('/api/config')]);
      state.health = results[0];
      state.config = results[1];
      initFormFromConfig();
      state.params = readParamsFromForm();
      state.paramsEpoch = 0;
      state.results = {};
      state.batch = { key: '', items: [], stats: null, errors: [], loading: false, error: null, epoch: -1 };
      state.batchWarmed = false;
      await loadDataset(state.source);
      state.booted = true;
      state.booting = false;
      hideBoot();
      setStatus('分析服务就绪 · 当前 ' + samplesOf().length + ' 图', 'ok');
      initViewer();
      renderAll();
      var s = activeSample();
      if (s) {
        await selectSample(s.id, { first: true });
      } else {
        renderNoSamplesState();
      }
      if (state.view === 'batch' || state.view === 'stats') ensureBatch();
    } catch (err) {
      state.booting = false;
      showBootError(err);
    }
  }
  function initApp() {
    bindGlobalEvents();
    initViewer();
    renderQcStatic();
    renderQcFlow();
    boot();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initApp);
  else initApp();
})();
