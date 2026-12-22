"use strict";
// 兩種 canvas 圖：走勢圖（K 棒 / 折線 / 色帶 / 十字游標）與直方圖。顏色取自 CSS 變數，換主題會重畫。
const redraws = new Set();
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

document.addEventListener("themechange", () => redraws.forEach((r) => r()));

function makeCanvas(height) {
  const canvas = document.createElement("canvas");
  canvas.style.width = "100%";
  canvas.style.height = height + "px";
  canvas.style.display = "block";
  return canvas;
}

function context(canvas, height) {
  const w = canvas.clientWidth, dpr = window.devicePixelRatio || 1;
  if (!w) return null;                       // 分頁沒顯示時寬度是 0，ResizeObserver 之後會再叫一次
  canvas.width = w * dpr;
  canvas.height = height * dpr;
  const g = canvas.getContext("2d");
  g.scale(dpr, dpr);
  g.font = "11px system-ui, sans-serif";
  return { g, w };
}

function axisText(v) {
  const a = Math.abs(v);
  if (a >= 1e8) return (v / 1e8).toFixed(1) + "億";
  if (a >= 1e4) return (v / 1e4).toFixed(a >= 1e6 ? 0 : 1) + "萬";
  return a >= 100 ? v.toFixed(0) : v.toFixed(2);
}

/* opts: { x: 標籤陣列, series: [{name, y, color, width, dash}], candles: {o,h,l,c}, volume, bands: [{lo, hi, alpha}],
           height, readout: (i) => 文字 } */
function lineChart(opts) {
  const height = opts.height || 260;
  const canvas = makeCanvas(height);
  const readout = el("div", { class: "muted num readout" });
  const legend = el("div", { class: "legend" }, ...opts.series.filter((s) => s.name).map((s) => {
    const item = el("span", { class: "muted" }, el("i"), s.name);
    item.firstChild.style.background = `var(${s.color})`;
    return item;
  }));
  const PAD_R = 52, PAD_B = 18, PAD_T = 6;
  let cursor = -1;

  function draw() {
    const c = context(canvas, height);
    if (!c) return;
    const { g, w } = c, n = opts.x.length, plotW = w - PAD_R;
    const volH = opts.volume ? Math.round(height * 0.17) : 0;
    const plotH = height - PAD_B - PAD_T - volH;
    const all = [];
    const push = (a) => a && a.forEach((v) => isNum(v) && all.push(v));
    opts.series.forEach((s) => push(s.y));
    if (opts.candles) { push(opts.candles.h); push(opts.candles.l); }
    (opts.bands || []).forEach((b) => { push(b.lo); push(b.hi); });
    if (!all.length || n < 2) return;
    let lo = Math.min(...all), hi = Math.max(...all);
    const pad = (hi - lo || Math.abs(hi) || 1) * 0.05;
    lo = lo >= 0 ? Math.max(0, lo - pad) : lo - pad;      // 價格與金額不會是負的
    hi += pad;
    const step = plotW / n;
    const X = (i) => (i + 0.5) * step;
    const Y = (v) => PAD_T + (1 - (v - lo) / (hi - lo)) * plotH;

    g.strokeStyle = css("--border"); g.fillStyle = css("--muted"); g.lineWidth = 1;
    for (let k = 0; k <= 3; k++) {
      const v = lo + ((hi - lo) * k) / 3, y = Math.round(Y(v)) + 0.5;
      g.beginPath(); g.moveTo(0, y); g.lineTo(plotW, y); g.stroke();
      g.textAlign = "left"; g.textBaseline = k === 3 ? "top" : "middle";
      g.fillText(axisText(v), plotW + 4, y);
    }
    g.textBaseline = "bottom";
    [[0, "left"], [Math.floor(n / 2), "center"], [n - 1, "right"]].forEach(([i, align]) => {
      g.textAlign = align;
      g.fillText(opts.x[i], align === "left" ? 0 : align === "right" ? plotW : X(i), height);
    });

    (opts.bands || []).forEach((b) => {
      g.globalAlpha = b.alpha; g.fillStyle = css("--accent");
      g.beginPath();
      b.hi.forEach((v, i) => (i ? g.lineTo(X(i), Y(v)) : g.moveTo(X(i), Y(v))));
      for (let i = n - 1; i >= 0; i--) g.lineTo(X(i), Y(b.lo[i]));
      g.fill(); g.globalAlpha = 1;
    });

    if (opts.volume) {
      const max = Math.max(...opts.volume.filter(isNum), 1), base = height - PAD_B;
      opts.volume.forEach((v, i) => {
        g.fillStyle = css(!opts.candles || opts.candles.c[i] >= opts.candles.o[i] ? "--up" : "--down");
        g.globalAlpha = 0.45;
        g.fillRect(X(i) - step * 0.35, base - (v / max) * (volH - 4), Math.max(step * 0.7, 0.6), (v / max) * (volH - 4));
      });
      g.globalAlpha = 1;
    }

    if (opts.candles) {
      const { o, h, l, c: cl } = opts.candles;
      for (let i = 0; i < n; i++) {
        g.strokeStyle = g.fillStyle = css(cl[i] >= o[i] ? "--up" : "--down");
        g.beginPath(); g.moveTo(X(i), Y(h[i])); g.lineTo(X(i), Y(l[i])); g.stroke();
        const top = Y(Math.max(o[i], cl[i]));
        g.fillRect(X(i) - step * 0.35, top, Math.max(step * 0.7, 1), Math.max(Y(Math.min(o[i], cl[i])) - top, 1));
      }
    }

    opts.series.forEach((s) => {
      g.strokeStyle = css(s.color); g.lineWidth = s.width || 1.4; g.setLineDash(s.dash ? [6, 4] : []);
      g.beginPath();
      let pen = false;
      s.y.forEach((v, i) => {
        if (!isNum(v)) { pen = false; return; }
        if (pen) g.lineTo(X(i), Y(v)); else g.moveTo(X(i), Y(v));
        pen = true;
      });
      g.stroke();
    });
    g.setLineDash([]); g.lineWidth = 1;

    (opts.markers || []).forEach((m) => {                  // 買賣點：買 = 線下方的紅三角、賣 = 線上方的綠三角
      const v = opts.series[0].y[m.i];
      if (!isNum(v)) return;
      const up = m.type === "buy", y = Y(v) + (up ? 6 : -6), d = up ? 7 : -7;
      g.fillStyle = css(up ? "--up" : "--down");
      g.beginPath(); g.moveTo(X(m.i), y); g.lineTo(X(m.i) - 5, y + d); g.lineTo(X(m.i) + 5, y + d); g.fill();
    });

    const i = cursor >= 0 && cursor < n ? cursor : n - 1;
    if (cursor >= 0) {
      g.strokeStyle = css("--muted");
      g.beginPath(); g.moveTo(X(i), PAD_T); g.lineTo(X(i), height - PAD_B); g.stroke();
    }
    readout.textContent = opts.readout ? opts.readout(i) : "";
  }

  const move = (e) => {
    const box = canvas.getBoundingClientRect();
    cursor = Math.min(opts.x.length - 1, Math.max(0, Math.floor(((e.clientX - box.left) / (box.width - PAD_R)) * opts.x.length)));
    draw();
  };
  canvas.addEventListener("pointermove", move);
  canvas.addEventListener("pointerdown", move);
  canvas.addEventListener("pointerleave", () => { cursor = -1; draw(); });
  return wrapChart(canvas, draw, legend, readout);
}

