// Page behaviour. Everything here is progressive: the content is in the HTML,
// this file adds motion and the interactive verifier.
import { nodeName, phrase, phraseLegs, verifyRoute } from "./verifier.mjs";

const root = document.documentElement;
const $ = (id) => document.getElementById(id);
const NS = "http://www.w3.org/2000/svg";
const reduce = matchMedia("(prefers-reduced-motion: reduce)");
const lang = () => root.dataset.lang || "ru";
const tr = (ru, en) => (lang() === "en" ? en : ru);
// Numbers in text: a decimal comma in Russian, a point in English. SVG path
// coordinates keep toFixed, they are not text.
const num = (v, dec = 1) => {
  const s = Number(v).toFixed(dec);
  return lang() === "ru" ? s.replace(".", ",") : s;
};
// Made-up place names in the data are Russian; English readers get them in English.
const PLACE = [
  [/^Склад/, "Depot"],
  [/^Клиент (\d+)/, "Customer $1"],
  [/^Поставщик (\d+)/, "Supplier $1"],
  [/\(условн\.\)/, "(made-up)"],
];
const place = (label) => (lang() === "en" ? PLACE.reduce((s, [re, to]) => s.replace(re, to), String(label)) : String(label));
// Units of the load dimensions: short after a number, full in a column header.
const UNITS = {
  kg: [["кг", "kg"], ["кг", "kg"]],
  m3: [["м³", "m³"], ["м³", "m³"]],
  pallets: [["пал.", "pal."], ["паллеты", "pallets"]],
};
const unit = (d, header = false) => {
  const u = UNITS[d];
  return u ? tr(...u[header ? 1 : 0]) : d;
};
const svgEl = (name, attrs = {}, parent) => {
  const el = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  if (parent) parent.appendChild(el);
  return el;
};
const store = {
  get: (k) => { try { return localStorage.getItem(k); } catch { return null; } },
  set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* private mode */ } },
};
const rerender = [];

/* ---------- language and theme ---------- */
function setLang(next) {
  root.dataset.lang = next;
  root.lang = next;
  const btn = $("lang");
  btn.textContent = next === "ru" ? "EN" : "RU";
  // The accessible name starts with the visible label (WCAG 2.5.3, label in name).
  btn.setAttribute("aria-label", next === "ru" ? "EN: switch language to English" : "RU: переключить язык на русский");
  $("theme").setAttribute("aria-label", next === "ru" ? "Тема: светлая или тёмная" : "Theme: light or dark");
  $("menu").setAttribute("aria-label", next === "ru" ? "Разделы" : "Sections");
  document.title = next === "ru"
    ? "SynAPS-MobiRoute — маршрутизация смешанного парка"
    : "SynAPS-MobiRoute — routing for a mixed fleet";
  // Canonical URL and description follow the language, so each version is
  // indexed as itself (the hreflang links in the head name both).
  const canonical = document.querySelector('link[rel="canonical"]');
  if (canonical) canonical.href = canonical.href.split("?")[0] + (next === "en" ? "?lang=en" : "");
  const desc = document.querySelector('meta[name="description"]');
  if (desc) {
    desc.dataset.ru ??= desc.content;
    desc.content = next === "en" ? desc.dataset.en : desc.dataset.ru;
  }
  // Accessible names follow the language too: the Russian name is the markup's
  // own aria-label, the English one waits in data-aria-en.
  document.querySelectorAll("[data-aria-en]").forEach((el) => {
    el.dataset.ariaRu ??= el.getAttribute("aria-label");
    el.setAttribute("aria-label", next === "en" ? el.dataset.ariaEn : el.dataset.ariaRu);
  });
  // The slides follow the language: the Russian or the English file.
  document.querySelectorAll("[data-href-en]").forEach((el) => {
    el.dataset.hrefRu ??= el.getAttribute("href");
    el.setAttribute("href", next === "en" ? el.dataset.hrefEn : el.dataset.hrefRu);
  });
  store.set("mr-lang", next);
  rerender.forEach((fn) => fn());
}
// Theme and language switch with a cross-fade where the browser supports
// view transitions and the reader has not asked for less motion.
const transition = (fn) =>
  document.startViewTransition && !reduce.matches ? document.startViewTransition(fn) : fn();
$("lang").addEventListener("click", () => transition(() => setLang(lang() === "ru" ? "en" : "ru")));
$("theme").addEventListener("click", () => transition(() => {
  const dark = root.dataset.theme
    ? root.dataset.theme === "dark"
    : matchMedia("(prefers-color-scheme: dark)").matches;
  root.dataset.theme = dark ? "light" : "dark";
  store.set("mr-theme", root.dataset.theme);
}));
if (store.get("mr-theme")) root.dataset.theme = store.get("mr-theme");

