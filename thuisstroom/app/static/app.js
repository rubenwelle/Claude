/* ThuisStroom dashboard. Geen bibliotheken nodig: grafieken zijn eenvoudige SVG. */
"use strict";

const $ = (id) => document.getElementById(id);
const NS = "http://www.w3.org/2000/svg";
const TZ = "Europe/Amsterdam";

const state = {
  day: null, // "JJJJ-MM-DD" van de gekozen dag
  rangeDays: 14,
  prices: [],
  priceInfo: null,
  live: null,
};

// ---- opmaak -------------------------------------------------------------

const nf = (d) => new Intl.NumberFormat("nl-NL", { minimumFractionDigits: d, maximumFractionDigits: d });
const f0 = nf(0), f1 = nf(1), f2 = nf(2), f3 = nf(3);
const watt = (w) => (w == null ? "–" : Math.abs(w) >= 1000 ? `${f2.format(w / 1000)} <small>kW</small>` : `${f0.format(w)} <small>W</small>`);
const wattTxt = (w) => (w == null ? "–" : Math.abs(w) >= 1000 ? `${f2.format(w / 1000)} kW` : `${f0.format(w)} W`);
const kwh = (v) => (v == null ? "–" : `${f1.format(v)} kWh`);
const euro = (v) => (v == null ? "–" : `€ ${f2.format(v)}`);
const ppk = (v) => (v == null ? "–" : `€ ${f3.format(v)}`);

const fmtTime = new Intl.DateTimeFormat("nl-NL", { timeZone: TZ, hour: "2-digit", minute: "2-digit" });
const fmtDayLong = new Intl.DateTimeFormat("nl-NL", { timeZone: TZ, weekday: "long", day: "numeric", month: "long" });
const fmtDayShort = new Intl.DateTimeFormat("nl-NL", { timeZone: TZ, weekday: "short", day: "numeric", month: "short" });
const fmtDayNum = new Intl.DateTimeFormat("nl-NL", { timeZone: TZ, day: "numeric" });
const hm = (ts) => fmtTime.format(new Date(ts * 1000));

function localDate(d = new Date()) {
  // "JJJJ-MM-DD" in Nederlandse tijd
  return new Intl.DateTimeFormat("sv-SE", { timeZone: TZ }).format(d);
}
function addDays(iso, n) {
  const d = new Date(iso + "T12:00:00Z");
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}
function dayStartTs(iso) {
  // Middernacht in Nederland als unix-tijd (werkt ook bij zomer/wintertijd).
  const noonUtc = Date.parse(iso + "T12:00:00Z");
  const parts = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, hour: "2-digit", hourCycle: "h23" }).format(new Date(noonUtc));
  const offsetH = Number(parts) - 12;
  return (Date.parse(iso + "T00:00:00Z") - offsetH * 3600 * 1000) / 1000;
}
function dayLabel(iso) {
  const today = localDate();
  if (iso === today) return "vandaag";
  if (iso === addDays(today, -1)) return "gisteren";
  if (iso === addDays(today, 1)) return "morgen";
  return fmtDayLong.format(new Date(iso + "T12:00:00Z"));
}
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

async function getJSON(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return r.json();
}

// ---- SVG-hulpjes ----------------------------------------------------------

function el(name, attrs = {}, parent) {
  const e = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}
function niceTicks(min, max, count = 4) {
  if (min === max) max = min + 1;
  const raw = (max - min) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw);
  const lo = Math.floor(min / step) * step;
  const hi = Math.ceil(max / step) * step;
  const ticks = [];
  for (let v = lo; v <= hi + step / 2; v += step) ticks.push(Math.round(v * 1e6) / 1e6);
  return ticks;
}
function frame(container, pad) {
  container.innerHTML = "";
  const w = container.clientWidth, h = container.clientHeight;
  const svg = el("svg", { viewBox: `0 0 ${w} ${h}`, role: "img" }, container);
  return { svg, w, h, x0: pad.l, x1: w - pad.r, y0: pad.t, y1: h - pad.b };
}
function empty(container, text) {
  container.innerHTML = `<div class="empty">${text}</div>`;
}
function roundedTop(x, y, w, h, r) {
  // Balk met afgeronde bovenkant (of onderkant bij negatieve waarde), vlakke basis.
  r = Math.min(r, w / 2, Math.abs(h));
  if (h >= 0) {
    return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
  }
  const b = y; // y is de basis, h negatief = naar beneden
  return `M${x},${b}V${b - h - r}Q${x},${b - h} ${x + r},${b - h}H${x + w - r}Q${x + w},${b - h} ${x + w},${b - h - r}V${b}Z`;
}