/* hist: { lo, hi, values, base }（比例）；marks: [{v, color}] */
function histChart(hist, marks = [], height = 170) {
  const canvas = makeCanvas(height);
  function draw() {
    const c = context(canvas, height);
    if (!c) return;
    const { g, w } = c, n = hist.values.length, plotH = height - 18;
    const max = Math.max(...hist.values, ...(hist.base || []), 0.001);
    const step = w / n;
    const X = (v) => ((v - hist.lo) / (hist.hi - hist.lo)) * w;
    g.fillStyle = css("--accent"); g.globalAlpha = 0.6;
    hist.values.forEach((v, i) => g.fillRect(i * step + 1, plotH - (v / max) * (plotH - 4), step - 2, (v / max) * (plotH - 4)));
    g.globalAlpha = 1;
    if (hist.base) {
      g.strokeStyle = css("--sub"); g.setLineDash([3, 3]);
      hist.base.forEach((v, i) => g.strokeRect(i * step + 1, plotH - (v / max) * (plotH - 4), step - 2, (v / max) * (plotH - 4)));
      g.setLineDash([]);
    }
    marks.forEach((m) => {
      if (!isNum(m.v) || m.v < hist.lo || m.v > hist.hi) return;
      g.strokeStyle = css(m.color); g.lineWidth = 2;
      g.beginPath(); g.moveTo(X(m.v), 0); g.lineTo(X(m.v), plotH); g.stroke(); g.lineWidth = 1;
    });
    g.fillStyle = css("--muted"); g.textBaseline = "bottom";
    g.textAlign = "left"; g.fillText((hist.lo * 100).toFixed(0) + "%", 0, height);
    g.textAlign = "right"; g.fillText((hist.hi * 100).toFixed(0) + "%", w, height);
    if (hist.lo < 0 && hist.hi > 0) { g.textAlign = "center"; g.fillText("0%", X(0), height); }
  }
  return wrapChart(canvas, draw);
}

function wrapChart(canvas, draw, ...extra) {
  const box = el("div", { class: "chart" }, ...extra, canvas);
  const redraw = () => (box.isConnected ? draw() : redraws.delete(redraw));
  new ResizeObserver(() => box.isConnected && draw()).observe(canvas);
  redraws.add(redraw);
  return box;
}