/* ---------- reveal, counters, scroll progress, card spotlight ---------- */
const seen = new WeakSet();
function countUp(el) {
  // The target is read on every frame: measured data may replace the static
  // number while the animation runs.
  const dec = Number(el.dataset.dec || 0);
  const suf = () => (lang() === "en" && el.dataset.sufEn !== undefined ? el.dataset.sufEn : el.dataset.suf || "");
  const paint = (k) => {
    const value = (Number(el.dataset.count) * k).toFixed(dec);
    el.textContent = (el.dataset.pre || "") + (lang() === "ru" ? value.replace(".", ",") : value) + suf();
  };
  el._final = () => paint(1);
  if (reduce.matches) return paint(1);
  const t0 = performance.now();
  const tick = (t) => {
    const k = Math.min(1, (t - t0) / 1400);
    paint(1 - (1 - k) ** 4);
    if (k < 1) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}
const onReveal = new Map();
// Threshold 0, not a share of the element: a block taller than about five
// screens (the capabilities table on a phone) never shows a fixed share of
// itself, and would stay transparent for good.
const io = new IntersectionObserver((entries) => {
  for (const e of entries) {
    if (!e.isIntersecting) continue;
    e.target.classList.add("in");
    io.unobserve(e.target);
    if (seen.has(e.target)) continue;
    seen.add(e.target);
    e.target.querySelectorAll("[data-count]").forEach(countUp);
    onReveal.get(e.target)?.();
  }
}, { threshold: 0, rootMargin: "0px 0px -10% 0px" });
const reveals = [...document.querySelectorAll(".reveal")];
reveals.forEach((el) => {
  const r = el.getBoundingClientRect();
  if (r.top < innerHeight && r.bottom > 0) el.classList.add("in");
});
root.classList.add("anim");
reveals.forEach((el) => io.observe(el));
rerender.push(() => document.querySelectorAll("[data-count]").forEach((el) => el._final?.()));

const progress = document.createElement("div");
progress.className = "progress";
progress.setAttribute("aria-hidden", "true");
document.body.prepend(progress);
// The capsule turns to dark glass while it floats over the dark hero.
const nav = document.querySelector(".nav");
const heroBox = $("top");
const paintTone = () => {
  const box = nav.firstElementChild.getBoundingClientRect();
  if (heroBox.getBoundingClientRect().bottom > box.top + box.height / 2) nav.dataset.tone = "dark";
  else delete nav.dataset.tone;
};
paintTone();
let ticking = false;
const onScroll = () => {
  if (ticking) return;
  ticking = true;
  requestAnimationFrame(() => {
    const max = document.documentElement.scrollHeight - innerHeight;
    progress.style.transform = `scaleX(${max > 0 ? scrollY / max : 0})`;
    paintTone();
    ticking = false;
  });
};
addEventListener("scroll", onScroll, { passive: true });
addEventListener("resize", onScroll, { passive: true });

/* ---------- the menu of sections on narrow screens ---------- */
const menuBtn = $("menu");
const setMenu = (open) => {
  nav.classList.toggle("open", open);
  menuBtn.setAttribute("aria-expanded", String(open));
};
menuBtn.addEventListener("click", () => setMenu(!nav.classList.contains("open")));
$("nav-links").addEventListener("click", (e) => { if (e.target.closest("a")) setMenu(false); });
addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || !nav.classList.contains("open")) return;
  setMenu(false);
  menuBtn.focus();
});
document.addEventListener("click", (e) => { if (!nav.contains(e.target)) setMenu(false); });
matchMedia("(min-width: 1121px)").addEventListener("change", (e) => { if (e.matches) setMenu(false); });

/* ---------- the menu marks the section being read ---------- */
const navLinks = [...document.querySelectorAll(".links a[href^='#']")];
const spy = new IntersectionObserver((entries) => {
  for (const e of entries) {
    if (!e.isIntersecting) continue;
    for (const a of navLinks) {
      if (a.getAttribute("href") === `#${e.target.id}`) a.setAttribute("aria-current", "true");
      else a.removeAttribute("aria-current");
    }
  }
}, { rootMargin: "-40% 0px -55% 0px" });
document.querySelectorAll("main > section[id], main > header[id]").forEach((sec) => spy.observe(sec));

document.querySelectorAll(".card, .ba, .insight").forEach((card) => {
  card.addEventListener("pointermove", (e) => {
    const r = card.getBoundingClientRect();
    card.style.setProperty("--mx", `${e.clientX - r.left}px`);
    card.style.setProperty("--my", `${e.clientY - r.top}px`);
  });
});

// Copy: the label says what happened. Where the clipboard is refused, the text
// is selected instead, so the system's own copy command takes it.
document.querySelectorAll("[data-copy]").forEach((btn) => {
  const label = btn.innerHTML;
  btn.addEventListener("click", async () => {
    const source = $(btn.dataset.copy);
    try {
      await navigator.clipboard.writeText(source.textContent);
      btn.textContent = tr("Скопировано", "Copied");
    } catch {
      getSelection().selectAllChildren(source);
      btn.textContent = tr("Выделено", "Selected");
    }
    setTimeout(() => { btn.innerHTML = label; }, 1600);
  });
});

/* ---------- tables that stack on phones keep their roles ---------- */
// CSS turns rows of a .stack table into cards on narrow screens; display: grid
// drops the table semantics in some browsers, so the roles are set explicitly.
document.querySelectorAll("table.stack").forEach((table) => {
  table.setAttribute("role", "table");
  table.querySelectorAll("thead, tbody").forEach((g) => g.setAttribute("role", "rowgroup"));
  table.querySelectorAll("tr").forEach((row) => row.setAttribute("role", "row"));
  table.querySelectorAll("th[scope=col]").forEach((c) => c.setAttribute("role", "columnheader"));
  table.querySelectorAll("th[scope=row]").forEach((c) => c.setAttribute("role", "rowheader"));
  table.querySelectorAll("td").forEach((c) => c.setAttribute("role", "cell"));
});

