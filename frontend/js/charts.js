/* ==========================================================================
 * Ti-Microstructure Studio — ECharts builders (local echarts.min.js only)
 * ========================================================================== */
(function () {
  'use strict';

  var FONT = '"Segoe UI", "Microsoft YaHei", "PingFang SC", system-ui, sans-serif';
  var C = {
    eq: '#f97316', sec: '#3b82f6', beta: '#10b981',
    el: '#d97706', eb: '#2563eb',
    text: '#334155', muted: '#64748b', faint: '#94a3b8', axis: '#cbd5e1', grid: '#eef2f7',
    hybrid: '#2563eb', gmm: '#8b5cf6', otsu: '#94a3b8'
  };

  function esc(v) {
    return String(v === null || v === undefined ? '' : v)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function isNum(v) { return v !== null && v !== undefined && v !== '' && isFinite(Number(v)); }
  function fmt(v, d) {
    if (!isNum(v)) return '—';
    var n = Number(v);
    return n.toFixed(d == null ? 2 : d);
  }
  function fmtAuto(v, unit) {
    if (!isNum(v)) return '—';
    var n = Number(v);
    var d = Math.abs(n) < 1 ? 2 : (Math.abs(n) < 10 ? 2 : 1);
    return n.toFixed(d);
  }
  function mix(hex, withHex, ratio) {
    function hex2rgb(h) {
      h = String(h).replace('#', '');
      if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
      return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
    }
    var a = hex2rgb(hex), b = hex2rgb(withHex);
    var r = Math.round(a[0] + (b[0] - a[0]) * ratio);
    var g = Math.round(a[1] + (b[1] - a[1]) * ratio);
    var bl = Math.round(a[2] + (b[2] - a[2]) * ratio);
    return 'rgb(' + r + ',' + g + ',' + bl + ')';
  }
  function niceRange(values, opts) {
    opts = opts || {};
    var vals = values.filter(isNum).map(Number);
    if (!vals.length) return {};
    var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
    if (lo === hi) {
      var d = Math.abs(lo) || 1;
      lo -= d * 0.15; hi += d * 0.15;
    }
    var span = hi - lo;
    var pad = span * (opts.pad == null ? 0.14 : opts.pad);
    var min = lo - pad, max = hi + pad;
    if (opts.clampMin != null) min = Math.max(opts.clampMin, min);
    if (opts.clampMax != null) max = Math.min(opts.clampMax, max);
    if (opts.pretty) {
      var step = Math.pow(10, Math.floor(Math.log(span / 4) / Math.LN10));
      var err = (span / 4) / step;
      if (err >= 7.5) step *= 10; else if (err >= 3.5) step *= 5; else if (err >= 1.5) step *= 2;
      min = Math.floor(min / step) * step;
      max = Math.ceil(max / step) * step;
    }
    return { min: min, max: max };
  }
  function jitter(i, n) {
    var slots = Math.min(Math.max(n, 1), 7);
    var k = i % slots;
    var step = slots > 1 ? 0.28 / (slots - 1) : 0;
    return -0.14 + k * step; // within [-0.14, 0.14]
  }

  /* ------------------------------------------------------------ shared */
  function tooltipBase(extra) {
    return Object.assign({
      trigger: 'item',
      backgroundColor: 'rgba(15, 23, 42, 0.94)',
      borderColor: 'rgba(255, 255, 255, 0.14)',
      borderWidth: 1,
      padding: [8, 10],
      textStyle: { color: '#f8fafc', fontSize: 11.5, fontFamily: FONT },
      extraCssText: 'border-radius:10px;box-shadow:0 12px 28px rgba(15,23,42,.28);max-width:300px;white-space:normal;',
      confine: true
    }, extra || {});
  }
  function makeToolbox(name, opts) {
    opts = opts || {};
    var feat = {
      saveAsImage: {
        title: '保存图片', name: name, pixelRatio: 2, backgroundColor: '#ffffff',
        emphasis: { iconStyle: { borderColor: '#2563eb' } }
      }
    };
    if (opts.zoom) {
      feat.dataZoom = { title: { zoom: '区域缩放', back: '还原缩放' }, emphasis: { iconStyle: { borderColor: '#2563eb' } } };
      feat.restore = { title: '还原', emphasis: { iconStyle: { borderColor: '#2563eb' } } };
    }
    return {
      right: 4, top: 0, itemSize: 12, itemGap: 7,
      iconStyle: { borderColor: '#94a3b8', borderWidth: 1.2 },
      emphasis: { iconStyle: { borderColor: '#2563eb' } },
      feature: feat
    };
  }
  function axisBase(extra) {
    return Object.assign({
      axisLine: { lineStyle: { color: C.axis } },
      axisTick: { show: false },
      axisLabel: { color: C.muted, fontSize: 10, fontFamily: FONT },
      splitLine: { lineStyle: { color: C.grid, type: 'dashed' } },
      nameTextStyle: { color: C.faint, fontSize: 9.5, fontFamily: FONT }
    }, extra || {});
  }
  function row(color, k, v) {
    return '<div style="display:flex;align-items:center;justify-content:space-between;gap:14px;font-size:11px;line-height:1.7;">' +
      '<span style="color:#cbd5e1;">' + (color ? '<i style="display:inline-block;width:7px;height:7px;border-radius:50%;background:' + color + ';margin-right:5px;"></i>' : '') + esc(k) + '</span>' +
      '<span style="color:#fff;font-weight:600;font-variant-numeric:tabular-nums;">' + v + '</span></div>';
  }
  function tip(title, rowsHtml, foot) {
    return '<div style="min-width:128px;">' +
      (title ? '<div style="font-weight:700;font-size:11.5px;margin-bottom:4px;color:#fff;">' + title + '</div>' : '') +
      rowsHtml +
      (foot ? '<div style="margin-top:5px;padding-top:4px;border-top:1px solid rgba(255,255,255,.12);font-size:9.5px;color:#94a3b8;line-height:1.55;">' + foot + '</div>' : '') +
      '</div>';
  }

  var registry = [];
  function getChart(dom) {
    if (!dom) return null;
    var inst = echarts.getInstanceByDom(dom);
    if (!inst) {
      inst = echarts.init(dom, null, { renderer: 'canvas' });
      registry.push(dom);
    }
    return inst;
  }
  function setOpt(dom, option) {
    var inst = getChart(dom);
    if (!inst) return null;
    try { inst.setOption(option, true); } catch (err) { /* keep page alive; console not polluted */ }
    return inst;
  }
  function disposeWithin(el) {
    if (!el) return;
    Array.prototype.forEach.call(el.querySelectorAll('.chart'), function (d) {
      try {
        var inst = echarts.getInstanceByDom(d);
        if (inst) inst.dispose();
      } catch (err) { /* noop */ }
    });
  }
  function resizeAll() {
    Array.prototype.forEach.call(document.querySelectorAll('.chart'), function (d) {
      try {
        var inst = echarts.getInstanceByDom(d);
        if (inst && d.offsetParent !== null && d.clientWidth > 0) inst.resize();
      } catch (err) { /* noop */ }
    });
  }
  function resizeChart(dom) {
    if (!dom) return;
    try {
      var inst = echarts.getInstanceByDom(dom);
      if (inst && dom.clientWidth > 0) inst.resize();
    } catch (err) { /* noop */ }
  }

  /* ------------------------------------------------------------ error bars */
  function errorBarItem(color) {
    return function (params, api) {
      var cs = params.coordSys;
      if (!cs) return null;
      var xv = api.value(0), mean = api.value(1), sd = api.value(2);
      if (!isNum(mean)) return null;
      var sdv = isNum(sd) ? Number(sd) : 0;
      var x = api.coord([xv, 0])[0];
      var y = api.coord([xv, mean])[1];
      var yLo = api.coord([xv, mean - sdv])[1];
      var yHi = api.coord([xv, mean + sdv])[1];
      var top = Math.max(cs.y, Math.min(yLo, yHi));
      var bot = Math.min(cs.y + cs.height, Math.max(yLo, yHi));
      if (bot < top) { var t = top; top = bot; bot = t; }
      var cap = 5.5;
      var children = [];
      if (bot - top > 1) {
        children.push({ type: 'line', shape: { x1: x, y1: top, x2: x, y2: bot }, style: { stroke: color, lineWidth: 1.6, opacity: 0.95 } });
        children.push({ type: 'line', shape: { x1: x - cap, y1: top, x2: x + cap, y2: top }, style: { stroke: color, lineWidth: 1.6, opacity: 0.95 } });
        children.push({ type: 'line', shape: { x1: x - cap, y1: bot, x2: x + cap, y2: bot }, style: { stroke: color, lineWidth: 1.6, opacity: 0.95 } });
      }
      children.push({ type: 'line', shape: { x1: x - cap - 1, y1: y, x2: x + cap + 1, y2: y }, style: { stroke: color, lineWidth: 2.5 } });
      return { type: 'group', children: children };
    };
  }

  /* ============================================================ 1. histogram */
  function histogram(dom, opts) {
    var edges = opts.edges || [];
    var counts = opts.counts || [];
    if (edges.length < 2 || !counts.length) return false;
    var color = opts.color || C.eq;
    var digits = opts.digits == null ? 1 : opts.digits;
    var unit = opts.unit || 'µm';
    var total = counts.reduce(function (a, b) { return a + Number(b || 0); }, 0);
    var maxC = Math.max.apply(null, counts.concat([1]));
    var light = mix(color, '#ffffff', 0.45);
    var data = counts.map(function (c, i) { return [edges[i], edges[i + 1], Number(c || 0)]; });
    var markers = [];
    if (isNum(opts.mean)) markers.push({ xAxis: Number(opts.mean) });
    var option = {
      animationDuration: 520,
      animationEasing: 'cubicOut',
      textStyle: { fontFamily: FONT },
      grid: { left: 8, right: 26, top: 32, bottom: 8, containLabel: true },
      tooltip: tooltipBase({
        trigger: 'item',
        formatter: function (p) {
          var v = p.value || [];
          var c = Number(v[2]) || 0;
          var pct = total > 0 ? (c / total * 100) : 0;
          return tip(
            '区间 ' + fmt(v[0], digits) + ' – ' + fmt(v[1], digits) + ' ' + unit,
            row(color, opts.countLabel || '数量', '<b>' + c + '</b> ' + (opts.countUnit || '')) +
            row(null, '占比', fmt(pct, 1) + '%'),
            opts.note || ('共 ' + total + ' ' + (opts.countUnit || '个样本') + '；区间左闭右开')
          );
        }
      }),
      toolbox: makeToolbox(opts.name || 'histogram', { zoom: false }),
      xAxis: axisBase({
        type: 'value', min: edges[0], max: edges[edges.length - 1],
        name: opts.xName || '', nameLocation: 'end', nameGap: 6,
        axisLabel: { color: C.muted, fontSize: 9.5, fontFamily: FONT, formatter: function (v) { return fmt(v, digits); } },
        splitLine: { show: false }
      }),
      yAxis: axisBase({
        type: 'value', min: 0, max: maxC + (maxC > 4 ? 1 : 0), minInterval: 1,
        axisLine: { show: false }, axisLabel: { color: C.muted, fontSize: 9.5, fontFamily: FONT, formatter: function (v) { return Math.round(v); } }
      }),
      series: [
        {
          type: 'custom', name: opts.seriesName || '数量', data: data,
          encode: { x: [0, 1], y: 2 }, z: 2,
          renderItem: function (params, api) {
            var cs = params.coordSys;
            if (!cs) return null;
            var x0 = api.coord([api.value(0), 0])[0];
            var x1 = api.coord([api.value(1), 0])[0];
            var yBase = cs.y + cs.height;
            var yTop = api.coord([api.value(0), api.value(2)])[1];
            var rx = Math.max(x0 + 0.7, cs.x);
            var rw = Math.min(x1 - 0.7, cs.x + cs.width) - rx;
            var ry = Math.max(yTop, cs.y);
            var rh = yBase - ry;
            if (rw <= 0.5 || rh < 0.6) return null;
            var r = Math.min(3.2, rw / 2);
            return {
              type: 'rect',
              shape: { x: rx, y: ry, width: rw, height: rh, r: [r, r, 0, 0] },
              style: {
                fill: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                  { offset: 0, color: light }, { offset: 1, color: color }
                ])
              }
            };
          }
        },
        {
          type: 'line', name: '__mean__', data: [[Number(opts.mean), 0]], silent: true, symbol: 'none',
          lineStyle: { opacity: 0 }, itemStyle: { opacity: 0 }, z: 1, tooltip: { show: false },
          markLine: {
            symbol: 'none', silent: true, animation: false,
            lineStyle: { color: '#475569', type: 'dashed', width: 1.2 },
            label: {
              show: true, position: 'insideEndTop', formatter: opts.meanLabel || ('均值 ' + fmt(opts.mean, 2) + ' ' + unit),
              color: '#475569', fontSize: 9, fontFamily: FONT, backgroundColor: 'rgba(255,255,255,.92)',
              padding: [2, 4], borderRadius: 4
            },
            data: markers
          }
        }
      ]
    };
    setOpt(dom, option);
    return true;
  }

  /* ============================================================ 2. phase stacked bar */
  function phaseStacked(dom, items, ctx) {
    if (!items || !items.length) return false;
    var labels = items.map(function (r) { return (r.sample.short_name || r.sample.field || r.sample.id) + '·' + (r.sample.stage_key || r.sample.stage); });
    function vals(key) {
      return items.map(function (r) {
        var pf = r.analysis.phase_fractions || {};
        return isNum(pf[key]) ? Number(pf[key]) : 0;
      });
    }
    var eqD = vals('equiaxed_alpha'), secD = vals('secondary_alpha'), betaD = vals('beta');
    var secLabel = (ctx && ctx.secondaryLabel) || '片层/网篮α';
    var option = {
      animationDuration: 520,
      textStyle: { fontFamily: FONT },
      color: [C.eq, C.sec, C.beta],
      grid: { left: 8, right: 10, top: 40, bottom: 8, containLabel: true },
      legend: {
        top: 0, left: 0, itemGap: 10, itemWidth: 9, itemHeight: 9, icon: 'roundRect',
        textStyle: { color: C.muted, fontSize: 10, fontFamily: FONT },
        data: ['等轴α', secLabel, 'β相']
      },
      tooltip: tooltipBase({
        trigger: 'axis',
        axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(37,99,235,.06)' } },
        formatter: function (ps) {
          if (!ps || !ps.length) return '';
          var i = ps[0].dataIndex;
          var s = items[i] && items[i].sample;
          var pf = (items[i] && items[i].analysis.phase_fractions) || {};
          if (!s) return '';
          return tip(
            esc(s.name || s.id),
            row(C.eq, '等轴α', fmt(pf.equiaxed_alpha, 2) + '%') +
            row(C.sec, secLabel, fmt(pf.secondary_alpha, 2) + '%') +
            row(C.beta, 'β相', fmt(pf.beta, 2) + '%') +
            row(null, 'α相总量', fmt(pf.alpha_total, 2) + '%'),
            esc((s.tissue_label || '') + ' · ' + (s.stage || ''))
          );
        }
      }),
      toolbox: makeToolbox('phase_composition', { zoom: true }),
      xAxis: axisBase({
        type: 'category', data: labels,
        axisLabel: { color: C.muted, fontSize: 9.5, fontFamily: FONT, interval: 0, rotate: 38, margin: 9 },
        axisTick: { show: false },
        splitLine: { show: false }
      }),
      yAxis: axisBase({
        type: 'value', min: 0, max: 100, interval: 25,
        axisLine: { show: false },
        axisLabel: { color: C.muted, fontSize: 9.5, fontFamily: FONT, formatter: '{value}%' }
      }),
      series: [
        { name: '等轴α', type: 'bar', stack: 'total', barWidth: '48%', data: eqD, itemStyle: { color: C.eq, borderRadius: [0, 0, 2, 2] }, emphasis: { focus: 'series' } },
        { name: secLabel, type: 'bar', stack: 'total', barWidth: '48%', data: secD, itemStyle: { color: C.sec }, emphasis: { focus: 'series' } },
        { name: 'β相', type: 'bar', stack: 'total', barWidth: '48%', data: betaD, itemStyle: { color: C.beta, borderRadius: [3, 3, 0, 0] }, emphasis: { focus: 'series' } }
      ]
    };
    setOpt(dom, option);
    return true;
  }

  /* ============================================================ 3. scatter ECD vs width */
  function ecdWidthScatter(dom, items, ctx) {
    if (!items || !items.length) return false;
    var tissueOrder = (ctx && ctx.tissueOrder) || ['equiaxed_lamellar', 'equiaxed_basketweave'];
    var stageOrder = (ctx && ctx.stageOrder) || ['初始态', '阶段一', '阶段二'];
    var tissueColors = { equiaxed_lamellar: C.el, equiaxed_basketweave: C.eb };
    var tissueLabels = {};
    ((ctx && ctx.tissueTypes) || []).forEach(function (t) {
      tissueLabels[t.value] = t.label;
      if (t.color) tissueColors[t.value] = t.color;
    });
    var symbols = ['circle', 'diamond', 'triangle', 'rect', 'pin', 'arrow'];
    var series = [];
    var seenStages = stageOrder.slice();
    items.forEach(function (r) {
      var st = r.sample.stage || '';
      if (seenStages.indexOf(st) < 0) seenStages.push(st);
    });
    tissueOrder.forEach(function (tt) {
      seenStages.forEach(function (st, si) {
        var pts = [];
        items.forEach(function (r) {
          var s = r.sample;
          if (s.tissue_type !== tt || (s.stage || '') !== st) return;
          var stt = r.analysis.equiaxed_alpha && r.analysis.equiaxed_alpha.stats;
          var w = r.analysis.secondary_alpha && r.analysis.secondary_alpha.width;
          var x = stt && Number(stt.mean_ecd_um);
          var y = w && Number(w.mean_um);
          if (!isNum(x) || !isNum(y) || x <= 0 || y <= 0) return;
          pts.push({
            value: [x, y], short: s.short_name || s.field || s.id, name: s.name || s.id, id: s.id,
            tissue: s.tissue_label || tt, stage: s.stage || st,
            eqPct: r.analysis.phase_fractions.equiaxed_alpha,
            secPct: r.analysis.phase_fractions.secondary_alpha,
            betaPct: r.analysis.phase_fractions.beta,
            grainN: stt && stt.count
          });
        });
        if (!pts.length) return;
        series.push({
          name: (tissueLabels[tt] || tt) + ' · ' + st,
          type: 'scatter', symbol: symbols[si % symbols.length], symbolSize: 11,
          itemStyle: { color: tissueColors[tt] || C.eb, borderColor: '#fff', borderWidth: 1.6, opacity: 0.92 },
          label: { show: true, position: 'top', distance: 5, formatter: function (p) { return p.data.short; }, color: C.muted, fontSize: 9, fontFamily: FONT },
          emphasis: { scale: 1.4, label: { show: true, color: '#0f172a', fontWeight: 700, fontSize: 10 } },
          data: pts,
          z: 3
        });
      });
    });
    if (!series.length) return false;
    var option = {
      animationDuration: 500,
      textStyle: { fontFamily: FONT },
      grid: { left: 14, right: 22, top: 32, bottom: 64, containLabel: true },
      legend: {
        bottom: 0, left: 'center', type: 'scroll', itemGap: 11, itemWidth: 10, itemHeight: 10,
        textStyle: { color: C.muted, fontSize: 9.5, fontFamily: FONT },
        pageIconColor: C.muted, pageTextStyle: { color: C.muted, fontSize: 9 }
      },
      tooltip: tooltipBase({
        trigger: 'item',
        formatter: function (p) {
          var d = p.data || {};
          if (!d.id) return '';
          return tip(esc(d.name),
            row('#d97706', '组织 / 阶段', esc((d.tissue || '') + ' · ' + (d.stage || ''))) +
            row(C.eq, '等轴α ECD', '<b>' + fmt(p.value[0], 2) + '</b> µm') +
            row(C.sec, '二次α宽度', '<b>' + fmt(p.value[1], 2) + '</b> µm') +
            row(null, '等轴α / 二次α / β', fmt(d.eqPct, 1) + ' / ' + fmt(d.secPct, 1) + ' / ' + fmt(d.betaPct, 1) + '%'),
            '有效晶粒 n=' + (d.grainN == null ? '—' : d.grainN));
        }
      }),
      toolbox: makeToolbox('ecd_vs_width', { zoom: true }),
      xAxis: axisBase({
        type: 'value', scale: true,
        name: '等轴α平均 ECD (µm)', nameLocation: 'middle', nameGap: 25,
        axisLabel: { color: C.muted, fontSize: 9.5, fontFamily: FONT, formatter: function (v) { return fmt(v, 1); } }
      }),
      yAxis: axisBase({
        type: 'value', scale: true,
        name: '二次α平均宽度 (µm)', nameLocation: 'middle', nameGap: 34,
        axisLabel: { color: C.muted, fontSize: 9.5, fontFamily: FONT, formatter: function (v) { return fmt(v, 2); } }
      }),
      series: series
    };
    setOpt(dom, option);
    return true;
  }

  /* ============================================================ 4. stage evolution */
  function stageEvolution(dom, stats, metric, ctx) {
    if (!stats || !stats.stage_trends || !stats.stage_trends.length) return false;
    var stageOrder = (ctx && ctx.stageOrder) || ['初始态', '阶段一', '阶段二'];
    var stageSet = [];
    stageOrder.forEach(function (s) { stageSet.push(s); });
    stats.stage_trends.forEach(function (tr) {
      (tr.stages || []).forEach(function (st) { if (stageSet.indexOf(st.stage) < 0) stageSet.push(st.stage); });
    });
    var stages = stageSet.filter(function (s) {
      return stats.stage_trends.some(function (tr) { return (tr.stages || []).some(function (x) { return x.stage === s; }); });
    });
    if (!stages.length) return false;
    var xIndex = {};
    stages.forEach(function (s, i) { xIndex[s] = i; });
    var tissueColors = { equiaxed_lamellar: C.el, equiaxed_basketweave: C.eb };
    ((ctx && ctx.tissueTypes) || []).forEach(function (t) { if (t.color) tissueColors[t.value] = t.color; });
    var series = [];
    var legendData = [];
    var yVals = [];
    var unit = metric.unit || '';
    var digits = unit === '%' ? 1 : 2;
    stats.stage_trends.forEach(function (tr) {
      var color = tissueColors[tr.tissue_type] || C.muted;
      var lineData = [], errData = [], pts = [];
      (tr.stages || []).forEach(function (st) {
        var m = (st.metrics || {})[metric.key];
        if (!m || !isNum(m.mean)) return;
        var idx = xIndex[st.stage];
        if (idx == null) return;
        var mean = Number(m.mean);
        var sd = isNum(m.std) ? Number(m.std) : 0;
        lineData.push([idx, mean]);
        errData.push([idx, mean, sd]);
        yVals.push(mean + sd, mean - sd);
        pts.push({
          value: [idx, mean],
          info: { tissue: tr.label || tr.tissue_type, stage: st.stage, mean: mean, sd: sd, n: m.n != null ? m.n : st.n, unit: unit, metric: metric.label }
        });
      });
      if (!pts.length) return;
      legendData.push(tr.label || tr.tissue_type);
      series.push({
        type: 'custom', name: tr.label || tr.tissue_type, data: errData,
        encode: { x: 0, y: 1 }, silent: true, z: 1, tooltip: { show: false }, renderItem: errorBarItem(color)
      });
      series.push({
        type: 'line', name: tr.label || tr.tissue_type, data: lineData, symbol: 'none', silent: true,
        lineStyle: { color: color, width: 2.4 }, emphasis: { disabled: true }, z: 2, tooltip: { show: false }
      });
      series.push({
        type: 'scatter', name: tr.label || tr.tissue_type, data: pts, symbol: 'circle', symbolSize: 9,
        itemStyle: { color: color, borderColor: '#fff', borderWidth: 1.6 }, z: 3,
        emphasis: { scale: 1.45, itemStyle: { borderColor: '#0f172a', borderWidth: 1.2 } }
      });
    });
    if (!series.length) return false;
    var yr = niceRange(yVals, { pad: 0.16, clampMin: unit === '%' ? 0 : null, pretty: true });
    var option = {
      animationDuration: 500,
      textStyle: { fontFamily: FONT },
      grid: { left: 10, right: 28, top: 42, bottom: 22, containLabel: true },
      legend: {
        top: 0, left: 0, itemGap: 14, itemWidth: 14, itemHeight: 8, icon: 'roundRect',
        textStyle: { color: C.muted, fontSize: 10, fontFamily: FONT }, data: legendData
      },
      tooltip: tooltipBase({
        trigger: 'item',
        formatter: function (p) {
          var info = p.data && p.data.info;
          if (!info) return '';
          return tip(esc(info.tissue) + ' · ' + esc(info.stage),
            row('#64748b', '均值 ± SD', '<b>' + fmt(info.mean, digits) + ' ± ' + fmt(info.sd, digits) + '</b> ' + esc(info.unit)) +
            row(null, '样本数 n', info.n == null ? '—' : info.n),
            esc(info.metric) + '；误差棒 = ±1 SD，仅作描述性汇总。');
        }
      }),
      toolbox: makeToolbox('stage_evolution_' + metric.key, { zoom: true }),
      xAxis: axisBase({
        type: 'value', min: -0.42, max: stages.length - 0.58, interval: 1,
        axisLabel: { color: C.text, fontSize: 10.5, fontFamily: FONT, fontWeight: 600, formatter: function (v) { return stages[Math.round(v)] || ''; } },
        axisTick: { show: false }, splitLine: { show: false }, axisPointer: { show: false }
      }),
      yAxis: axisBase({
        type: 'value', min: yr.min, max: yr.max,
        name: unit === '%' ? '%' : 'µm', nameLocation: 'end', nameGap: 8,
        axisLine: { show: false },
        axisLabel: { color: C.muted, fontSize: 9.5, fontFamily: FONT, formatter: function (v) { return fmt(v, unit === '%' ? 0 : 1); } }
      }),
      series: series
    };
    setOpt(dom, option);
    return true;
  }

  /* ============================================================ 5. group compare mini */
  function groupCompare(dom, cfg) {
    // cfg: {metric:{key,label,unit}, el:{label,color,mean,sd,n,points:[{id,name,short,value}]}, eb:{...}, digits}
    var el = cfg.el || {}, eb = cfg.eb || {};
    var unit = cfg.metric.unit || '';
    var digits = cfg.digits == null ? (unit === '%' ? 1 : 2) : cfg.digits;
    var series = [];
    var yVals = [];
    function addPoints(group, xBase) {
      var pts = group.points || [];
      var data = pts.map(function (pt, i) {
        yVals.push(pt.value);
        return { value: [xBase + jitter(i, pts.length), pt.value], short: pt.short, name: pt.name, id: pt.id, group: group === el ? 'EL' : 'EB', groupLabel: group.label };
      });
      if (!data.length) return;
      series.push({
        type: 'scatter', name: 'pts_' + (group === el ? 'el' : 'eb'), data: data, symbol: 'circle', symbolSize: 8,
        itemStyle: { color: group.color, borderColor: '#fff', borderWidth: 1.2, opacity: 0.9 },
        emphasis: { scale: 1.4, itemStyle: { borderColor: '#0f172a', borderWidth: 1 } }, z: 4
      });
    }
    addPoints(el, 0);
    addPoints(eb, 1);
    function addErr(group, xBase, key) {
      if (!isNum(group.mean)) return;
      var sd = isNum(group.sd) ? Number(group.sd) : 0;
      yVals.push(Number(group.mean) + sd, Number(group.mean) - sd);
      series.push({
        type: 'custom', name: 'err_' + key, silent: false, z: 2,
        data: [{ value: [xBase, Number(group.mean), sd], n: group.n, label: group.label, color: group.color, mean: group.mean, sd: sd }],
        encode: { x: 0, y: 1 }, renderItem: errorBarItem(group.color)
      });
    }
    addErr(el, 0, 'el');
    addErr(eb, 1, 'eb');
    if (!series.length) return false;
    var yr = niceRange(yVals, { pad: 0.16, clampMin: unit === '%' ? 0 : null, pretty: true });
    var option = {
      animationDuration: 420,
      textStyle: { fontFamily: FONT },
      grid: { left: 6, right: 12, top: 24, bottom: 4, containLabel: true },
      toolbox: makeToolbox('group_compare_' + cfg.metric.key, { zoom: false }),
      tooltip: tooltipBase({
        trigger: 'item',
        formatter: function (p) {
          var d = p.data || {};
          if (p.seriesType === 'custom') {
            var g = d.label || '';
            var v = p.value || [];
            return tip(esc(g), row(d.color, cfg.metric.label, '<b>' + fmt(v[1], digits) + ' ± ' + fmt(v[2], digits) + '</b> ' + esc(unit)) + row(null, '样本数 n', d.n == null ? '—' : d.n), '误差棒 = 均值 ± 1 SD');
          }
          return tip(esc(d.name || d.short || ''),
            row(d.group === 'EL' ? C.el : C.eb, d.groupLabel || d.group, '<b>' + fmt(p.value[1], digits) + '</b> ' + esc(unit)),
            esc(cfg.metric.label) + ' · 单样本');
        }
      }),
      xAxis: axisBase({
        type: 'value', min: -0.58, max: 1.58, interval: 1,
        axisLabel: { color: C.text, fontSize: 11, fontFamily: FONT, fontWeight: 600, formatter: function (v) { return v === 0 ? 'EL' : (v === 1 ? 'EB' : ''); } },
        axisTick: { show: false }, splitLine: { show: false }, axisPointer: { show: false }
      }),
      yAxis: axisBase({
        type: 'value', min: yr.min, max: yr.max,
        name: unit === '%' ? '%' : 'µm', nameLocation: 'end', nameGap: 6,
        axisLine: { show: false }, splitNumber: 3,
        axisLabel: { color: C.muted, fontSize: 9, fontFamily: FONT, formatter: function (v) { return fmt(v, Math.abs(v) >= 10 ? 0 : 1); } }
      }),
      series: series
    };
    setOpt(dom, option);
    return true;
  }

  /* ============================================================ 6. correlation heatmap */
  function corrHeatmap(dom, stats, mode, ctx) {
    var corr = stats && stats.correlations;
    if (!corr || !corr.metrics || !corr.metrics.length) return false;
    var metrics = corr.metrics;
    var mat = mode === 'pearson' ? corr.pearson : corr.spearman;
    if (!mat || !mat.length) return false;
    var pmat = corr.p_spearman || [];
    var shortMap = (ctx && ctx.shortLabels) || {};
    var labels = metrics.map(function (m) { return shortMap[m.key] || m.label || m.key; });
    var data = [];
    for (var i = 0; i < metrics.length; i++) {
      for (var j = 0; j < metrics.length; j++) {
        var v = mat[i] && mat[i][j];
        if (!isNum(v)) {
          data.push({ value: [j, i, 0], __missing: true, label: { formatter: '—', color: '#94a3b8', fontSize: 10 }, itemStyle: { opacity: 0.25 } });
        } else {
          var val = Math.round(Number(v) * 1000) / 1000;
          data.push({ value: [j, i, val], label: { color: Math.abs(val) > 0.62 ? '#ffffff' : '#334155' } });
        }
      }
    }
    var option = {
      animationDuration: 380,
      textStyle: { fontFamily: FONT },
      grid: { left: 74, right: 18, top: 8, bottom: 70 },
      toolbox: makeToolbox('correlation_' + (mode || 'spearman'), { zoom: false }),
      tooltip: tooltipBase({
        trigger: 'item',
        formatter: function (p) {
          var v = p.value || [];
          var mi = metrics[v[1]], mj = metrics[v[0]];
          if (!mi || !mj) return '';
          var r = v[2];
          var sp = pmat[v[1]] && pmat[v[1]][v[0]];
          var pear = corr.pearson && corr.pearson[v[1]] && corr.pearson[v[1]][v[0]];
          var body = '';
          if (v[0] === v[1]) {
            body = row(null, '自相关', '1.000');
          } else {
            body += row(mode === 'pearson' ? '#2563eb' : '#dc2626', (mode === 'pearson' ? 'Pearson r' : 'Spearman ρ'), '<b>' + fmt(mode === 'pearson' ? pear : r, 3) + '</b>');
            body += row(null, 'Spearman ρ', fmt(r, 3));
            body += row(null, 'Spearman p', isNum(sp) ? (Number(sp) < 0.001 ? '<0.001' : fmt(sp, 3)) : '—');
            body += row(null, 'Pearson r', fmt(pear, 3));
          }
          return tip(esc(mi.label || mi.key) + ' × ' + esc(mj.label || mj.key), body,
            'n = ' + (stats.n_samples == null ? '—' : stats.n_samples) + '；小样本相关系数仅作探索性线索。');
        }
      }),
      xAxis: {
        type: 'category', data: labels, position: 'bottom',
        axisLine: { show: false }, axisTick: { show: false }, splitLine: { show: false },
        axisLabel: { color: C.text, fontSize: 10, fontFamily: FONT, interval: 0, margin: 8 }
      },
      yAxis: {
        type: 'category', data: labels, inverse: true,
        axisLine: { show: false }, axisTick: { show: false }, splitLine: { show: false },
        axisLabel: { color: C.text, fontSize: 10, fontFamily: FONT, interval: 0, margin: 8 }
      },
      visualMap: {
        min: -1, max: 1, calculable: true, orient: 'horizontal', left: 'center', bottom: 2,
        itemWidth: 11, itemHeight: 130, precision: 2,
        text: ['+1 正相关', '−1 负相关'],
        textStyle: { color: C.muted, fontSize: 9, fontFamily: FONT },
        inRange: { color: ['#1d4ed8', '#93c5fd', '#f1f5f9', '#fca5a5', '#dc2626'] },
        handleStyle: { borderColor: '#64748b' }
      },
      series: [{
        type: 'heatmap', data: data,
        label: { show: true, formatter: function (p) { return p.data && p.data.__missing ? '—' : fmt(p.value[2], 2); }, fontSize: 10, fontWeight: 600, fontFamily: FONT },
        itemStyle: { borderColor: '#ffffff', borderWidth: 2, borderRadius: 4 },
        emphasis: { itemStyle: { borderColor: '#0f172a', borderWidth: 1.6 } },
        progressive: 0, animation: true
      }]
    };
    setOpt(dom, option);
    return true;
  }

  /* ============================================================ 7. cross-check grouped bars */
  function crossCheckBar(dom, engines) {
    if (!engines || !engines.length) return false;
    var cats = ['β相', '等轴α', '二次α'];
    var option = {
      animationDuration: 450,
      textStyle: { fontFamily: FONT },
      grid: { left: 8, right: 10, top: 42, bottom: 8, containLabel: true },
      legend: {
        top: 0, left: 0, itemGap: 10, itemWidth: 9, itemHeight: 9, icon: 'roundRect',
        textStyle: { color: C.muted, fontSize: 10, fontFamily: FONT }
      },
      tooltip: tooltipBase({
        trigger: 'axis',
        axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(37,99,235,.06)' } },
        formatter: function (ps) {
          if (!ps || !ps.length) return '';
          var idx = ps[0].dataIndex;
          var rowsHtml = '';
          var foot = '';
          ps.forEach(function (p) {
            var e = engines[p.seriesIndex] || {};
            rowsHtml += row(e.color, e.label, '<b>' + fmt(p.value, 2) + '%</b>');
            if (idx === 0 && e.dice != null) {
              foot += esc(e.label) + '：β Dice ' + fmt(e.dice, 2) + ' · 总体一致率 ' + fmt(e.agreement, 1) + '%' + (e.isMain ? '（主引擎）' : '') + '<br>';
            }
          });
          return tip(cats[idx] + ' 含量 · 跨引擎对比', rowsHtml, foot);
        }
      }),
      toolbox: makeToolbox('engine_cross_check', { zoom: true }),
      xAxis: axisBase({ type: 'category', data: cats, axisLabel: { color: C.text, fontSize: 11, fontFamily: FONT, fontWeight: 600 }, splitLine: { show: false } }),
      yAxis: axisBase({ type: 'value', min: 0, max: 100, axisLine: { show: false }, axisLabel: { color: C.muted, fontSize: 9.5, fontFamily: FONT, formatter: '{value}%' } }),
      series: engines.map(function (e) {
        return {
          name: e.label, type: 'bar', barGap: '14%', barCategoryGap: '34%',
          itemStyle: { color: e.color, borderRadius: [3, 3, 0, 0], opacity: e.dim ? 0.72 : 1 },
          data: [e.beta, e.eq, e.sec],
          emphasis: { focus: 'series' }
        };
      })
    };
    setOpt(dom, option);
    return true;
  }

  /* ============================================================ 8. sensitivity scan */
  function sensitivityChart(dom, rows) {
    if (!rows || !rows.length) return false;
    var sorted = rows.slice().sort(function (a, b) { return a.s - b.s; });
    var cats = sorted.map(function (r) { return (r.s > 0 ? '+' : '') + r.s.toFixed(1) + (r.s === 0 ? ' 默认' : (r.s > 0 ? ' 积极' : ' 保守')); });
    var series = [
      { name: 'β相 %', key: 'beta', color: C.beta },
      { name: '等轴α %', key: 'eq', color: C.eq },
      { name: '二次α %', key: 'sec', color: C.sec }
    ].map(function (s) {
      return {
        name: s.name, type: 'line', smooth: false, symbol: 'circle', symbolSize: 7,
        lineStyle: { width: 2.3, color: s.color }, itemStyle: { color: s.color, borderColor: '#fff', borderWidth: 1.4 },
        data: sorted.map(function (r) { return isNum(r[s.key]) ? Number(Number(r[s.key]).toFixed(2)) : null; }),
        emphasis: { focus: 'series', scale: 1.4 }
      };
    });
    var vals = [];
    sorted.forEach(function (r) { [r.beta, r.eq, r.sec].forEach(function (v) { if (isNum(v)) vals.push(v); }); });
    var yr = niceRange(vals, { pad: 0.12, clampMin: 0, clampMax: 100 });
    var option = {
      animationDuration: 420,
      textStyle: { fontFamily: FONT },
      grid: { left: 8, right: 16, top: 42, bottom: 8, containLabel: true },
      legend: { top: 0, left: 0, itemGap: 10, itemWidth: 14, itemHeight: 7, icon: 'roundRect', textStyle: { color: C.muted, fontSize: 9.5, fontFamily: FONT } },
      tooltip: tooltipBase({
        trigger: 'axis',
        axisPointer: { type: 'line', lineStyle: { color: '#cbd5e1', type: 'dashed' } },
        formatter: function (ps) {
          if (!ps || !ps.length) return '';
          var r = sorted[ps[0].dataIndex];
          if (!r) return '';
          return tip('β 灵敏度 ' + (r.s > 0 ? '+' : '') + r.s.toFixed(1),
            row(C.beta, 'β相', '<b>' + fmt(r.beta, 2) + '%</b>') +
            row(C.eq, '等轴α', fmt(r.eq, 2) + '%') +
            row(C.sec, '二次α', fmt(r.sec, 2) + '%') +
            row(null, '等轴尺寸 / 二次宽度', fmt(r.ecd, 2) + ' µm / ' + fmt(r.width, 2) + ' µm'),
            '当前样本实测；其余参数固定。');
        }
      }),
      toolbox: makeToolbox('beta_sensitivity', { zoom: false }),
      xAxis: axisBase({ type: 'category', data: cats, splitLine: { show: false }, axisLabel: { color: C.text, fontSize: 10, fontFamily: FONT, fontWeight: 600 } }),
      yAxis: axisBase({ type: 'value', min: yr.min, max: yr.max, axisLine: { show: false }, axisLabel: { color: C.muted, fontSize: 9.5, fontFamily: FONT, formatter: '{value}%' } }),
      series: series
    };
    setOpt(dom, option);
    return true;
  }

  window.TMSCharts = {
    C: C,
    histogram: histogram,
    phaseStacked: phaseStacked,
    ecdWidthScatter: ecdWidthScatter,
    stageEvolution: stageEvolution,
    groupCompare: groupCompare,
    corrHeatmap: corrHeatmap,
    crossCheckBar: crossCheckBar,
    sensitivityChart: sensitivityChart,
    disposeWithin: disposeWithin,
    resizeAll: resizeAll,
    resizeChart: resizeChart,
    fmt: fmt,
    esc: esc
  };
})();