const tip = $("tip");
function showTip(html, evt) {
  tip.innerHTML = html;
  tip.hidden = false;
  const r = tip.getBoundingClientRect();
  let x = evt.clientX + 14, y = evt.clientY + 14;
  if (x + r.width > window.innerWidth - 8) x = evt.clientX - r.width - 14;
  if (y + r.height > window.innerHeight - 8) y = evt.clientY - r.height - 14;
  tip.style.left = `${Math.max(8, x)}px`;
  tip.style.top = `${Math.max(8, y)}px`;
}
const hideTip = () => (tip.hidden = true);
const row = (color, label, value) =>
  `<div class="row"><span>${color ? `<i class="sw" style="--c:${color}"></i>` : ""}${label}</span><span>${value}</span></div>`;

function yAxis(f, ticks, y, fmt) {
  for (const t of ticks) {
    el("line", { class: t === 0 ? "baseline" : "gridline", x1: f.x0, x2: f.x1, y1: y(t), y2: y(t) }, f.svg);
    el("text", { x: f.x0 - 8, y: y(t) + 4, "text-anchor": "end" }, f.svg).textContent = fmt(t);
  }
}
function hourAxis(f, start, end, x, every) {
  for (let t = start; t <= end; t += 3600) {
    const h = Number(fmtTime.format(new Date(t * 1000)).slice(0, 2));
    if (h % every !== 0) continue;
    const label = h === 0 && t !== start ? fmtDayShort.format(new Date(t * 1000)) : `${String(h).padStart(2, "0")}:00`;
    el("text", { x: x(t), y: f.y1 + 16, "text-anchor": "middle" }, f.svg).textContent = label;
  }
}

// ---- grafiek: vermogen ----------------------------------------------------