/* ---------- decorative motion rests off screen ---------- */
// The rotating rim of a stage stops when the stage leaves the screen, so an idle
// page does not restyle it on every frame.
const stageIo = new IntersectionObserver((entries) => {
  for (const e of entries) e.target.classList.toggle("off", !e.isIntersecting);
});
document.querySelectorAll(".stage").forEach((el) => stageIo.observe(el));

/* ---------- SVG text stays legible on small screens ---------- */
// A map scales with its card. On a phone its labels would shrink with it, so
// each label is set back to at least `min` CSS pixels, from the size in the
// markup. Charts with axes are drawn at the width they get instead.
function fitText(svg) {
  const vb = svg.viewBox.baseVal;
  const w = svg.getBoundingClientRect().width;
  if (!vb || !vb.width || !w) return;
  const k = vb.width / w; // user units per CSS pixel
  const min = Number(svg.dataset.minFs || 11);
  svg.querySelectorAll("text").forEach((t) => {
    t.dataset.fs ??= t.getAttribute("font-size") || "12";
    const base = Number(t.dataset.fs);
    t.style.fontSize = base / k < min ? `${min * k}px` : "";
  });
}
const legibleRo = new ResizeObserver((entries) => entries.forEach((e) => fitText(e.target)));
const legible = (svg, min = 11) => {
  svg.dataset.minFs = String(min);
  fitText(svg);
  legibleRo.observe(svg);
};

/* ---------- before / after ---------- */
{
  const refused = new Set([1, 2, 3, 4, 5, 7, 8]); // a2-16 requests refused by the 0.2.7 schedule
  const dots = $("ba-dots");
  for (let i = 1; i <= 16; i++) {
    const li = document.createElement("li");
    li.textContent = String(i);
    li.dataset.i = String(i);
    dots.appendChild(li);
  }
  const setMode = (after) => {
    $("ba-before").setAttribute("aria-pressed", String(!after));
    $("ba-after").setAttribute("aria-pressed", String(after));
    let delay = 0;
    dots.querySelectorAll("li").forEach((li) => {
      const off = !after && refused.has(Number(li.dataset.i));
      li.style.transitionDelay = reduce.matches ? "0ms" : `${refused.has(Number(li.dataset.i)) ? (delay += 70) : 0}ms`;
      li.classList.toggle("off", off);
      li.setAttribute("aria-label", `${li.dataset.i}: ${off ? tr("отклонён", "refused") : tr("обслужен", "served")}`);
    });
    $("ba-num").textContent = after ? "16" : "9";
    $("ba").classList.toggle("fixed", after);
  };
  $("ba-before").addEventListener("click", () => setMode(false));
  $("ba-after").addEventListener("click", () => setMode(true));
  setMode(false);
  onReveal.set($("ba"), () => { if (!reduce.matches) setTimeout(() => setMode(true), 1500); });
}

/* ---------- speed bars ---------- */
function renderSpeed() {
  const rows = [
    [tr("3200 заказов, план на день", "3,200 orders, day plan"), 47.9, 2.8],
    [tr("День со сбоями и срочными заказами", "Day with disruptions and urgent orders"), 67.6, 13.1],
    [tr("ALNS, 1000 заказов", "ALNS, 1,000 orders"), 10.1, 2.6],
  ];
  const host = $("speed");
  host.textContent = "";
  const s = tr("с", "s");
  for (const [label, was, now] of rows) {
    const row = document.createElement("div");
    row.className = "bar";
    row.innerHTML = `<span class="lbl"></span><div class="tracks"><div class="track"><div class="fill was"></div></div><div class="track"><div class="fill"></div></div></div><span class="v">${now} ${s}<small>${tr("было", "was")} ${was}</small></span>`;
    row.querySelector(".lbl").textContent = label;
    host.appendChild(row);
    const [a, b] = row.querySelectorAll(".fill");
    requestAnimationFrame(() => setTimeout(() => {
      a.style.width = `${(was / 67.6) * 100}%`;
      b.style.width = `${(now / 67.6) * 100}%`;
    }, 120));
  }
}
onReveal.set($("speed").closest(".reveal"), renderSpeed);
rerender.push(() => { if ($("speed").childElementCount) renderSpeed(); });

/* ---------- geometry helpers ---------- */
const mapper = (size, pad, ox = 0, oy = 0) => ({
  x: (v) => ox + pad + ((v + 10) / 20) * (size - 2 * pad),
  y: (v) => oy + pad + (1 - (v + 10) / 20) * (size - 2 * pad),
});
const COLORS = ["var(--s1)", "var(--s2)"];
const STRONG = ["var(--s1-strong)", "var(--s2-strong)"];