let powerData = null;
function drawPower() {
  const c = $("power-chart");
  const pts = powerData?.points || [];
  if (!pts.length) return empty(c, "Nog geen metingen voor deze dag.");
  const start = dayStartTs(state.day), end = dayStartTs(addDays(state.day, 1));
  const series = [
    { key: "solar_w", label: "Zon", color: "var(--solar)", get: (p) => p.solar_w },
    { key: "house_w", label: "Huis", color: "var(--house)", get: (p) => p.house_w },
    { key: "net", label: "Net", color: "var(--grid)", get: (p) => (p.import_w == null ? null : p.import_w - (p.export_w || 0)) },
  ];
  const drawOrder = [series[2], series[0], series[1]]; // net onderop, huis bovenop
  let lo = 0, hi = 0;
  for (const p of pts) for (const s of series) {
    const v = s.get(p);
    if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
  }
  const ticks = niceTicks(lo, hi, 4);
  const f = frame(c, { l: 52, r: 12, t: 8, b: 24 });
  const x = (t) => f.x0 + ((t - start) / (end - start)) * (f.x1 - f.x0);
  const y = (v) => f.y1 - ((v - ticks[0]) / (ticks.at(-1) - ticks[0])) * (f.y1 - f.y0);
  yAxis(f, ticks, y, (v) => (Math.abs(ticks.at(-1)) >= 2000 ? `${f1.format(v / 1000)} kW` : `${f0.format(v)} W`));
  hourAxis(f, start, end, x, f.w < 520 ? 6 : 3);

  for (const s of drawOrder) {
    // Lijnstukken; meer dan 3 minuten zonder meting = gat in de lijn.
    const segs = [];
    let cur = null, prev = null;
    for (const p of pts) {
      const v = s.get(p);
      if (v == null) { prev = null; continue; }
      if (prev == null || p.ts - prev > 180) segs.push((cur = []));
      cur.push([x(p.ts), y(v)]);
      prev = p.ts;
    }
    const line = (seg) => seg.map(([a, b], i) => `${i ? "L" : "M"}${a.toFixed(1)},${b.toFixed(1)}`).join("");
    if (s.key === "solar_w") {
      const area = segs.map((seg) => `${line(seg)}L${seg.at(-1)[0].toFixed(1)},${y(0)}L${seg[0][0].toFixed(1)},${y(0)}Z`).join("");
      el("path", { class: "area", d: area, fill: s.color }, f.svg);
    }
    el("path", { class: "line", d: segs.map(line).join(""), stroke: s.color }, f.svg);
  }
  const nowTs = Date.now() / 1000;
  if (nowTs > start && nowTs < end) el("line", { class: "now", x1: x(nowTs), x2: x(nowTs), y1: f.y0, y2: f.y1 }, f.svg);

  // Hover: kruisdraad met waarden.
  const cross = el("line", { class: "cross", y1: f.y0, y2: f.y1, visibility: "hidden" }, f.svg);
  const dots = series.map((s) => el("circle", { class: "dot", r: 4, fill: s.color, visibility: "hidden" }, f.svg));
  const hit = el("rect", { x: f.x0, y: f.y0, width: f.x1 - f.x0, height: f.y1 - f.y0, fill: "transparent" }, f.svg);
  const move = (evt) => {
    const box = f.svg.getBoundingClientRect();
    const px = ((evt.clientX - box.left) / box.width) * f.w;
    const t = start + ((px - f.x0) / (f.x1 - f.x0)) * (end - start);
    let best = pts[0];
    for (const p of pts) if (Math.abs(p.ts - t) < Math.abs(best.ts - t)) best = p;
    if (Math.abs(best.ts - t) > 600) return leave();
    cross.setAttribute("x1", x(best.ts)); cross.setAttribute("x2", x(best.ts));
    cross.setAttribute("visibility", "visible");
    series.forEach((s, i) => {
      const v = s.get(best);
      dots[i].setAttribute("visibility", v == null ? "hidden" : "visible");
      if (v != null) { dots[i].setAttribute("cx", x(best.ts)); dots[i].setAttribute("cy", y(v)); }
    });
    const net = series[2].get(best);
    showTip(
      `<b>${hm(best.ts)}</b>` +
        row("var(--solar)", "Zon", wattTxt(best.solar_w)) +
        row("var(--house)", "Huis", wattTxt(best.house_w)) +
        row("var(--grid)", net != null && net < 0 ? "Teruglevering" : "Afname", wattTxt(net == null ? null : Math.abs(net))),
      evt
    );
  };
  const leave = () => {
    hideTip();
    cross.setAttribute("visibility", "hidden");
    dots.forEach((d) => d.setAttribute("visibility", "hidden"));
  };
  hit.addEventListener("pointermove", move);
  hit.addEventListener("pointerleave", leave);
}

// ---- grafiek: prijzen -------------------------------------------------------

function drawPrices() {
  const c = $("price-chart");
  const pts = state.prices;
  const start = dayStartTs(state.day), mid = dayStartTs(addDays(state.day, 1)), end = dayStartTs(addDays(state.day, 2));
  const tomorrowKnown = pts.some((p) => p.start >= mid);
  if (!pts.length) {
    const err = state.priceInfo?.last_error;
    return empty(c, err ? `Prijzen niet beschikbaar: ${err}` : state.priceInfo?.source === "none" ? "Geen prijsbron ingesteld." : "Nog geen prijzen voor deze dag.");
  }
  const shownEnd = tomorrowKnown ? end : mid;
  const vals = pts.map((p) => p.price).filter((v) => v != null);
  const ticks = niceTicks(Math.min(0, ...vals), Math.max(...vals), 4);
  const f = frame(c, { l: 52, r: 12, t: 20, b: 24 });
  const x = (t) => f.x0 + ((t - start) / (shownEnd - start)) * (f.x1 - f.x0);
  const y = (v) => f.y1 - ((v - ticks[0]) / (ticks.at(-1) - ticks[0])) * (f.y1 - f.y0);
  yAxis(f, ticks, y, (v) => `€ ${f2.format(v)}`);
  hourAxis(f, start, shownEnd, x, tomorrowKnown ? (f.w < 700 ? 12 : 6) : f.w < 520 ? 6 : 3);

  const nowTs = Date.now() / 1000;
  const slotW = x(start + 900) - x(start);
  const gapPx = slotW > 6 ? 2 : slotW > 3 ? 1 : 0.5;
  const barW = Math.max(0.8, Math.min(24, slotW - gapPx));
  const bars = [];
  for (const p of pts) {
    if (p.price == null || p.start >= shownEnd) continue;
    const isNow = nowTs >= p.start && nowTs < p.end;
    const past = p.end <= nowTs;
    const color = isNow ? "var(--price-now)" : p.price < 0 ? "var(--price-neg)" : "var(--price)";
    const bx = x(p.start) + (x(p.end) - x(p.start) - barW) / 2;
    const h = y(0) - y(p.price);
    const d = p.price >= 0 ? roundedTop(bx, y(p.price), barW, h, Math.min(4, barW / 2)) : roundedTop(bx, y(0), barW, h, Math.min(4, barW / 2));
    const b = el("path", { d, fill: color }, f.svg);
    if (past && !isNow) b.style.opacity = "var(--past)";
    bars.push({ p, b });
  }
  if (tomorrowKnown) {
    el("line", { class: "baseline", x1: x(mid), x2: x(mid), y1: f.y0 - 14, y2: f.y1 }, f.svg);
  }
  // Labels: laagste en hoogste prijs per dag (niet bij elke balk).
  for (const [s, e] of [[start, mid], [mid, end]]) {
    const day = pts.filter((p) => p.start >= s && p.start < e && p.price != null);
    if (!day.length) continue;
    const name = s === start ? cap(dayLabel(state.day)) : cap(dayLabel(addDays(state.day, 1)));
    el("text", { x: x(s) + 4, y: f.y0 - 6, class: "lbl" }, f.svg).textContent = name;
    const lo = day.reduce((a, b) => (b.price < a.price ? b : a));
    const hi = day.reduce((a, b) => (b.price > a.price ? b : a));
    for (const [p, above] of [[hi, true], [lo, false]]) {
      const tx = Math.min(Math.max(x(p.start + 450), f.x0 + 30), f.x1 - 30);
      const ty = above ? y(Math.max(p.price, 0)) - 6 : Math.min(y(Math.min(p.price, 0)) + 14, f.y1 - 4);
      if (!above && p.price >= 0) continue; // laagste staat in de tooltip, behalve als die negatief is
      el("text", { x: tx, y: ty, "text-anchor": "middle", class: "lbl" }, f.svg).textContent = `€ ${f2.format(p.price)}`;
    }
  }
  if (nowTs > start && nowTs < shownEnd) el("line", { class: "now", x1: x(nowTs), x2: x(nowTs), y1: f.y0, y2: f.y1 }, f.svg);

  const hit = el("rect", { x: f.x0, y: f.y0, width: f.x1 - f.x0, height: f.y1 - f.y0, fill: "transparent" }, f.svg);
  let active = null;
  hit.addEventListener("pointermove", (evt) => {
    const box = f.svg.getBoundingClientRect();
    const px = ((evt.clientX - box.left) / box.width) * f.w;
    const t = start + ((px - f.x0) / (f.x1 - f.x0)) * (shownEnd - start);
    const hitBar = bars.find(({ p }) => t >= p.start && t < p.end);
    if (active && active !== hitBar) active.b.removeAttribute("stroke");
    if (!hitBar) return hideTip();
    active = hitBar;
    hitBar.b.setAttribute("stroke", "var(--ink)");
    hitBar.b.setAttribute("stroke-width", "1");
    const p = hitBar.p;
    showTip(
      `<b>${cap(dayLabel(localDate(new Date(p.start * 1000))))} ${hm(p.start)}–${hm(p.end)}</b>` +
        row(null, "Jouw prijs", ppk(p.price)) +
        row(null, "Beursprijs", ppk(p.market)) +
        row(null, "Beurs + btw", ppk(p.market_vat)),
      evt
    );
  });
  hit.addEventListener("pointerleave", () => {
    hideTip();
    if (active) active.b.removeAttribute("stroke");
  });
}