/* ---------- hero: the optimal day, replayed on the verifier's clock ---------- */
function hero(inst) {
  const svg = $("hero-map");
  const m = mapper(560, 34);
  const n = inst.n;
  const pt = (k) => [m.x(inst.nodes[k].x), m.y(inst.nodes[k].y)];
  const g = svgEl("g", { stroke: "var(--grid)", "stroke-width": 1 }, svg);
  for (let v = -10; v <= 10; v += 5) {
    svgEl("line", { x1: m.x(v), y1: m.y(-10), x2: m.x(v), y2: m.y(10) }, g);
    svgEl("line", { x1: m.x(-10), y1: m.y(v), x2: m.x(10), y2: m.y(v) }, g);
  }
  const tracks = inst.routes.map((route, r) => {
    const seq = [0, ...route, 2 * n + 1];
    const pts = seq.map(pt);
    const starts = inst.starts[r];
    const legs = [];
    let total = 0;
    for (let k = 0; k < seq.length - 1; k++) {
      const a = inst.nodes[seq[k]];
      const b = inst.nodes[seq[k + 1]];
      const d = Math.hypot(a.x - b.x, a.y - b.y);
      const px = Math.hypot(pts[k + 1][0] - pts[k][0], pts[k + 1][1] - pts[k][1]);
      const depart = k === 0 ? starts[1] - d : starts[k] + a.service;
      legs.push({ depart, d, px, from: total });
      total += px;
    }
    const d = pts.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(" ");
    svgEl("path", { d, fill: "none", stroke: COLORS[r], "stroke-width": 1.4, opacity: 0.28, "stroke-linejoin": "round" }, svg);
    const trail = svgEl("path", { d, fill: "none", stroke: COLORS[r], "stroke-width": 3, "stroke-linejoin": "round", "stroke-linecap": "round", "stroke-dasharray": `0 ${total}` }, svg);
    return { r, seq, pts, starts, legs, total, trail, done: new Set() };
  });
  const stops = [];
  for (const t of tracks) {
    t.seq.slice(1, -1).forEach((node, i) => {
      const [cx, cy] = t.pts[i + 1];
      const pickup = node <= n;
      const c = svgEl("circle", { cx, cy, r: 5.5, fill: pickup ? COLORS[t.r] : "var(--card-on-bg)", stroke: COLORS[t.r], "stroke-width": 2.2, opacity: 0.4 }, svg);
      svgEl("title", {}, c).textContent = `${nodeName(inst, node, "en")} · [${inst.nodes[node].earliest}, ${inst.nodes[node].latest}]`;
      stops.push({ c, t, at: t.starts[i + 1], node, cx, cy });
    });
  }
  const [dx, dy] = pt(0);
  svgEl("rect", { x: dx - 8, y: dy - 8, width: 16, height: 16, rx: 4, fill: "var(--ink)" }, svg);
  const cars = tracks.map((t) => svgEl("circle", { r: 8.5, fill: COLORS[t.r], stroke: "#fff", "stroke-width": 2.5, class: "car" }, svg));
  const endTime = Math.max(...tracks.map((t) => t.starts[t.starts.length - 1])) + 6;
  const beginTime = Math.min(...tracks.map((t) => t.legs[0].depart)) - 6;

  function paint(time, live) {
    for (const t of tracks) {
      let pos = t.pts[0];
      let len = 0;
      for (let k = 0; k < t.legs.length; k++) {
        const leg = t.legs[k];
        if (time < leg.depart) break;
        const f = leg.d > 0 ? Math.min(1, (time - leg.depart) / leg.d) : 1;
        pos = [t.pts[k][0] + (t.pts[k + 1][0] - t.pts[k][0]) * f, t.pts[k][1] + (t.pts[k + 1][1] - t.pts[k][1]) * f];
        len = leg.from + leg.px * f;
      }
      cars[t.r].setAttribute("cx", pos[0]);
      cars[t.r].setAttribute("cy", pos[1]);
      t.trail.setAttribute("stroke-dasharray", `${len} ${t.total}`);
    }
    let served = 0;
    for (const s of stops) {
      const on = time >= s.at;
      if (on && s.node > n) served++;
      const was = s.t.done.has(s.node);
      if (on === was) continue;
      if (on) {
        s.t.done.add(s.node);
        s.c.setAttribute("opacity", 1);
        if (live) {
          const ring = svgEl("circle", { cx: s.cx, cy: s.cy, r: 6, fill: "none", stroke: COLORS[s.t.r], "stroke-width": 2 }, svg);
          ring.animate([{ r: 6, opacity: 0.9 }, { r: 26, opacity: 0 }], { duration: 900, easing: "ease-out" }).onfinish = () => ring.remove();
        }
      } else {
        s.t.done.delete(s.node);
        s.c.setAttribute("opacity", 0.4);
      }
    }
    const minutes = Math.max(0, Math.round(time));
    $("hud-clock").textContent = `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, "0")}`;
    $("hud-served").textContent = `${served} / ${n}`;
  }

  const LOOP = 30000;
  const HOLD = 2600;
  let playing = !reduce.matches;
  let visible = true;
  let offset = 0;
  let last = 0;
  let raf = 0;
  const stage = svg.closest(".stage");
  // Frames are requested only while the replay plays on screen in a visible
  // tab: a paused or scrolled-away hero costs nothing.
  const running = () => playing && visible && !document.hidden;
  const frame = (now) => {
    raf = 0;
    offset = (offset + Math.max(0, now - last)) % (LOOP + HOLD);
    last = now;
    paint(beginTime + (endTime - beginTime) * Math.min(1, offset / LOOP), true);
    if (running()) raf = requestAnimationFrame(frame);
  };
  const wake = () => {
    stage.classList.toggle("idle", !playing);
    if (raf || !running()) return;
    last = performance.now();
    raf = requestAnimationFrame(frame);
  };
  const btn = $("hero-play");
  const sync = () => btn.setAttribute("aria-pressed", String(playing));
  btn.addEventListener("click", () => {
    playing = !playing;
    sync();
    wake();
  });
  new IntersectionObserver(([e]) => { visible = e.isIntersecting; wake(); }, { threshold: 0.05 }).observe(svg);
  document.addEventListener("visibilitychange", wake);
  sync();
  if (playing) wake();
  else { stage.classList.add("idle"); paint(endTime, false); }
}