function priceTable() {
  const pts = state.prices;
  const rows = pts
    .map((p) => `<tr><td>${fmtDayShort.format(new Date(p.start * 1000))} ${hm(p.start)}</td><td>${ppk(p.price)}</td><td>${ppk(p.market)}</td></tr>`)
    .join("");
  $("price-table").innerHTML = `<thead><tr><th>Kwartier</th><th>Jouw prijs</th><th>Beursprijs</th></tr></thead><tbody>${rows}</tbody>`;
}

const PRICE_NAMES = {
  all_in_vat: "all-in incl. btw (beursprijs + energiebelasting + opslag)",
  all_in: "all-in excl. btw",
  market_vat: "beursprijs incl. btw",
  market: "kale beursprijs",
};

async function loadPrices() {
  try {
    const r = await getJSON(`/api/prices?date=${state.day}&days=2`);
    state.prices = r.points;
    state.priceInfo = r;
    const markup = r.markup ? `, plus € ${f3.format(r.markup)} opslag` : "";
    const tomorrow = addDays(state.day, 1);
    const tomorrowKnown = r.points.some((p) => p.start >= dayStartTs(tomorrow));
    $("price-title").textContent = tomorrowKnown
      ? `Stroomprijs ${dayLabel(state.day)} en ${dayLabel(tomorrow)}`
      : `Stroomprijs ${dayLabel(state.day)}`;
    let sub = `Euro per kWh per kwartier, ${PRICE_NAMES[r.price_type] || r.price_type}${markup}. Bron: ${r.source === "energyzero" ? "EnergyZero" : r.source}.`;
    if (!tomorrowKnown && tomorrow === addDays(localDate(), 1)) sub += " De prijzen voor morgen komen rond 13:00.";
    $("price-sub").textContent = sub;
    renderNowPrice(r.current);
  } catch (e) {
    state.prices = [];
    state.priceInfo = { last_error: e.message };
  }
  drawPrices();
  priceTable();
}

function renderNowPrice(current) {
  $("now-price").innerHTML = current == null ? "–" : `€ ${f3.format(current)}<small>/kWh</small>`;
  const today = state.priceInfo && state.day === localDate()
    ? state.prices.filter((p) => p.start < dayStartTs(addDays(state.day, 1)) && p.price != null)
    : [];
  if (current != null && today.length) {
    const avg = today.reduce((a, p) => a + p.price, 0) / today.length;
    const diff = Math.round(((current - avg) / avg) * 100);
    $("now-price-sub").textContent = diff === 0 ? "Gelijk aan het daggemiddelde" : `${Math.abs(diff)}% ${diff < 0 ? "onder" : "boven"} het daggemiddelde`;
  } else {
    $("now-price-sub").innerHTML = "&nbsp;";
  }
}

// ---- grafiek: per dag ---------------------------------------------------------

let daysData = [];
function drawDays() {
  const c = $("days-chart");
  const data = daysData;
  if (!data.some((d) => d.solar_kwh != null || d.import_kwh != null)) return empty(c, "Nog geen dagen met metingen.");
  const keys = [
    { key: "solar_kwh", label: "Opgewekt", color: "var(--solar)" },
    { key: "import_kwh", label: "Afgenomen", color: "var(--grid)" },
    { key: "export_kwh", label: "Teruggeleverd", color: "var(--export)" },
  ];
  const max = Math.max(1, ...data.flatMap((d) => keys.map((k) => d[k.key] || 0)));
  const ticks = niceTicks(0, max, 4);
  const f = frame(c, { l: 52, r: 12, t: 8, b: 24 });
  const band = (f.x1 - f.x0) / data.length;
  const y = (v) => f.y1 - (v / ticks.at(-1)) * (f.y1 - f.y0);
  yAxis(f, ticks, y, (v) => `${f0.format(v)} kWh`);
  const gap = 2;
  const barW = Math.max(1.5, Math.min(24, (band * 0.72 - gap * 2) / 3));
  const groupW = barW * 3 + gap * 2;
  data.forEach((d, i) => {
    const gx = f.x0 + i * band + (band - groupW) / 2;
    keys.forEach((k, j) => {
      const v = d[k.key];
      if (!v) return;
      el("path", { d: roundedTop(gx + j * (barW + gap), y(v), barW, y(0) - y(v), Math.min(4, barW / 2)), fill: k.color }, f.svg);
    });
    const every = data.length > 20 ? (f.w < 700 ? 5 : 3) : f.w < 520 && data.length > 7 ? 2 : 1;
    if ((data.length - 1 - i) % every === 0) {
      const date = new Date(d.date + "T12:00:00Z");
      const label = data.length > 10 ? fmtDayNum.format(date) : fmtDayShort.format(date);
      el("text", { x: f.x0 + i * band + band / 2, y: f.y1 + 16, "text-anchor": "middle" }, f.svg).textContent = label;
    }
    const hit = el("rect", { x: f.x0 + i * band, y: f.y0, width: band, height: f.y1 - f.y0, fill: "transparent" }, f.svg);
    hit.addEventListener("pointermove", (evt) =>
      showTip(
        `<b>${cap(fmtDayLong.format(new Date(d.date + "T12:00:00Z")))}</b>` +
          keys.map((k) => row(k.color, k.label, kwh(d[k.key]))).join("") +
          row(null, "Verbruikt", kwh(d.house_kwh)) +
          row(null, "Kosten", euro(d.net_cost)),
        evt
      )
    );
    hit.addEventListener("pointerleave", hideTip);
  });
}

function daysTable() {
  const rows = [...daysData]
    .reverse()
    .map((d) => `<tr><td>${fmtDayShort.format(new Date(d.date + "T12:00:00Z"))}</td><td>${kwh(d.solar_kwh)}</td><td>${kwh(d.import_kwh)}</td><td>${kwh(d.export_kwh)}</td><td>${kwh(d.house_kwh)}</td><td>${euro(d.net_cost)}</td></tr>`)
    .join("");
  $("days-table").innerHTML = `<thead><tr><th>Dag</th><th>Opgewekt</th><th>Afgenomen</th><th>Teruggeleverd</th><th>Verbruikt</th><th>Kosten</th></tr></thead><tbody>${rows}</tbody>`;
}

async function loadDays() {
  try {
    const r = await getJSON(`/api/days?end=${state.day}&days=${state.rangeDays}`);
    daysData = r.days;
  } catch {
    daysData = [];
  }
  drawDays();
  daysTable();
  renderTotals(daysData.at(-1));
}

function renderTotals(d) {
  const label = dayLabel(state.day);
  $("tot-title").textContent = `${cap(label)} opgewekt`;
  if (!d) return;
  $("tot-solar").textContent = kwh(d.solar_kwh);
  $("tot-house").textContent = kwh(d.house_kwh);
  $("tot-grid").textContent = d.import_kwh == null ? "–" : `${f1.format(d.import_kwh)} / ${f1.format(d.export_kwh || 0)} kWh`;
  $("tot-self").textContent =
    d.house_kwh ? `${f0.format(Math.max(0, 100 * (1 - (d.import_kwh || 0) / d.house_kwh)))}% uit eigen zon` : " ";
  $("tot-cost").textContent = euro(d.net_cost);
  $("tot-cost-sub").textContent =
    d.net_cost == null ? " " : `${euro(d.import_cost)} afname − ${euro(d.export_revenue)} teruglevering${d.priced ? "" : " (niet alle prijzen bekend)"}`;
}

// ---- vermogen van de dag ---------------------------------------------------------

async function loadPower() {
  const s = dayStartTs(state.day), e = dayStartTs(addDays(state.day, 1));
  try {
    powerData = await getJSON(`/api/history?resolution=minute&start=${s}&end=${e}`);
  } catch {
    powerData = null;
  }
  $("power-title").textContent = `Vermogen ${dayLabel(state.day)}`;
  drawPower();
}