/* ---------- solver race ---------- */
function race(lab) {
  const rows = lab.literature.filter((x) => x.status !== "BOUND");
  const host = $("race");
  const s = () => tr("с", "s");
  const SPEED = 12;
  const horizon = Math.max(...rows.map((x) => x.seconds));
  let raf = 0;
  const build = () => {
    host.textContent = "";
    return rows.map((x) => {
      const row = document.createElement("div");
      row.className = "bar";
      row.innerHTML = '<span class="lbl"></span><div class="track"><div class="fill"></div></div><span class="v"></span>';
      row.querySelector(".lbl").textContent = x.solver.replace("MIP · ", "MIP ").replace(", rich-VRP engine (10k it)", "").replace(" Routing PCI+GLS (10 s)", "");
      host.appendChild(row);
      const proven = x.status === "OPTIMAL";
      const matched = !proven && x.verified && x.gap_to_published_pct != null && Math.abs(x.gap_to_published_pct) < 0.01;
      return { x, fill: row.querySelector(".fill"), v: row.querySelector(".v"), proven, matched };
    });
  };
  // ✓ proven, = published optimum reached, n/N a plan that leaves requests
  // out (cheaper, but not an answer), +x% the gap of a complete plan.
  const mark = (b) => {
    if (b.proven) return "✓";
    if (b.matched) return "=";
    if (b.x.feasible && !b.x.verified && b.x.served) return b.x.served;
    if (b.x.gap_to_published_pct != null) return `+${num(b.x.gap_to_published_pct, 1)}%`;
    return "✕";
  };
  const finish = (b) => {
    b.fill.style.width = `${Math.max(0.8, (b.x.seconds / horizon) * 100)}%`;
    b.fill.classList.toggle("alt", !b.proven);
    b.v.textContent = `${num(b.x.seconds, 1)} ${s()} ${mark(b)}`;
  };
  const run = () => {
    cancelAnimationFrame(raf);
    const bars = build();
    if (reduce.matches) return bars.forEach(finish);
    const t0 = performance.now();
    const tick = (now) => {
      const sim = ((now - t0) / 1000) * SPEED;
      let alive = false;
      for (const b of bars) {
        if (sim >= b.x.seconds) { finish(b); continue; }
        alive = true;
        b.fill.style.width = `${(sim / horizon) * 100}%`;
        b.v.textContent = `${num(sim, 1)} ${s()}`;
      }
      if (alive) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
  };
  $("race-run").addEventListener("click", run);
  onReveal.set(host.closest(".reveal"), run);
  if (host.closest(".reveal").classList.contains("in")) run();

  const body = document.querySelector("#lab-table tbody");
  for (const x of lab.literature) {
    const ok = x.status === "OPTIMAL";
    const row = body.insertRow();
    const cost = x.cost == null ? (x.bound == null ? "—" : `≥ ${num(x.bound, 2)}`) : num(x.cost, 2);
    row.innerHTML = `<th scope="row"></th><td><span class="pill ${ok ? "ok" : "mid"}"></span></td><td class="num"></td><td class="num"></td>`;
    row.cells[0].textContent = x.solver;
    const partial = x.feasible && !x.verified && x.served;
    row.cells[1].firstChild.textContent = partial ? `${x.status} · ${x.served}` : x.status;
    row.cells[2].textContent = cost;
    row.cells[3].textContent = num(x.seconds, 1);
  }
}

/* ---------- the certificate as a sum ---------- */
// The rules of a negative cycle, in its direction. Consecutive travel legs
// make one step, so even a cycle of twenty edges stays a short list.
function certSteps(edges) {
  const steps = [];
  for (const e of edges) {
    const travel = e.label.startsWith("TRAVEL");
    const last = steps.at(-1);
    if (travel && last?.travel) { last.weight += e.weight; last.labels.push(e.label); }
    else steps.push({ weight: e.weight, labels: [e.label], travel });
  }
  return steps;
}

// A waterfall: each bar is one rule of the cycle, read from the zero clock,
// and the last bar is their sum, minus the missing minutes. Text keeps the
// text inks; blue and orange are the validated pair of the page.
function budgetChart(host, steps) {
  const minus = (v) => {
    const r = Math.round(Math.abs(v) * 100) / 100;
    const s = Number.isInteger(r) ? num(r, 0) : num(r, 2);
    return v < 0 ? `−${s}` : `+${s}`;
  };
  const W = Math.round(Math.max(300, Math.min(520, host.clientWidth || 420)));
  const H = 210;
  const [ml, mr, mt, mb] = [4, 4, 22, 44];
  const cols = steps.length + 1;
  const colW = (W - ml - mr) / cols;
  const barW = Math.min(46, colW * 0.62);
  const fs = cols > 7 ? 11 : 12.5;
  let level = 0;
  const bars = steps.map((s) => { const from = level; level += s.weight; return { from, to: level, w: s.weight }; });
  const lo = Math.min(0, ...bars.map((b) => b.to));
  const hi = Math.max(0, ...bars.map((b) => Math.max(b.from, b.to)));
  const y = (v) => mt + ((hi - v) / (hi - lo || 1)) * (H - mt - mb);
  const total = level;
  const label = `${tr("Сумма условий цикла", "Sum of the cycle's rules")}: ${steps.map((s) => minus(s.weight)).join(" ")} = ${minus(total)} ${tr("мин", "min")}`;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img", "aria-label": label }, host);
  const text = (x, yy, s, attrs = {}) => {
    const t = svgEl("text", { x, y: yy, "text-anchor": "middle", "font-size": fs, fill: "var(--ink)", ...attrs }, svg);
    t.textContent = s;
    return t;
  };
  bars.forEach((b, i) => {
    const cx = ml + colW * (i + 0.5);
    const top = y(Math.max(b.from, b.to));
    const bottom = y(Math.min(b.from, b.to));
    svgEl("rect", { x: cx - barW / 2, y: top, width: barW, height: Math.max(2, bottom - top), rx: 3, fill: b.w >= 0 ? "var(--s1)" : "var(--s2)" }, svg);
    svgEl("line", { x1: cx + barW / 2, x2: cx + colW - barW / 2, y1: y(b.to), y2: y(b.to), stroke: "var(--muted)", "stroke-dasharray": "3 3" }, svg);
    text(cx, b.w >= 0 ? top - 7 : bottom + 15, minus(b.w), { "font-weight": 600 });
    text(cx, H - 8, String(i + 1), { fill: "var(--muted)" });
  });
  const cx = ml + colW * (cols - 0.5);
  // The sum is drawn as an outline, so it differs from the steps by its form too.
  svgEl("rect", { x: cx - barW / 2 + 1, y: y(0), width: barW - 2, height: Math.max(2, y(total) - y(0) - 1), rx: 3, fill: "color-mix(in srgb, var(--bad) 14%, transparent)", stroke: "var(--bad)", "stroke-width": 2 }, svg);
  text(cx, y(total) + 15, minus(total), { "font-weight": 700, fill: "var(--bad)" });
  text(cx, H - 8, "Σ", { fill: "var(--muted)" });
  svgEl("line", { x1: ml, x2: W - mr, y1: y(0), y2: y(0), stroke: "var(--ink2)", "stroke-width": 1 }, svg);
  text(ml + 2, y(0) - 5, "0", { "text-anchor": "start", fill: "var(--muted)", "font-size": 11 });
  const key = document.createElement("div");
  key.className = "legend budget-key";
  key.innerHTML = [
    ["var(--s1)", tr("добавляет минуты", "adds minutes")],
    ["var(--s2)", tr("отнимает минуты", "takes minutes away")],
    ["var(--bad)", tr("сумма: дефицит", "sum: the shortfall"), "ring"],
  ].map(([c, t, ring]) => `<span><i class="dot${ring ? " ring" : ""}" style="--c: ${c}"></i>${t}</span>`).join("");
  host.appendChild(key);
}

/* ---------- the lab: edit a route, the verifier answers ---------- */
function laboratory(inst) {
  const n = inst.n;
  const original = inst.routes.map((r) => [...r]);
  let routes = original.map((r) => [...r]);
  let active = 0;
  let selected = null; // node id
  const chips = $("chips");
  const map = $("lab-map");
  const m = mapper(340, 16, 110, 10);
  const pt = (k) => [m.x(inst.nodes[k].x), m.y(inst.nodes[k].y)];

  function drawMap(verdict) {
    map.textContent = "";
    const hot = new Set();
    const hotEdges = new Set();
    // Stops named by a window or a ride limit get a label; stops that are only
    // on travel legs get the ring alone, so a long cycle does not bury the map.
    const named = new Set();
    for (const label of verdict.certificate?.constraints ?? []) {
      const [kind, ref] = label.split(/:(.*)/s);
      if (kind === "TRAVEL") { hotEdges.add(ref); ref.split("->").forEach((x) => hot.add(Number(x))); }
      else if (kind === "RIDE") { [Number(ref), Number(ref) + n].forEach((x) => { hot.add(x); named.add(x); }); }
      else if (kind !== "DURATION") { hot.add(Number(ref)); named.add(Number(ref)); }
    }
    if (hot.size <= 3) hot.forEach((x) => named.add(x));
    routes.forEach((route, r) => {
      const seq = [0, ...route, 2 * n + 1];
      const d = seq.map((k, i) => `${i ? "L" : "M"}${pt(k).map((v) => v.toFixed(1)).join(" ")}`).join(" ");
      svgEl("path", { d, fill: "none", stroke: COLORS[r], "stroke-width": r === active ? 2.4 : 1.2, opacity: r === active ? 1 : 0.22, "stroke-linejoin": "round" }, map);
    });
    const seq = [0, ...routes[active], 2 * n + 1];
    for (let k = 0; k < seq.length - 1; k++) {
      if (!hotEdges.has(`${seq[k]}->${seq[k + 1]}`)) continue;
      const [x1, y1] = pt(seq[k]);
      const [x2, y2] = pt(seq[k + 1]);
      svgEl("line", { x1, y1, x2, y2, stroke: "var(--bad)", "stroke-width": 5, "stroke-linecap": "round", class: "hot" }, map);
    }
    for (const node of routes[active]) {
      const [cx, cy] = pt(node);
      const pickup = node <= n;
      const isHot = hot.has(node);
      if (isHot) svgEl("circle", { cx, cy, r: 13, fill: "none", stroke: "var(--bad)", "stroke-width": 2.5, class: "hot" }, map);
      if (node === selected) svgEl("circle", { cx, cy, r: 11, fill: "none", stroke: "var(--ink)", "stroke-width": 2 }, map);
      svgEl("circle", { cx, cy, r: 5.5, fill: pickup ? COLORS[active] : "var(--card-on-alt)", stroke: COLORS[active], "stroke-width": 2.2 }, map);
      if (named.has(node) || node === selected) {
        const text = svgEl("text", { x: cx + 12, y: cy - 10, "font-size": 12, "font-weight": 700, fill: isHot ? "var(--bad)" : "var(--ink)" }, map);
        text.textContent = nodeName(inst, node, lang());
      }
    }
    const [dx, dy] = pt(0);
    svgEl("rect", { x: dx - 6, y: dy - 6, width: 12, height: 12, rx: 3, fill: "var(--ink)" }, map);
  }

  function drawVerdict(verdict, planCost) {
    const box = $("verdict");
    const was = box.dataset.state;
    const delta = planCost - inst.cost;
    const structural = verdict.violations.filter((v) => !v.startsWith("SCHEDULE") && !v.startsWith("NEGATIVE"));
    const stats = `<dl><div><dt>${tr("план", "plan")}</dt><dd>${num(planCost, 2)}</dd></div><div><dt>${tr("маршрут", "route")}</dt><dd>${num(verdict.cost, 2)}</dd></div><div><dt>${tr("макс. поездка", "longest ride")}</dt><dd>${verdict.starts ? `${num(verdict.maxRide, 1)} ${tr("мин", "min")}` : "—"}</dd></div></dl>`;
    let html;
    let state;
    if (verdict.feasible && Math.abs(delta) < 1e-6) {
      state = "ok";
      const best = num(inst.published, 2);
      html = `<p class="state">✓ ${tr("выполним · доказанный оптимум", "feasible · proven optimum")}</p><h3>${tr("Дешевле не бывает", "It cannot get cheaper")}</h3><p>${tr(`CP-SAT доказал, что плана дешевле ${best} не существует. Не верите? Сдвиньте любую остановку и попробуйте найти.`, `CP-SAT proved that no plan costs less than ${best}. Do not take our word for it: move any stop and try.`)}</p>${stats}`;
    } else if (verdict.feasible) {
      state = "ok";
      html = `<p class="state">✓ ${tr("выполним", "feasible")}</p><h3>${tr("Расписание существует, но план стал дороже", "A schedule exists, but the plan got more expensive")}</h3><p class="deficit">+${num(delta, 2)}</p><p>${tr("к стоимости оптимального плана", "over the optimal plan")} (+${num((delta / inst.cost) * 100, 1)}%)</p>${stats}`;
    } else {
      state = "bad";
      const cert = verdict.certificate;
      const broken = structural.length
        ? `<ul>${structural.map((label) => `<li>${phrase(inst, label, lang())}</li>`).join("")}</ul>`
        : "";
      const rule = (s) => (s.labels.length > 1 ? phraseLegs(inst, s.labels, lang()) : phrase(inst, s.labels[0], lang()));
      const head = cert
        ? `<h3>${tr("Никакое расписание не спасёт эту последовательность", "No schedule can save this sequence")}</h3><p class="deficit">${num(cert.shortBy, 2)}</p><p>${tr("минут не хватает. Эти условия не выполняются вместе: сложите их по порядку, и сумма уйдёт ниже нуля.", "minutes short. These rules cannot all hold: add them up in order and the sum ends below zero.")}</p><div class="budget" id="budget"></div><ol class="cert-steps">${certSteps(cert.edges).map((s) => `<li>${rule(s)}</li>`).join("")}</ol>`
        : `<h3>${tr("Нарушена структура маршрута", "The route structure is broken")}</h3>`;
      html = `<p class="state">✕ ${tr("невыполним", "infeasible")}</p>${head}${broken}${stats}`;
    }
    box.className = `verdict ${state}`;
    box.dataset.state = state;
    box.innerHTML = html;
    if (verdict.certificate) budgetChart($("budget"), certSteps(verdict.certificate.edges));
    if (was && was !== state && !reduce.matches) {
      box.animate([{ transform: "scale(.985)" }, { transform: "scale(1.012)" }, { transform: "scale(1)" }], { duration: 420, easing: "ease-out" });
    }
  }

  function render(focusNode) {
    $("veh-0").setAttribute("aria-pressed", String(active === 0));
    $("veh-1").setAttribute("aria-pressed", String(active === 1));
    chips.textContent = "";
    routes[active].forEach((node) => {
      const li = document.createElement("li");
      const b = document.createElement("button");
      b.type = "button";
      b.className = `chip ${node <= n ? "pick" : "drop"}`;
      b.style.setProperty("--c", STRONG[active]);
      b.textContent = String(node <= n ? node : node - n);
      b.setAttribute("aria-label", nodeName(inst, node, lang()));
      b.setAttribute("aria-pressed", String(node === selected));
      b.dataset.node = String(node);
      li.appendChild(b);
      chips.appendChild(li);
    });
    const idx = routes[active].indexOf(selected);
    $("mv-left").disabled = idx <= 0;
    $("mv-right").disabled = idx < 0 || idx >= routes[active].length - 1;
    const verdict = verifyRoute(inst, routes[active]);
    const other = verifyRoute(inst, routes[1 - active]);
    drawMap(verdict);
    drawVerdict(verdict, verdict.cost + other.cost);
    if (focusNode != null) chips.querySelector(`[data-node="${focusNode}"]`)?.focus();
  }

  function move(step, keepFocus) {
    const route = routes[active];
    const i = route.indexOf(selected);
    const j = i + step;
    if (i < 0 || j < 0 || j >= route.length) return;
    [route[i], route[j]] = [route[j], route[i]];
    render(keepFocus ? selected : null);
  }

  chips.addEventListener("click", (e) => {
    const b = e.target.closest(".chip");
    if (!b) return;
    selected = Number(b.dataset.node);
    render(selected);
  });
  chips.addEventListener("keydown", (e) => {
    const b = e.target.closest(".chip");
    if (!b || (e.key !== "ArrowLeft" && e.key !== "ArrowRight")) return;
    e.preventDefault();
    selected = Number(b.dataset.node);
    move(e.key === "ArrowLeft" ? -1 : 1, true);
  });
  $("mv-left").addEventListener("click", () => move(-1, false));
  $("mv-right").addEventListener("click", () => move(1, false));
  $("veh-0").addEventListener("click", () => { active = 0; selected = null; render(); });
  $("veh-1").addEventListener("click", () => { active = 1; selected = null; render(); });
  $("lab-reset").addEventListener("click", () => { routes = original.map((r) => [...r]); selected = null; render(); });
  $("lab-break").addEventListener("click", () => {
    routes = original.map((r) => [...r]);
    const target = 12 + n;
    const r = routes.findIndex((route) => route.includes(target));
    routes[r] = [...routes[r].filter((x) => x !== target), target];
    active = r;
    selected = target;
    render();
  });
  rerender.push(() => render());
  render();
}

/* ---------- boot ---------- */
// One request per data file, however many sections read it.
const cache = new Map();
const load = (url) => {
  if (!cache.has(url)) {
    cache.set(url, fetch(url).then((r) => { if (!r.ok) throw new Error(`${url}: ${r.status}`); return r.json(); }));
  }
  return cache.get(url);
};
// A section's data and drawing wait until the section is about two screens
// away: the first screen does not pay for tables and charts far below it.
const nearFns = new Map();
const nearIo = new IntersectionObserver((entries) => {
  for (const e of entries) {
    if (!e.isIntersecting) continue;
    nearIo.unobserve(e.target);
    const fns = nearFns.get(e.target) || [];
    nearFns.delete(e.target);
    fns.forEach((fn) => fn());
  }
}, { rootMargin: "200% 0px 200% 0px" });
const near = (el, fn) => {
  if (!el) return fn();
  if (!nearFns.has(el)) { nearFns.set(el, []); nearIo.observe(el); }
  nearFns.get(el).push(fn);
};
setLang(new URLSearchParams(location.search).get("lang") || store.get("mr-lang") || "ru");
load("data/a2-16.json").then((inst) => { hero(inst); near($("lab"), () => laboratory(inst)); }).catch((err) => console.error(err));
near($("proof"), () => load("data/solver-lab.json").then(race).catch((err) => console.error(err)));
const ctx = { $, tr, num, lang, svgEl, reduce, rerender, onReveal, load, near, legible, place, unit };
// The hero only needs the verifier. Fleet, sheets and prices arrive with
// their section, so the first screen does not download them.
const boot = (els, href, start) => {
  let started = false;
  const go = () => {
    if (started) return;
    started = true;
    import(href).then((mod) => start(mod)).catch((err) => console.error(err));
  };
  for (const el of els) near(el, go);
};
boot([$("fleet"), $("dispatch"), $("bench")], "./vrp.mjs", (mod) => mod.initVrp(ctx));
boot([$("sheets")], "./sheets.mjs", (mod) => mod.initSheets(ctx));
boot([$("prices")], "./prices.mjs", (mod) => mod.initPrices(ctx));

// In-page links. Sections lay out only as they come near (content-visibility), so the page grows
// under a long scroll and the browser lands short of a far anchor. Land, then correct the landing
// until the target holds still at the top; focus follows the link for keyboard and screen readers.
const land = (el, smooth) => {
  const root = document.documentElement;
  const jump = () => {
    const prev = root.style.scrollBehavior;
    root.style.scrollBehavior = "auto";
    el.scrollIntoView({ block: "start" });
    root.style.scrollBehavior = prev;
  };
  let tries = 0;
  let timer = 0;
  const settle = () => {
    clearTimeout(timer);
    if (Math.abs(el.getBoundingClientRect().top - 12) > 2 && tries++ < 5) {
      jump();
      timer = setTimeout(settle, 150);
    }
  };
  const glide = smooth && !reduce.matches;
  if (glide) el.scrollIntoView({ behavior: "smooth", block: "start" });
  else jump();
  if (glide && "onscrollend" in window) addEventListener("scrollend", settle, { once: true });
  else timer = setTimeout(settle, glide ? 900 : 150);
};
document.addEventListener("click", (e) => {
  const a = e.target.closest?.("a[href^='#']");
  if (!a || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  const el = a.hash.length > 1 && document.getElementById(decodeURIComponent(a.hash.slice(1)));
  if (!el) return;
  e.preventDefault();
  if (location.hash !== a.hash) history.pushState(null, "", a.hash);
  land(el, true);
  if (!el.hasAttribute("tabindex")) el.setAttribute("tabindex", "-1");
  el.focus({ preventScroll: true });
});
if (location.hash.length > 1) {
  const el = document.getElementById(decodeURIComponent(location.hash.slice(1)));
  if (el) {
    if (document.readyState === "complete") land(el, false);
    else addEventListener("load", () => land(el, false), { once: true });
  }
}