// ---- live ------------------------------------------------------------------------

function renderLive(snap) {
  state.live = snap;
  const solar = snap.solar?.power_w, house = snap.house_power_w, m = snap.meter;
  $("now-solar").innerHTML = watt(solar);
  $("now-solar-sub").textContent = snap.solar?.inverters_reporting ? `${snap.solar.inverters_reporting} omvormers actief` : " ";
  $("now-house").innerHTML = watt(house);
  $("now-house-sub").textContent =
    house && solar != null ? `${f0.format(Math.min(100, (100 * (snap.self_consumption_w || 0)) / house))}% uit eigen zon` : " ";
  if (m) {
    const exporting = m.power_export_w > m.power_import_w;
    $("now-grid-label").textContent = exporting ? "Teruglevering" : "Afname van het net";
    $("now-grid").innerHTML = watt(exporting ? m.power_export_w : m.power_import_w);
    $("now-grid-sub").textContent = `Bijgewerkt ${hm(Date.parse(snap.ts) / 1000)}`;
  } else {
    $("now-grid").textContent = "–";
  }
}

async function loadSources() {
  try {
    const s = await getJSON("/api/sources");
    const list = Object.values(s);
    const bad = list.filter((x) => !x.ok);
    const mock = list.some((x) => x.type === "mock");
    const st = $("status");
    st.className = `status ${bad.length === 0 ? "ok" : bad.length < list.length ? "warn" : "bad"}`;
    st.querySelector("span").textContent = bad.length ? `${bad.map((b) => (b.kind === "solar" ? "Zon" : "Meter")).join(" en ")} geeft geen data` : mock ? "Live (nepdata)" : "Live";
    st.title = bad.map((b) => b.last_error).filter(Boolean).join("\n") || "Alle bronnen werken";
    $("foot-sources").textContent = list.map((x) => `${x.kind === "solar" ? "Zon" : "Meter"}: ${x.type}`).join(" · ");
  } catch {
    $("status").className = "status bad";
    $("status").querySelector("span").textContent = "Geen verbinding met de server";
  }
}

function connectStream() {
  const es = new EventSource("/api/stream");
  es.onmessage = (e) => renderLive(JSON.parse(e.data));
  es.onerror = () => loadSources();
}

// ---- navigatie --------------------------------------------------------------------

function setDay(iso) {
  const today = localDate();
  if (iso > today) iso = today;
  state.day = iso;
  $("day").value = iso;
  $("day").max = today;
  $("next").disabled = iso >= today;
  $("today").disabled = iso === today;
  const url = new URL(location.href);
  if (iso === today) url.searchParams.delete("dag");
  else url.searchParams.set("dag", iso);
  history.replaceState(null, "", url);
  return Promise.all([loadPower(), loadPrices(), loadDays()]);
}

$("prev").onclick = () => setDay(addDays(state.day, -1));
$("next").onclick = () => setDay(addDays(state.day, 1));
$("today").onclick = () => setDay(localDate());
$("day").onchange = (e) => e.target.value && setDay(e.target.value);
document.querySelectorAll(".seg button").forEach((b) => {
  b.onclick = () => {
    document.querySelectorAll(".seg button").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    state.rangeDays = Number(b.dataset.days);
    loadDays();
  };
});

let resizeTimer;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => { drawPower(); drawPrices(); drawDays(); }, 150);
});

(async function init() {
  const wanted = new URLSearchParams(location.search).get("dag");
  await setDay(wanted && /^\d{4}-\d{2}-\d{2}$/.test(wanted) ? wanted : localDate());
  loadSources();
  getJSON("/api/now").then(renderLive).catch(() => {});
  connectStream();
  // Grafieken en prijzen elke minuut bijwerken; na middernacht door naar de nieuwe dag.
  let lastToday = localDate();
  setInterval(() => {
    const today = localDate();
    if (today !== lastToday && state.day === lastToday) { lastToday = today; setDay(today); return; }
    lastToday = today;
    if (state.day === today) { loadPower(); loadPrices(); loadDays(); }
    loadSources();
  }, 60000);
})();
