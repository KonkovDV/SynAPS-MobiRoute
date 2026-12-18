// Builds the SynAPS-MobiRoute presentation as PowerPoint files, in Russian and in English.
//
//   cd deck && npm ci && npm run build     -> site/deck/SynAPS-MobiRoute.{ru,en}.pptx
//   python3 deck/render.py                  -> the PDFs and slide previews beside them
//
// Every number on a slide comes from deck/facts.json, which names its source;
// tests/test_deck.py checks those values against the sources and against the built decks.
// The deck is a structured one: a theme, three layouts with named placeholders and
// sections, so it can be restyled in one place and edited in PowerPoint.

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import pptxgen from "pptxgenjs";
import JSZip from "jszip";
import QRCode from "qrcode";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");
const OUT = path.join(ROOT, "site", "deck");
const ASSETS = path.join(HERE, "assets");
const DATA = JSON.parse(fs.readFileSync(path.join(HERE, "facts.json"), "utf8"));
const F = Object.fromEntries(Object.entries(DATA.facts).map(([key, fact]) => [key, fact.value]));

// ---------------------------------------------------------------- theme

const THEME = {
  name: "SynAPS-MobiRoute",
  headFontFace: "Arial",
  bodyFontFace: "Arial",
  colors: {
    dk1: "1D1D1F", // text, dark backgrounds
    lt1: "FFFFFF",
    dk2: "6E6E73", // secondary text on white
    lt2: "F5F5F7", // cards on white
    accent1: "1F6FCF", // blue: the engine, links, figures
    accent2: "EB6834", // orange: problems and model estimates, large type and marks only
    accent3: "1A7F37", // green: verified
    accent4: "B94A17", // orange for small text (kickers)
    accent5: "6AA9F4", // blue on dark backgrounds
    accent6: "A1A1A6", // secondary text on dark backgrounds
    hlink: "1F6FCF",
    folHlink: "6250D6",
  },
};

// Hex for the options that take hex only (chart colours, grid lines) and for the
// few tones the twelve theme slots do not hold.
const HEX = {
  ink: "1D1D1F",
  ink2: "424245",
  muted: "6E6E73",
  line: "D2D2D7",
  bar: "2A78D6",
  orange: "EB6834",
  gray: "8E8E93",
  darkLine: "48484A",
  darkOrange: "F08A5D",
};

const W = 13.333;
const MX = 0.6; // side margin
const CW = W - 2 * MX; // content width
const TOP = 2.2; // first line of content under the title
const LINK = { site: DATA.site, reading: `${DATA.repo}/blob/main/docs/reading.md` };

// ---------------------------------------------------------------- numbers

const NBSP = "\u00a0";
const MINUS = "\u2212";
const NDASH = "\u2013";

function fmt(lang, value, digits) {
  const places = digits ?? (String(value).split(".")[1] || "").length;
  const [whole, frac] = Math.abs(value).toFixed(places).split(".");
  const group = lang === "ru" ? (whole.length > 4 ? NBSP : "") : whole.length > 3 ? "," : "";
  const grouped = group ? whole.replace(/\B(?=(\d{3})+(?!\d))/g, group) : whole;
  return (value < 0 ? MINUS : "") + grouped + (frac ? (lang === "ru" ? "," : ".") + frac : "");
}

// ---------------------------------------------------------------- images

function imageSize(file) {
  const b = fs.readFileSync(file);
  if (b.readUInt32BE(0) === 0x89504e47) return { w: b.readUInt32BE(16), h: b.readUInt32BE(20) };
  for (let i = 2; i < b.length; ) {
    const marker = b[i + 1];
    const len = b.readUInt16BE(i + 2);
    if (marker >= 0xc0 && marker <= 0xc3) return { w: b.readUInt16BE(i + 7), h: b.readUInt16BE(i + 5) };
    i += 2 + len;
  }
  throw new Error(`cannot read the size of ${file}`);
}

// ---------------------------------------------------------------- the deck

class Deck {
  constructor(lang) {
    this.lang = lang;
    this.L = lang === "ru" ? "ru-RU" : "en-US";
    const pres = new pptxgen();
    pres.layout = "LAYOUT_WIDE";
    pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
    pres.author = "Dmitrij Konkov";
    pres.company = "SynAPS-MobiRoute";
    pres.title = this.t("SynAPS-MobiRoute: маршруты для смешанного парка", "SynAPS-MobiRoute: routes for a mixed fleet");
    pres.subject = this.t(
      "Открытый движок маршрутизации с независимой проверкой планов",
      "An open routing engine with independent plan checking",
    );
    this.pres = pres;
    this.C = pres.SchemeColor;
    this.layouts();
  }

  t(ru, en) {
    return this.lang === "ru" ? ru : en;
  }

  n(value, digits) {
    return fmt(this.lang, value, digits);
  }

  range([a, b], digits) {
    return `${this.n(a, digits)}${NDASH}${this.n(b, digits)}`;
  }

  layouts() {
    const { pres, C } = this;
    const footer = (color) => ({
      text: {
        text: "SynAPS-MobiRoute",
        options: { x: 9.0, y: 6.98, w: 3.1, h: 0.3, fontSize: 10, color, align: "right", valign: "middle", margin: 0 },
      },
    });
    const number = (color) => ({ x: 12.23, y: 6.98, w: 0.5, h: 0.3, fontSize: 10, color, align: "right", valign: "middle", margin: 0 });
    const kicker = (color) => ({
      placeholder: {
        options: { name: "kicker", type: "body", x: MX, y: 0.45, w: CW, h: 0.3, fontSize: 13, bold: true, color, margin: 0, valign: "top" },
        text: "",
      },
    });
    const title = (color) => ({
      placeholder: {
        options: { name: "title", type: "title", x: MX, y: 0.8, w: CW, h: 1.2, fontSize: 30, bold: true, color, margin: 0, valign: "top", align: "left" },
        text: "",
      },
    });
    const source = (color) => ({
      placeholder: {
        options: { name: "source", type: "body", x: MX, y: 6.98, w: 8.3, h: 0.3, fontSize: 10, color, margin: 0, valign: "middle" },
        text: "",
      },
    });

    pres.defineSlideMaster({
      title: "CONTENT",
      background: { color: C.background1 },
      objects: [kicker(C.accent4), title(C.text1), source(C.text2), footer(C.text2)],
      slideNumber: number(THEME.colors.dk2),
    });
    pres.defineSlideMaster({
      title: "DARK",
      background: { color: C.text1 },
      objects: [kicker(HEX.darkOrange), title(C.background1), source(C.accent6), footer(C.accent6)],
      slideNumber: number(THEME.colors.accent6),
    });
    pres.defineSlideMaster({
      title: "COVER",
      background: { color: C.text1 },
      objects: [
        {
          placeholder: {
            options: { name: "kicker", type: "body", x: MX, y: 0.75, w: 6.6, h: 0.35, fontSize: 14, bold: true, color: HEX.darkOrange, margin: 0 },
            text: "",
          },
        },
        {
          placeholder: {
            options: { name: "title", type: "title", x: MX, y: 1.55, w: 6.7, h: 2.75, fontSize: 54, bold: true, color: C.background1, margin: 0, valign: "top", align: "left" },
            text: "",
          },
        },
        {
          placeholder: {
            options: { name: "body", type: "body", x: MX, y: 4.45, w: 6.3, h: 1.4, fontSize: 18, color: C.accent6, margin: 0, valign: "top" },
            text: "",
          },
        },
      ],
    });
  }

  // A slide on a layout, in a section, with its kicker, title and source line filled in.
  slide({ layout = "CONTENT", section, key, kicker, title, source, notes }) {
    const s = this.pres.addSlide({ masterName: layout, sectionTitle: section });
    s.key = key;
    if (kicker) s.addText(kicker, { placeholder: "kicker", lang: this.L });
    if (title) s.addText(title, { placeholder: "title", lang: this.L });
    if (source) s.addText(source, { placeholder: "source", lang: this.L });
    if (notes) s.addNotes(notes);
    return s;
  }

  text(s, name, value, options) {
    s.addText(value, {
      objectName: `${s.key}: ${name}`,
      isTextBox: true,
      lang: this.L,
      margin: 0,
      valign: "top",
      fontSize: 14,
      color: this.C.text1,
      ...options,
    });
  }

  card(s, name, options) {
    s.addShape(this.pres.ShapeType.roundRect, {
      objectName: `${s.key}: ${name}`,
      rectRadius: 0.14,
      fill: { color: this.C.background2 },
      line: { type: "none" },
      ...options,
    });
  }

  // A numbered circle: the deck's one repeated mark, for steps, phases and questions.
  badge(s, name, label, x, y, { size = 0.46, fill = this.C.accent1, color = this.C.background1 } = {}) {
    s.addShape(this.pres.ShapeType.ellipse, { objectName: `${s.key}: ${name}`, x, y, w: size, h: size, fill: { color: fill }, line: { type: "none" } });
    this.text(s, `${name} label`, label, { x, y, w: size, h: size, fontSize: 16, bold: true, color, align: "center", valign: "middle" });
  }

  image(s, name, file, { x, y, w, h }, altText) {
    const size = imageSize(file);
    const box = w ? { w, h: (w * size.h) / size.w } : { w: (h * size.w) / size.h, h };
    s.addImage({ path: file, x, y, ...box, altText, objectName: `${s.key}: ${name}` });
    return box;
  }

  chart(s, name, type, data, options) {
    s.addChart(type, data, {
      objectName: `${s.key}: ${name}`,
      lang: this.L,
      catAxisLabelColor: HEX.ink2,
      catAxisLabelFontSize: 13,
      catAxisLabelFontFace: "+mn-lt",
      valAxisLabelColor: HEX.muted,
      valAxisLabelFontSize: 11,
      valAxisLabelFontFace: "+mn-lt",
      dataLabelColor: HEX.ink,
      dataLabelFontSize: 13,
      dataLabelFontFace: "+mn-lt",
      dataLabelFontBold: true,
      catAxisLineShow: false,
      valAxisLineShow: false,
      valGridLine: { style: "none" },
      catGridLine: { style: "none" },
      showLegend: false,
      showTitle: false,
      ...options,
    });
  }

  // A tile with a large figure over a short explanation.
  stat(s, name, { x, y, w, h, value, label, color = this.C.accent1, size = 40, fill = true, valueH }) {
    if (fill) this.card(s, `${name} tile`, { x, y, w, h });
    const pad = fill ? 0.25 : 0;
    const vh = valueH ?? size / 60;
    this.text(s, `${name} value`, value, { x: x + pad, y: y + (fill ? 0.2 : 0), w: w - 2 * pad, h: vh, fontSize: size, bold: true, color });
    this.text(s, `${name} label`, label, {
      x: x + pad,
      y: y + (fill ? 0.2 : 0) + vh + 0.08,
      w: w - 2 * pad,
      h: h - vh - (fill ? 0.48 : 0.08),
      fontSize: 14,
      color: this.C.text1,
    });
  }

  async build() {
    const t = this.t.bind(this);
    const n = this.n.bind(this);
    const { C, pres } = this;
    const sec = t("с", "s");

    const SECTIONS = {
      intro: t("Введение", "Introduction"),
      problem: t("Задача и решение", "Problem and solution"),
      evidence: t("Доказательства", "Evidence"),
      effect: t("Эффект", "Effect"),
      quality: t("Качество и границы", "Quality and limits"),
      pilot: t("Пилот и следующий шаг", "Pilot and next step"),
      appendix: t("Приложение", "Appendix"),
    };
    pres.addSection({ title: SECTIONS.intro });

    // 1 ---------------------------------------------------------------- cover
    {
      const s = this.slide({
        layout: "COVER",
        section: SECTIONS.intro,
        key: "01 cover",
        kicker: `SynAPS-MobiRoute · ${t("версия", "version")} ${DATA.version} · ${DATA.month[this.lang]}`,
        title: t("Маршруты для смешанного парка", "Routes for a mixed fleet"),
        notes: t(
          "SynAPS-MobiRoute — открытый движок маршрутизации для смешанного парка: свои и наёмные машины разных типов, окна, перерывы водителей, несколько рейсов, пробки и заявки по ходу дня. Главное в устройстве: поиск плана и его проверка разделены. Каждый план пересчитывает верификатор, который не делит код с поиском. На рисунке — оптимальный план эталона Cordeau a2-16, проверенный верификатором.",
          "SynAPS-MobiRoute is an open routing engine for a mixed fleet: own and hired vehicles of several types, time windows, drivers' breaks, several trips, rush hours and orders during the day. The key design choice is that searching for a plan and checking it are separate. An independent verifier that shares no code with the search re-checks every plan. The picture shows the optimal plan of the Cordeau a2-16 instance, checked by the verifier.",
        ),
      });
      s.addText(
        t(
          "Программа решает, какая машина заберёт заказ, в каком порядке и к какому времени. Каждый план пересчитывает независимый верификатор.",
          "The program decides which vehicle takes each order, in what sequence and at what time. An independent verifier re-checks every plan.",
        ),
        { placeholder: "body", lang: this.L },
      );
      this.text(
        s,
        "link",
        [
          { text: t("Открытый код, лицензия MIT · ", "Open source, MIT licence · "), options: { color: C.accent6 } },
          { text: "konkovdv.github.io/SynAPS-MobiRoute", options: { color: C.accent5, hyperlink: { url: LINK.site, tooltip: t("Сайт проекта", "Project site") } } },
        ],
        { x: MX, y: 6.45, w: 6.6, h: 0.35, fontSize: 14 },
      );
      this.image(s, "a2-16 routes", path.join(ASSETS, "routes-dark.png"), { x: 7.55, y: 1.05, w: 5.2 }, t(
        "Оптимальный план эталона Cordeau a2-16: два маршрута, синий и оранжевый, проверенные верификатором",
        "The optimal plan of the Cordeau a2-16 instance: two routes, blue and orange, checked by the verifier",
      ));
    }

    // 2 ---------------------------------------------------------------- summary
    {
      const s = this.slide({
        section: SECTIONS.intro,
        key: "02 summary",
        kicker: t("Главное", "In brief"),
        title: t(
          "План, который можно выполнить, и проверка, которой не нужно верить на слово",
          "A plan that can be driven, and a check you do not have to take on trust",
        ),
        source: t(
          "Открытые эталоны и синтетические дни; каждое число повторяет команда из benchmark/",
          "Public instances and synthetic days; a command in benchmark/ reproduces every figure",
        ),
        notes: t(
          "Четыре числа, которые стоит запомнить. 130 открытых эталонов: каждый план прошёл независимую проверку. 40 из 40: на случайных задачах полной модели ALNS находит оптимум, который доказал CP-SAT. Меньше 0,3 мс: так быстро диспетчер отвечает на новую заявку в 95% случаев. 12–20%: на столько меньше пробег, если цех подаёт заявку за час до готовности груза; это модель, а цифры перевозчика даёт пилот.",
          "Four figures to remember. 130 public instances: every plan passed the independent check. 40 of 40: on random instances of the full model ALNS finds the optimum that CP-SAT proved. Under 0.3 ms: how fast the dispatcher answers a new order in 95% of cases. 12–20%: the distance saved when a workshop announces a move an hour before the cargo is ready; that is a model, and a pilot gives a carrier's own figures.",
        ),
      });
      const tiles = [
        { value: n(F.instances), label: t("открытых эталонов: каждый план прошёл независимую проверку", "public instances; every plan passed the independent check") },
        {
          value: t(`${F.exact_match.alns_matches} из ${F.exact_match.instances}`, `${F.exact_match.alns_matches} of ${F.exact_match.instances}`),
          label: t("случайных задач: ALNS находит оптимум, доказанный CP-SAT", "random instances where ALNS finds the optimum CP-SAT proves"),
        },
        { value: `<${NBSP}${n(F.dispatch_p95_ms)}${NBSP}${t("мс", "ms")}`, label: t("на ответ по новой заявке в 95% случаев", "to answer a new order in 95% of cases") },
        {
          value: `${this.range(F.ladder_m60_range_pct)}%`,
          label: t("меньше пробег, если заявка приходит за час до готовности груза (модель)", "less distance when orders come an hour before the cargo is ready (model)"),
          color: C.accent2,
        },
      ];
      const tw = (CW - 3 * 0.3) / 4;
      tiles.forEach((tile, i) => this.stat(s, `stat ${i + 1}`, { x: MX + i * (tw + 0.3), y: TOP, w: tw, h: 2.1, ...tile }));
      const cards = [
        {
          head: t("Что это", "What it is"),
          body: t(
            "Открытый движок маршрутизации: развоз, забор с доставкой и перевозка людей в одной модели. Поиск — ALNS на ядре Rust, оптимум малых задач доказывают CP-SAT и MIP. CLI, HTTP-сервис и Docker.",
            "An open routing engine: delivery, pickup and delivery, and passenger trips in one model. The search is ALNS on a Rust kernel; CP-SAT and MIP prove the optimum of small instances. CLI, HTTP service and Docker.",
          ),
        },
        {
          head: t("Следующий шаг", "Next step"),
          body: t(
            "Пилот: две недели на истории перевозчика, бесплатно и на его серверах. Отчёт — пробег, машины, выполненные заявки, перерывы водителей и рубли по его ставкам.",
            "A pilot: two weeks on a carrier's history, free and on its own servers. The report covers distance, vehicles, orders served, drivers' breaks and roubles at the carrier's rates.",
          ),
        },
      ];
      const cw = (CW - 0.3) / 2;
      cards.forEach((card, i) => {
        const x = MX + i * (cw + 0.3);
        this.card(s, `card ${i + 1}`, { x, y: 4.55, w: cw, h: 1.98 });
        this.text(s, `card ${i + 1} head`, card.head, { x: x + 0.3, y: 4.78, w: cw - 0.6, h: 0.35, fontSize: 16, bold: true });
        this.text(s, `card ${i + 1} body`, card.body, { x: x + 0.3, y: 5.2, w: cw - 0.6, h: 1.15, fontSize: 14, color: C.text1 });
      });
    }

    pres.addSection({ title: SECTIONS.problem });

    // 3 ---------------------------------------------------------------- problem
    {
      const s = this.slide({
        section: SECTIONS.problem,
        key: "03 problem",
        kicker: t("Задача", "The problem"),
        title: t(
          "Короткий маршрут бесполезен, если водителю негде отдохнуть или машина опоздает в час пик",
          "A short route is no use if the driver has nowhere to rest or the vehicle is late in rush hour",
        ),
        source: t(
          "Синтетические дни, ALNS, каждый план проверен верификатором: docs/benchmarks/rules.md",
          "Synthetic days, ALNS, every plan checked by the verifier: docs/benchmarks/rules.md",
        ),
        notes: t(
          "Задача перевозчика — не самый короткий маршрут, а план, который водитель выполнит. Справа — что случается, если правило не учесть. План без нормы 4,5 часа за рулём и 45 минут отдыха оставляет 4–6 маршрутов, где перерыв поставить некуда. План на скоростях свободной дороги опаздывает в часы пик на 8–13 маршрутах. Один рейс на машину успевает только к 52–55 магазинам из 60, а два рейса закрывают все 60.",
          "A carrier does not need the shortest route but a plan the driver can carry out. On the right is what happens when a rule is left out. A plan made without the 4.5-hour driving and 45-minute rest rule leaves 4–6 routes with no room for a break. A plan made at free-flow speeds runs late in rush hours on 8–13 routes. One trip per vehicle reaches only 52–55 of 60 stores, while two trips cover all 60.",
        ),
      });
      this.text(s, "rules head", t("Одна модель учитывает", "One model covers"), { x: MX, y: TOP, w: 6.7, h: 0.35, fontSize: 16, bold: true });
      const rules = [
        t("Окна погрузки и выгрузки", "Loading and unloading windows"),
        t("Пары «забор — доставка»", "Pickup and delivery pairs"),
        t("Вес, объём и паллеты", "Weight, volume and pallets"),
        t("Свои и наёмные машины разных типов", "Own and hired vehicles of several types"),
        t("Режим труда и отдыха водителя", "Drivers' hours and rest"),
        t("Несколько рейсов за смену", "Several trips per shift"),
        t("Скорость по часам суток", "Speed by time of day"),
        t("Заявки в течение дня", "Orders arriving during the day"),
      ];
      const chipW = 3.3;
      rules.forEach((rule, i) => {
        const x = MX + (i % 2) * (chipW + 0.15);
        const y = 2.72 + Math.floor(i / 2) * 0.86;
        this.card(s, `rule ${i + 1}`, { x, y, w: chipW, h: 0.7, rectRadius: 0.12 });
        s.addShape(pres.ShapeType.ellipse, { objectName: `${s.key}: rule ${i + 1} dot`, x: x + 0.24, y: y + 0.28, w: 0.14, h: 0.14, fill: { color: C.accent1 }, line: { type: "none" } });
        this.text(s, `rule ${i + 1} text`, rule, { x: x + 0.52, y, w: chipW - 0.66, h: 0.7, valign: "middle" });
      });
      const rx = 7.75;
      const rw = W - MX - rx;
      this.text(s, "risks head", t("Если правило не учесть", "If a rule is left out"), { x: rx, y: TOP, w: rw, h: 0.35, fontSize: 16, bold: true });
      const risks = [
        { value: this.range(F.rules.no_break_routes), label: t("маршрутов в дне из 120 заказов, где водителю негде поставить перерыв", "routes in a 120-order day with no room for the driver's break") },
        { value: this.range(F.rules.late_routes), label: t("маршрутов того же дня опаздывают в часы пик, если план строить на скоростях свободной дороги", "routes of the same day run late in rush hours when the plan assumes free-flow speeds") },
        {
          value: t(`${this.range(F.rules.one_trip_stores)} из ${F.rules.stores}`, `${this.range(F.rules.one_trip_stores)} of ${F.rules.stores}`),
          label: t("магазинов успевает парк за один рейс на машину; два рейса закрывают все 60", "stores the fleet reaches with one trip per vehicle; two trips cover all 60"),
        },
      ];
      risks.forEach((risk, i) => {
        const y = 2.72 + i * 1.24;
        this.text(s, `risk ${i + 1} value`, risk.value, { x: rx, y, w: rw, h: 0.5, fontSize: 30, bold: true, color: C.accent2 });
        this.text(s, `risk ${i + 1} label`, risk.label, { x: rx, y: y + 0.52, w: rw, h: 0.62, color: C.text1 });
      });
    }

    // 3a ---------------------------------------------------------------- why now
    {
      const u = F.ups_orion;
      const s = this.slide({
        section: SECTIONS.problem,
        key: "03a why now",
        kicker: t("Почему сейчас", "Why now"),
        title: t(
          "Правила для водителей и рейсов строже, а план до выезда по-прежнему никто не проверяет",
          "Rules for drivers and trips are tightening, yet nobody checks a plan before departure",
        ),
        source: t(
          "Приказы Минтранса № 160 и 485, 140-ФЗ: docs/investor.md · UPS ORION: INFORMS, 2016, оценка UPS",
          "Transport ministry orders 160 and 485, law 140-FZ: docs/investor.md · UPS ORION: INFORMS, 2016, UPS estimate",
        ),
        notes: t(
          `Диспетчерская система выдаёт план, и до выезда никто не проверяет, что его можно выполнить по правилам. Ошибку замечают, когда машина уже опоздала или водитель нарушил режим отдыха. Тем временем правила строже: с 1 сентября 2026 года действует приказ Минтранса № 160 о режиме труда и отдыха, в тот же день стали обязательны электронные перевозочные документы, а с 1 марта 2027 года тахографы ставят только из госреестра. Мировой ориентир — UPS ORION: по оценке UPS, оптимизация маршрутов экономит около ${u.miles_m} млн миль и ${u.gallons_m} млн галлонов топлива в год. Но путь от идеи до полного внедрения занял больше ${u.years} лет: эффект дали данные о реальных днях и доверие водителей, а не один алгоритм. Поэтому здесь начинают с проверки плана и ретроспективы на истории перевозчика.`,
          `A dispatch system issues a plan, and nobody checks before departure that it can be driven within the rules. The error shows when the vehicle is already late or the driver has broken the rest rules. Meanwhile the rules are tightening: since 1 September 2026 a new Ministry of Transport order on drivers' working and rest time applies, electronic transport documents became mandatory the same day, and from 1 March 2027 tachographs must come from the state register. The world reference is UPS ORION: by UPS's estimate, route optimisation saves about ${u.miles_m} million miles and ${u.gallons_m} million gallons of fuel a year. But it took more than ${u.years} years from idea to full deployment: the effect came from data on real days and from drivers' trust, not from an algorithm alone. That is why this project starts with checking plans and a retrospective on a carrier's history.`,
        ),
      });
      const lw = 6.55;
      this.text(s, "rules head", t("Что меняется в России", "What changes in Russia"), { x: MX, y: TOP, w: lw, h: 0.4, fontSize: 16, bold: true });
      const rules = [
        ["01.09.2026", t("Приказ Минтранса № 160: новый режим труда и отдыха водителей", "Ministry of Transport order 160: new working and rest time rules for drivers")],
        ["01.09.2026", t("Электронные перевозочные документы обязательны (140-ФЗ): план и факт рейса есть в цифре", "Electronic transport documents are mandatory (law 140-FZ): a trip's plan and actuals become digital")],
        ["01.03.2027", t("Тахографы — только из госреестра и только в зарегистрированных мастерских (приказ № 485)", "Tachographs only from the state register, fitted only in registered workshops (order 485)")],
      ];
      rules.forEach(([date, body], i) => {
        const y = TOP + 0.6 + i * 0.9;
        this.text(s, `rule ${i + 1} date`, date, { x: MX, y, w: 1.75, h: 0.5, fontSize: 18, bold: true, color: C.accent4 });
        this.text(s, `rule ${i + 1} body`, body, { x: MX + 1.85, y, w: lw - 1.85, h: 0.85, color: C.text1 });
      });
      this.text(
        s,
        "point",
        t(
          "Чем больше планов составляют программы, тем нужнее проверка, которая отвечает не «похоже на правду», а «расписание есть» или «не хватает 8,8 минуты».",
          "The more plans software writes, the more a check is needed that answers not ‘looks right’ but ‘a schedule exists’ or ‘8.8 minutes are missing’.",
        ),
        { x: MX, y: 5.6, w: lw, h: 0.95, fontSize: 15, bold: true },
      );
      const cx = 7.55;
      const cw = W - MX - cx;
      this.card(s, "case", { x: cx, y: TOP, w: cw, h: 4.37 });
      this.text(s, "case head", t("Мировой ориентир: UPS ORION", "World reference: UPS ORION"), { x: cx + 0.3, y: TOP + 0.25, w: cw - 0.6, h: 0.4, fontSize: 16, bold: true });
      this.text(s, "case value", t(`≈ ${u.miles_m} млн миль`, `≈ ${u.miles_m} million miles`), { x: cx + 0.3, y: TOP + 0.72, w: cw - 0.6, h: 0.7, fontSize: 36, bold: true, color: C.accent1 });
      this.text(
        s,
        "case label",
        t(`и ${u.gallons_m} млн галлонов топлива в год экономит оптимизация маршрутов UPS, по оценке компании`, `and ${u.gallons_m} million gallons of fuel a year saved by UPS's route optimisation, by the company's estimate`),
        { x: cx + 0.3, y: TOP + 1.47, w: cw - 0.6, h: 0.8, color: C.text1 },
      );
      this.text(s, "case lesson head", t("Урок", "The lesson"), { x: cx + 0.3, y: TOP + 2.4, w: cw - 0.6, h: 0.36, fontSize: 15, bold: true });
      this.text(
        s,
        "case lesson",
        t(
          `От идеи до полного внедрения — больше ${u.years} лет. Эффект дали данные о реальных днях и доверие водителей. Поэтому здесь сначала проверка плана и ретроспектива, а не замена системы.`,
          `More than ${u.years} years from idea to full deployment. The effect came from data on real days and drivers' trust. So this project starts with checking plans and a retrospective, not with replacing a system.`,
        ),
        { x: cx + 0.3, y: TOP + 2.78, w: cw - 0.6, h: 1.45, color: C.text1 },
      );
    }

    // 4 ---------------------------------------------------------------- architecture
    {
      const s = this.slide({
        section: SECTIONS.problem,
        key: "04 architecture",
        kicker: t("Как устроено", "How it works"),
        title: t(
          "Поиск и проверка разделены: верификатор не делит код с решателем",
          "Search and checking are separate: the verifier shares no code with the solver",
        ),
        source: t("docs/architecture.ru.md · src/mobiroute", "docs/architecture.md · src/mobiroute"),
        notes: t(
          "Путь плана в четыре шага. На входе — заказы, окна, груз, машины и смены: JSON, таблицы из Excel или координаты. Поиск — ALNS на ядре Rust; малые задачи решают точно CP-SAT и MIP; заявки по ходу дня ставит диспетчер вставок. Потом план заново считает верификатор: ему доступны только модель, расписание, стоимость и время в пути, и тест следит, чтобы он ничего не импортировал из поиска. На выходе — план, маршрутные листы, карта и вердикт с причинами в минутах.",
          "A plan goes through four steps. The input is orders, windows, cargo, vehicles and shifts: JSON, Excel tables or coordinates. The search is ALNS on a Rust kernel; CP-SAT and MIP solve small instances exactly; an insertion dispatcher places orders during the day. Then the verifier recomputes the plan from scratch: it sees only the model, the schedule, the cost and the travel times, and a test makes sure it imports nothing from the search. The output is a plan, route sheets, a map and a verdict with reasons in minutes.",
        ),
      });
      const steps = [
        [t("Вход", "Input"), t("Заказы, окна, груз, машины и смены: JSON, таблицы Excel или координаты", "Orders, windows, cargo, vehicles, shifts: JSON, Excel tables or coordinates")],
        [t("Поиск", "Search"), t("ALNS на ядре Rust, точные CP-SAT и MIP, вставка заявок по ходу дня", "ALNS on a Rust kernel, exact CP-SAT and MIP, orders inserted during the day")],
        [t("Проверка", "Check"), t("Верификатор заново считает время, груз, перерывы и стоимость", "The verifier recomputes times, loads, breaks and cost from scratch")],
        [t("Выход", "Output"), t("План, маршрутные листы, карта и вердикт с причинами в минутах", "A plan, route sheets, a map and a verdict with reasons in minutes")],
      ];
      const gap = 0.55;
      const bw = (CW - 3 * gap) / 4;
      const by = 2.3;
      const bh = 2.75;
      steps.forEach(([head, body], i) => {
        const x = MX + i * (bw + gap);
        const key = i === 2;
        this.card(s, `step ${i + 1}`, { x, y: by, w: bw, h: bh, fill: { color: key ? C.accent1 : C.background2 } });
        this.badge(s, `step ${i + 1} number`, String(i + 1), x + 0.25, by + 0.25, key ? { fill: C.background1, color: C.accent1 } : {});
        this.text(s, `step ${i + 1} head`, head, { x: x + 0.25, y: by + 0.88, w: bw - 0.5, h: 0.4, fontSize: 18, bold: true, color: key ? C.background1 : C.text1 });
        this.text(s, `step ${i + 1} body`, body, { x: x + 0.25, y: by + 1.36, w: bw - 0.5, h: 1.1, color: key ? C.background1 : C.text1 });
        if (i < 3) {
          s.addShape(pres.ShapeType.line, {
            objectName: `${s.key}: arrow ${i + 1}`,
            x: x + bw + 0.1,
            y: by + bh / 2,
            w: gap - 0.2,
            h: 0,
            line: { color: HEX.gray, width: 2, endArrowType: "triangle" },
          });
        }
      });
      this.text(
        s,
        "refusal",
        t(
          "Решатель, который не знает какое-то правило задачи, отказывается от неё с кодом ошибки, а не возвращает план, молча нарушающий правило.",
          "A solver that does not know one of the instance's rules refuses it with an error code instead of returning a plan that silently breaks the rule.",
        ),
        { x: MX, y: 5.25, w: CW, h: 0.62, fontSize: 16, color: C.text1 },
      );
      this.card(s, "stack", { x: MX, y: 6.0, w: CW, h: 0.56, rectRadius: 0.12 });
      this.text(
        s,
        "stack text",
        t(
          "CLI, HTTP-сервис и Docker · Python 3.12+ и ядро на Rust через PyO3 · лицензия MIT",
          "CLI, HTTP service and Docker · Python 3.12+ with a Rust kernel through PyO3 · MIT licence",
        ),
        { x: MX + 0.3, y: 6.0, w: CW - 0.6, h: 0.56, valign: "middle", color: C.text1 },
      );
    }

    // 5 ---------------------------------------------------------------- certificate
    {
      const s = this.slide({
        section: SECTIONS.problem,
        key: "05 certificate",
        kicker: t("Проверка", "The check"),
        title: t(
          "Если рейс невозможен, проверка называет мешающие правила и сколько минут не хватает",
          "When a trip cannot be driven, the check names the conflicting rules and the minutes missing",
        ),
        source: t(
          "Пример из README: поставщик открывается в 09:00, погрузка 26 мин, дорога 162,8 мин, клиент принимает до 12:00",
          "Example from the README: the supplier opens at 09:00, loading takes 26 min, the drive 162.8 min, the customer accepts until 12:00",
        ),
        notes: t(
          "Каждое правило расписания — неравенство между двумя моментами времени, то есть дуга в графе. Если в графе есть цикл отрицательного веса, расписания нет ни при каком выборе времени, а вес цикла — ровно столько минут, сколько не хватает. Здесь: поставщик открывается в 09:00, погрузка 26 минут, дорога 162,8 минуты, клиент принимает до 12:00. Проверить можно в уме: 540 + 26 + 162,8 − 720 = 8,8. Логисту видно, что менять: окно клиента или время у поставщика.",
          "Each scheduling rule is an inequality between two moments in time, that is, an arc in a graph. If the graph holds a cycle of negative weight, no choice of times works, and the cycle weight is exactly the number of minutes missing. Here the supplier opens at 09:00, loading takes 26 minutes, the drive 162.8 minutes, and the customer accepts until 12:00. You can check it by hand: 540 + 26 + 162.8 − 720 = 8.8. The planner sees what to change: the customer's window or the supplier's hours.",
        ),
      });
      // The difference-constraint graph of the README example, drawn as shapes so it stays
      // sharp and editable: three moments in time, one arc per rule, a cycle of weight −8.8.
      const dec = (v) => n(v, 1);
      this.card(s, "graph card", { x: MX, y: TOP, w: 6.55, h: 3.05 });
      const node = { z: [1.8, 3.85], c: [4.55, 2.82], p: [4.55, 4.75] };
      const r = 0.3;
      const arc = (name, from, to, { head = "end" } = {}) => {
        const [x1, y1] = node[from];
        const [x2, y2] = node[to];
        const len = Math.hypot(x2 - x1, y2 - y1);
        const [ux, uy] = [(x2 - x1) / len, (y2 - y1) / len];
        const a = [x1 + ux * (r + 0.05), y1 + uy * (r + 0.05)];
        const b = [x2 - ux * (r + 0.07), y2 - uy * (r + 0.07)];
        s.addShape(pres.ShapeType.line, {
          objectName: `${s.key}: arc ${name}`,
          x: Math.min(a[0], b[0]),
          y: Math.min(a[1], b[1]),
          w: Math.abs(b[0] - a[0]),
          h: Math.abs(b[1] - a[1]),
          flipH: b[0] < a[0],
          flipV: b[1] < a[1],
          line: { color: HEX.orange, width: 2.25, [head === "end" ? "endArrowType" : "beginArrowType"]: "triangle" },
        });
      };
      arc("0 to c", "z", "c");
      arc("c to p", "c", "p");
      arc("p to 0", "p", "z");
      const names = {
        z: ["0", t("начало отсчёта", "time origin")],
        c: ["c", t("клиент", "customer")],
        p: ["p", t("поставщик", "supplier")],
      };
      for (const [key, [letter, label]] of Object.entries(names)) {
        const [cx, cy] = node[key];
        s.addShape(pres.ShapeType.ellipse, { objectName: `${s.key}: node ${letter}`, x: cx - r, y: cy - r, w: 2 * r, h: 2 * r, fill: { color: C.background1 }, line: { color: HEX.ink2, width: 1.75 } });
        this.text(s, `node ${letter} letter`, letter, { x: cx - r, y: cy - r, w: 2 * r, h: 2 * r, fontSize: 18, bold: true, align: "center", valign: "middle" });
        const place = key === "z" ? { x: cx - 0.9, y: cy + r + 0.06, w: 1.8, h: 0.26, align: "center" } : { x: cx + r + 0.14, y: cy - 0.13, w: 1.7, h: 0.26 };
        this.text(s, `node ${letter} name`, label, { ...place, fontSize: 12, color: C.text2, valign: "middle" });
      }
      const weights = [
        ["+720", "B_c ≤ 12:00", { x: 1.25, y: 2.62, w: 1.8, align: "right" }],
        [`${MINUS}${dec(188.8)}`, `B_c ≥ B_p + 26 + ${dec(162.8)}`, { x: 4.74, y: 3.52, w: 2.3, align: "left" }],
        [`${MINUS}540`, "B_p ≥ 09:00", { x: 1.3, y: 4.62, w: 1.8, align: "right" }],
      ];
      weights.forEach(([weight, rule, place], i) => {
        this.text(
          s,
          `arc ${i + 1} label`,
          [
            { text: weight, options: { fontSize: 16, bold: true, color: C.text1, breakLine: true } },
            { text: rule, options: { fontSize: 12, color: C.text2 } },
          ],
          { ...place, h: 0.55 },
        );
      });
      const fx = 7.5;
      const fw = W - MX - fx;
      this.text(s, "cycle head", t("Отрицательный цикл — это сертификат", "A negative cycle is the certificate"), { x: fx, y: TOP, w: fw, h: 0.34, fontSize: 16, bold: true });
      this.text(s, "cycle sum", `720 ${MINUS} ${dec(188.8)} ${MINUS} 540 = ${MINUS}${dec(8.8)}${NBSP}${t("мин", "min")}`, { x: fx, y: 2.62, w: fw, h: 0.52, fontSize: 26, bold: true, color: C.accent4 });
      this.text(
        s,
        "cycle meaning",
        t(
          "Вес цикла меньше нуля: рейс невозможен при любом расписании, не хватает 8,8 минуты. Каждая дуга — одно правило вида B_v − B_u ≤ w.",
          "The cycle weight is negative: no schedule exists, and 8.8 minutes are missing. Each arc is one rule of the form B_v − B_u ≤ w.",
        ),
        { x: fx, y: 3.25, w: fw, h: 0.95, color: C.text1 },
      );
      this.text(
        s,
        "any plan",
        t(
          "Так же проверяется план из любой системы. Код возврата: 0 — выполним, 2 — нет, 3 — выполним, но обязательные заказы не взяты.",
          "A plan from any system is checked the same way. Exit code 0: the plan holds; 2: it does not; 3: it holds but leaves out required orders.",
        ),
        { x: fx, y: 4.3, w: fw, h: 0.95, color: C.text1 },
      );
      const lines =
        this.lang === "ru"
          ? [
              "$ mobiroute vrp-verify --instance examples/transfer.json --plan examples/transfer-plan.json",
              "transfer: план невыполним (1 нарушение); обслужено 1 из 1; машин 1; расстояние 282,80; стоимость 282,80",
              "маршрут 1 (truck): расписания нет, не хватает 8,8 мин",
            ]
          : [
              "$ mobiroute vrp-verify --instance examples/transfer.json --plan examples/transfer-plan.json --lang en",
              "transfer: INFEASIBLE (1 violation); served 1/1; vehicles 1; distance 282.80; cost 282.80",
              "route 1 (truck): no schedule exists, 8.8 min short",
            ];
      this.card(s, "terminal", { x: MX, y: 5.45, w: CW, h: 1.12, fill: { color: C.text1 }, rectRadius: 0.12 });
      this.text(
        s,
        "terminal text",
        [
          { text: lines[0], options: { color: C.accent6, breakLine: true } },
          { text: lines[1], options: { color: C.background1, breakLine: true } },
          { text: lines[2], options: { color: HEX.darkOrange, bold: true } },
        ],
        { x: MX + 0.3, y: 5.45, w: CW - 0.6, h: 1.12, fontSize: 12, fontFace: "Courier New", valign: "middle", lineSpacingMultiple: 1.1 },
      );
    }

    // 6 ---------------------------------------------------------------- methods
    {
      const s = this.slide({
        section: SECTIONS.problem,
        key: "06 methods",
        kicker: t("Методы", "Methods"),
        title: t("Метод выбирается по размеру задачи и сроку ответа", "The method follows the size of the task and the time to answer"),
        source: t("docs/reading.md, раздел «Какой метод когда»", "docs/reading.md, section on which method to use when"),
        notes: t(
          "Один движок, несколько методов, и выбор между ними — по размеру задачи и сроку ответа. Малую задачу решают точно: CP-SAT и та же модель как MIP на SCIP, HiGHS и CBC. Утренний план на сотни заказов строит ALNS; это не доказательство, поэтому разрыв к лучшему известному решению опубликован по каждому эталону. Новую заявку диспетчер вставляет в непроехавшую часть маршрута за доли миллисекунды. Режим auto выбирает сам и печатает причину.",
          "One engine, several methods, chosen by the size of the task and the time to answer. A small instance is solved exactly: CP-SAT, and the same model as MIP on SCIP, HiGHS and CBC. A morning plan for hundreds of orders comes from ALNS; that is not a proof, so the gap to the best known solution is published for every instance. The dispatcher inserts a new order into the undriven part of a route in a fraction of a millisecond. The auto mode chooses by itself and prints the reason.",
        ),
      });
      const head = (value) => ({ text: value, options: { bold: true, fontSize: 12, color: C.text2, lang: this.L, border: [null, null, { type: "solid", pt: 1, color: HEX.line }, null], margin: [2, 8, 6, 0] } });
      const cell = (value, extra = {}) => ({ text: value, options: { fontSize: 14, color: C.text1, lang: this.L, border: [null, null, { type: "solid", pt: 0.75, color: HEX.line }, null], margin: [7, 8, 7, 0], valign: "middle", ...extra } });
      const rows = [
        [head(t("Ситуация", "Situation")), head(t("Метод", "Method")), head(t("Что даёт", "What it gives"))],
        [
          cell(t("Малая задача, нужен доказанный оптимум", "Small instance, a proven optimum is needed"), { bold: true }),
          cell(t("CP-SAT; та же модель как MIP на SCIP, HiGHS и CBC", "CP-SAT; the same model as MIP on SCIP, HiGHS and CBC")),
          cell(t("Доказанный оптимум; на 40 задачах из 40 ALNS с ним совпал", "A proven optimum; ALNS matched it on 40 of 40 instances")),
        ],
        [
          cell(t("План на утро, заказов много", "Morning plan, many orders"), { bold: true }),
          cell(t("ALNS на ядре Rust", "ALNS on the Rust kernel")),
          cell(t("Хороший план за секунды; разрыв к лучшему известному решению опубликован по каждому эталону", "A good plan in seconds; the gap to the best known solution is published for every instance")),
        ],
        [
          cell(t("Заявка пришла сейчас", "An order arrives now"), { bold: true }),
          cell(t("Вставка в непроехавшую часть маршрута", "Insertion into the undriven part of a route")),
          cell(t("Ответ быстрее 0,3 мс в 95% случаев; окна принятых заявок соблюдаются", "An answer under 0.3 ms in 95% of cases; accepted windows hold")),
        ],
        [
          cell(t("Раз в полчаса есть время переложить хвосты", "Half an hour to rework the tails"), { bold: true }),
          cell(t("Тот же ALNS по живому состоянию", "The same ALNS on the live state")),
          cell(t("Новый порядок, только если перерыв законен и проверенная стоимость падает", "A new sequence only if breaks stay legal and the verified cost falls")),
        ],
        [
          cell(t("Нужно сравнение с другим решателем", "A comparison with another solver"), { bold: true }),
          cell("OR-Tools Routing"),
          cell(t("Оба плана считает один верификатор", "One verifier scores both plans")),
        ],
      ];
      s.addTable(rows, { objectName: `${s.key}: table`, x: MX, y: TOP, w: CW, colW: [3.45, 3.7, 4.983] });
      this.text(
        s,
        "auto",
        [
          { text: "vrp-solve --solver auto", options: { fontFace: "Courier New", bold: true } },
          {
            text: t(
              " выбирает сам: до 16 заказов при бюджете от 10 с на дне без перерывов, рейсов и пробок — точная модель с тёплым стартом от ALNS, иначе ALNS; причину печатает.",
              " chooses by itself: up to 16 orders with a budget of 10 s or more on a day without breaks, trips or rush hours, the exact model warm-started from ALNS; otherwise ALNS. It prints the reason.",
            ),
          },
        ],
        { x: MX, y: 5.95, w: CW, h: 0.62, color: C.text1 },
      );
    }

    // 6a ---------------------------------------------------------------- products
    {
      const s = this.slide({
        section: SECTIONS.problem,
        key: "06a products",
        kicker: t("Путь к перевозчику", "Route to a carrier"),
        title: t(
          "Проверка встаёт поверх любой системы, поэтому начинать стоит с неё, а не с замены планировщика",
          "The check sits on top of any system, so it comes first, not a replacement planner",
        ),
        source: t("docs/investor.md, раздел «С чего начинать» · docs/benchmarks/realtime-dispatch.md", "docs/investor.md, section on where to start (in Russian) · docs/benchmarks/realtime-dispatch.md"),
        notes: t(
          "Чтобы продать перевозчику новый планировщик, придётся менять его систему. Проверку можно поставить поверх любой: план выгружается в JSON, а vrp-verify отвечает кодом 0, 2 или 3 и списком причин. Отсюда три продукта от простого к сложному. Аудит плана: какая доля маршрутов не имеет законного расписания, по каким причинам и на сколько минут. Библиотека для разработчиков TMS: проверка и вставка заказа как компонент чужой системы. Планировщик целиком — когда доверие уже заработано.",
          "Selling a carrier a new planner means changing its system. A check can sit on top of any system: the plan is exported as JSON, and vrp-verify answers with code 0, 2 or 3 and a list of reasons. Hence three products, from simple to complex. A plan audit: which share of routes has no legal schedule, why, and by how many minutes. A library for TMS developers: checking and order insertion as a component of someone else's system. The full planner, once trust is earned.",
        ),
      });
      const items = [
        [
          t("Аудит плана", "Plan audit"),
          t(
            "Для перевозчика или его заказчика: доля маршрутов без законного расписания, причины и минуты по каждому рейсу.",
            "For a carrier or its customer: the share of routes with no legal schedule, the reasons and the minutes for each trip.",
          ),
        ],
        [
          t("Библиотека для TMS", "A library for TMS"),
          t(
            "Проверка и вставка заказа как компонент чужой системы; вставка отвечает быстрее 0,3 мс в 95% случаев.",
            "Checking and order insertion as a component of another system; an insertion answers in under 0.3 ms in 95% of cases.",
          ),
        ],
        [
          t("Весь планировщик", "The full planner"),
          t(
            "Когда доверие заработано: утренний план, заявки по ходу дня, маршрутные листы и цены заказов.",
            "Once trust is earned: the morning plan, orders during the day, route sheets and order prices.",
          ),
        ],
      ];
      const pw = (CW - 2 * 0.3) / 3;
      items.forEach(([head, body], i) => {
        const x = MX + i * (pw + 0.3);
        this.card(s, `product ${i + 1}`, { x, y: TOP, w: pw, h: 2.25 });
        this.badge(s, `product ${i + 1} number`, String(i + 1), x + 0.28, TOP + 0.28);
        this.text(s, `product ${i + 1} head`, head, { x: x + 0.9, y: TOP + 0.28, w: pw - 1.15, h: 0.46, fontSize: 18, bold: true, valign: "middle" });
        this.text(s, `product ${i + 1} body`, body, { x: x + 0.28, y: TOP + 0.98, w: pw - 0.56, h: 1.15, color: C.text1 });
      });
      this.text(
        s,
        "how",
        [
          { text: t("Системе перевозчика менять ничего не нужно: ", "Nothing in the carrier's system has to change: "), options: { bold: true } },
          { text: t("план выгружается в JSON, а\u00a0", "the plan is exported as JSON, and ") },
          { text: "mobiroute vrp-verify", options: { fontFace: "Courier New", bold: true } },
          { text: t(" отвечает кодом 0, 2 или 3 и списком причин с минутами.", " answers with code 0, 2 or 3 and a list of reasons with minutes.") },
        ],
        { x: MX, y: 4.85, w: CW, h: 0.8, fontSize: 16, color: C.text1 },
      );
    }

    pres.addSection({ title: SECTIONS.evidence });

    // 7 ---------------------------------------------------------------- a2-16
    {
      const a = F.a2_16;
      const s = this.slide({
        section: SECTIONS.evidence,
        key: "07 a2-16",
        kicker: t("Точность", "Accuracy"),
        title: t(
          `На эталоне a2-16 ALNS за ${n(a.alns_s)} ${sec} находит оптимум, который CP-SAT доказывает за ${n(a.cpsat_s)} ${sec}`,
          `On instance a2-16, ALNS finds in ${n(a.alns_s)} ${sec} the optimum CP-SAT proves in ${n(a.cpsat_s)} ${sec}`,
        ),
        source: t(
          "docs/benchmarks/solver-lab-a2-16.md, exact-vs-alns.md · Cordeau a2-16 — эталон перевозки людей (DARP)",
          "docs/benchmarks/solver-lab-a2-16.md, exact-vs-alns.md · Cordeau a2-16 is a passenger-trip (DARP) benchmark",
        ),
        notes: t(
          `Одна задача — пять решателей. CP-SAT доказывает опубликованный оптимум ${n(a.optimum)} за ${n(a.cpsat_s)} с, SCIP — за ${n(a.scip_s)} с, HiGHS — за ${n(a.highs_s)} с, а CBC за 60 секунд оставляет разрыв ${a.cbc_gap_pct}%. ALNS приходит к тому же оптимуму за ${n(a.alns_s)} с, но сам доказать его не может, поэтому мы сверяем его с точными методами на многих задачах: на 40 случайных задачах полной модели он нашёл оптимум во всех 40, а если от части заказов выгоднее отказаться — в 87 из 90.`,
          `One instance, five solvers. CP-SAT proves the published optimum of ${n(a.optimum)} in ${n(a.cpsat_s)} s, SCIP in ${n(a.scip_s)} s, HiGHS in ${n(a.highs_s)} s, while CBC still has a ${a.cbc_gap_pct}% gap after 60 seconds. ALNS reaches the same optimum in ${n(a.alns_s)} s but cannot prove it, so we check it against the exact methods on many instances: on 40 random instances of the full model it found the optimum in all 40, and in 87 of 90 when dropping some orders pays.`,
        ),
      });
      const ih = 3.55;
      const iw = (ih * 928) / 920;
      const ix = W - MX - iw;
      const cw = ix - 0.4 - MX;
      this.text(s, "chart head", t(`Время до оптимума ${n(a.optimum)}, секунды`, `Time to the optimum of ${n(a.optimum)}, seconds`), { x: MX, y: TOP, w: cw, h: 0.32, fontSize: 15, bold: true });
      const legend = [
        [HEX.bar, t("доказывает оптимум", "proves the optimum")],
        [HEX.orange, t("находит, без доказательства", "finds it, no proof")],
        [HEX.gray, t("разрыв не закрыт за 60 с", "gap still open at 60 s")],
      ];
      let lx = MX;
      legend.forEach(([color, label], i) => {
        s.addShape(pres.ShapeType.rect, { objectName: `${s.key}: legend ${i + 1} mark`, x: lx, y: 2.66, w: 0.16, h: 0.16, fill: { color }, line: { type: "none" } });
        const lw = i === 1 ? 2.75 : 2.15;
        this.text(s, `legend ${i + 1}`, label, { x: lx + 0.24, y: 2.58, w: lw, h: 0.3, fontSize: 12, color: C.text2, valign: "middle" });
        lx += lw + 0.45;
      });
      this.chart(
        s,
        "times",
        pres.ChartType.bar,
        [
          {
            name: t("Секунды", "Seconds"),
            labels: [
              `CP-SAT · ${n(a.cpsat_s)} ${sec}`,
              `ALNS · ${n(a.alns_s)} ${sec}`,
              `SCIP · ${n(a.scip_s)} ${sec}`,
              `HiGHS · ${n(a.highs_s)} ${sec}`,
              t(`CBC · ${n(a.cbc_s, 1)} с, разрыв ${a.cbc_gap_pct}%`, `CBC · ${n(a.cbc_s, 1)} s, gap ${a.cbc_gap_pct}%`),
            ],
            values: [a.cpsat_s, a.alns_s, a.scip_s, a.highs_s, a.cbc_s],
          },
        ],
        {
          x: MX,
          y: 2.95,
          w: cw,
          h: 2.55,
          barDir: "bar",
          barGapWidthPct: 55,
          chartColors: [HEX.bar, HEX.orange, HEX.bar, HEX.bar, HEX.gray],
          catAxisOrientation: "maxMin",
          valAxisHidden: true,
          valAxisMinVal: 0,
          valAxisMaxVal: 60,
          layout: { x: 0.37, y: 0.03, w: 0.61, h: 0.94 },
          altText: t(
            `Время до оптимума a2-16: CP-SAT ${n(a.cpsat_s)} с, ALNS ${n(a.alns_s)} с, SCIP ${n(a.scip_s)} с, HiGHS ${n(a.highs_s)} с, CBC ${n(a.cbc_s, 1)} с с разрывом ${a.cbc_gap_pct}%`,
            `Time to the a2-16 optimum: CP-SAT ${n(a.cpsat_s)} s, ALNS ${n(a.alns_s)} s, SCIP ${n(a.scip_s)} s, HiGHS ${n(a.highs_s)} s, CBC ${n(a.cbc_s, 1)} s with a ${a.cbc_gap_pct}% gap`,
          ),
        },
      );
      const strip = [
        [t(`${F.exact_match.alns_matches} из ${F.exact_match.instances}`, `${F.exact_match.alns_matches} of ${F.exact_match.instances}`), t("задач по 8 заказов: ALNS находит оптимум, доказанный CP-SAT", "8-order instances: ALNS finds the optimum CP-SAT proves")],
        [t(`${F.selective_match.alns_matches} из ${F.selective_match.instances}`, `${F.selective_match.alns_matches} of ${F.selective_match.instances}`), t("если от части заказов выгоднее отказаться", "when dropping some orders pays")],
      ];
      const sw = (cw - 0.3) / 2;
      strip.forEach(([value, label], i) => {
        const x = MX + i * (sw + 0.3);
        this.card(s, `match ${i + 1}`, { x, y: 5.65, w: sw, h: 0.95, rectRadius: 0.12 });
        this.text(s, `match ${i + 1} value`, value, { x: x + 0.22, y: 5.65, w: 1.35, h: 0.95, fontSize: 22, bold: true, color: C.accent1, valign: "middle" });
        this.text(s, `match ${i + 1} label`, label, { x: x + 1.65, y: 5.65, w: sw - 1.85, h: 0.95, fontSize: 12, color: C.text1, valign: "middle" });
      });
      const box = this.image(s, "a2-16 routes", path.join(ASSETS, "routes-light.png"), { x: ix, y: TOP, h: ih }, t(
        "Оптимальный план a2-16, проверенный верификатором: два маршрута, синий и оранжевый",
        "The optimal a2-16 plan checked by the verifier: two routes, blue and orange",
      ));
      this.text(
        s,
        "routes caption",
        t(
          "Оптимальный план a2-16: 16 заявок, 2 машины. Закрашенные точки — забор, кольца — доставка, квадрат — депо.",
          "The optimal a2-16 plan: 16 requests, 2 vehicles. Filled marks are pickups, rings drop-offs, the square is the depot.",
        ),
        { x: ix, y: TOP + box.h + 0.12, w: iw, h: 0.75, fontSize: 12, color: C.text2 },
      );
    }

    // 8 ---------------------------------------------------------------- benchmarks
    {
      const s = this.slide({
        section: SECTIONS.evidence,
        key: "08 benchmarks",
        kicker: t("Открытые эталоны", "Public benchmarks"),
        title: t(
          `На ${F.instances} открытых эталонах медианный разрыв к лучшим известным решениям меньше 1%`,
          `Across ${F.instances} public instances the median gap to the best known solutions is under 1%`,
        ),
        source: t(
          "docs/benchmarks/vrp-public-benchmarks.md · python benchmark/vrp_benchmark.py",
          "docs/benchmarks/vrp-public-benchmarks.md · python benchmark/vrp_benchmark.py",
        ),
        notes: t(
          "Четыре семейства открытых эталонов из литературы: окна (Solomon), забор и доставка (Sartori–Buriol, Li & Lim) и перевозка людей (Cordeau). Каждый план пересчитан тем же верификатором, а разрыв считается к лучшему известному решению. На Solomon число машин совпадает с лучшим известным на всех 56 задачах, медианный разрыв по расстоянию 0,5%. На Cordeau опубликованный оптимум найден на 19 задачах из 48. Таблицы по каждой задаче лежат в репозитории.",
          "Four families of public benchmarks from the literature: time windows (Solomon), pickup and delivery (Sartori–Buriol, Li & Lim) and passenger trips (Cordeau). The same verifier re-checked every plan, and the gap is to the best known solution. On Solomon the fleet size matches the best known on all 56 instances, with a median distance gap of 0.5%. On Cordeau the published optimum is found on 19 of 48 instances. Per-instance tables are in the repository.",
        ),
      });
      const fam = [
        {
          name: "Solomon",
          kind: t("VRPTW · окна", "VRPTW · time windows"),
          count: F.solomon.instances,
          body: t(
            `На всех ${F.solomon.at_reference_fleet} — число машин лучшего известного решения; медианный разрыв ${n(F.solomon.median_gap_pct, 1)}%, худший ${n(F.solomon.max_gap_pct, 1)}%`,
            `All ${F.solomon.at_reference_fleet} at the best known fleet size; median gap ${n(F.solomon.median_gap_pct, 1)}%, worst ${n(F.solomon.max_gap_pct, 1)}%`,
          ),
        },
        {
          name: "Cordeau",
          kind: t("DARP · перевозка людей", "DARP · passenger trips"),
          count: F.cordeau.instances,
          body: t(
            `Опубликованный оптимум на ${F.cordeau.matched_reference} задачах; средний разрыв ${n(F.cordeau.mean_gap_pct, 1)}%`,
            `The published optimum on ${F.cordeau.matched_reference} instances; mean gap ${n(F.cordeau.mean_gap_pct, 1)}%`,
          ),
        },
        {
          name: "Sartori–Buriol",
          kind: t("PDPTW · забор и доставка", "PDPTW · pickup and delivery"),
          count: F.sartori_buriol.instances,
          body: t(
            `${F.sartori_buriol.at_reference_fleet} — с числом машин лучшего известного решения; медианный разрыв ${n(F.sartori_buriol.median_gap_pct)}%`,
            `${F.sartori_buriol.at_reference_fleet} at the best known fleet size; median gap ${n(F.sartori_buriol.median_gap_pct)}%`,
          ),
        },
        {
          name: "Li & Lim",
          kind: t("PDPTW · забор и доставка", "PDPTW · pickup and delivery"),
          count: F.lilim.instances,
          body: t("Совпадает с лучшим известным решением", "Matches the best known solution"),
        },
      ];
      const fw = (CW - 3 * 0.3) / 4;
      fam.forEach((f, i) => {
        const x = MX + i * (fw + 0.3);
        this.card(s, `family ${i + 1}`, { x, y: TOP, w: fw, h: 3.4 });
        this.text(s, `family ${i + 1} name`, f.name, { x: x + 0.25, y: TOP + 0.22, w: fw - 0.5, h: 0.36, fontSize: 18, bold: true });
        this.text(s, `family ${i + 1} kind`, f.kind, { x: x + 0.25, y: TOP + 0.6, w: fw - 0.5, h: 0.3, fontSize: 12, color: C.text2 });
        this.text(
          s,
          `family ${i + 1} count`,
          [
            { text: String(f.count), options: { fontSize: 40, bold: true, color: C.accent1 } },
            { text: ` ${t(f.count === 1 ? "задача" : "задач", f.count === 1 ? "instance" : "instances")}`, options: { fontSize: 14, color: C.text2 } },
          ],
          { x: x + 0.25, y: TOP + 0.98, w: fw - 0.5, h: 0.7, valign: "bottom" },
        );
        this.text(s, `family ${i + 1} body`, f.body, { x: x + 0.25, y: TOP + 1.82, w: fw - 0.5, h: 1.42, color: C.text1 });
      });
      this.badge(s, "verified mark", "✓", MX, 5.95, { size: 0.42, fill: C.accent3 });
      this.text(
        s,
        "verified",
        t(
          `Все ${F.instances} планов прошли верификатор. Разрыв — к лучшему известному решению из литературы; таблицы по каждой задаче — в репозитории.`,
          `All ${F.instances} plans passed the verifier. The gap is to the best known solution in the literature; per-instance tables are in the repository.`,
        ),
        { x: MX + 0.62, y: 5.82, w: CW - 0.62, h: 0.68, fontSize: 15, valign: "middle" },
      );
    }

    // 9 ---------------------------------------------------------------- comparison
    {
      const o = F.ortools;
      const f = F.solomon_fleet;
      const s = this.slide({
        section: SECTIONS.evidence,
        key: "09 comparison",
        kicker: t("Сравнение", "Comparison"),
        title: t(
          `При равном времени движок не уступает OR-Tools ни на одной из ${o.instances} задач`,
          `At equal time the engine is never behind OR-Tools on any of ${o.instances} instances`,
        ),
        source: t(
          "docs/benchmarks/ortools-vs-alns.md, solvers.md · один поток, оба плана проверяет один верификатор",
          "docs/benchmarks/ortools-vs-alns.md, solvers.md · one thread, one verifier scores both plans",
        ),
        notes: t(
          `Сравнение при равном времени и на одном верификаторе. Против OR-Tools в открытой конфигурации PCI + GLS: ${o.instances} задач по ${o.seconds} секунд, лучше на ${o.better}, одинаково на ${o.equal}, хуже ни на одной; грузовые дни со смешанным парком на ${this.range(o.cargo_cheaper_pct)}% дешевле и на ${this.range(o.cargo_fewer_vehicles)} машины меньше. На Solomon, где сначала считается число машин, движок держит число машин лучшего известного решения на всех ${f.engine} задачах, PyVRP — на ${f.pyvrp}. Где мы уступаем, тоже сказано: на задачах в 1000 клиентов при оценке только по расстоянию впереди PyVRP.`,
          `A comparison at equal time on one verifier. Against OR-Tools in the open PCI + GLS configuration: ${o.instances} instances at ${o.seconds} seconds each, better on ${o.better}, equal on ${o.equal}, worse on none; freight days with a mixed fleet are ${this.range(o.cargo_cheaper_pct)}% cheaper with ${this.range(o.cargo_fewer_vehicles)} fewer vehicles. On Solomon, where the fleet size counts first, the engine holds the best known fleet size on all ${f.engine} instances, PyVRP on ${f.pyvrp}. Where we are behind is said as well: on 1,000-customer instances scored by distance alone PyVRP is ahead.`,
        ),
      });
      const lw = 6.75;
      this.text(
        s,
        "chart head",
        t(
          `Сколько из ${F.solomon.instances} задач Solomon решено с числом машин лучшего известного решения, по ${f.seconds} с`,
          `How many of ${F.solomon.instances} Solomon instances reach the best known fleet size, ${f.seconds} s each`,
        ),
        { x: MX, y: TOP, w: lw, h: 0.62, fontSize: 15, bold: true },
      );
      this.chart(
        s,
        "solomon fleet",
        pres.ChartType.bar,
        [{ name: t("Задачи", "Instances"), labels: ["MobiRoute", "PyVRP", "VROOM", "jsprit"], values: [f.engine, f.pyvrp, f.vroom, f.jsprit] }],
        {
          x: MX,
          y: 2.95,
          w: lw,
          h: 3.55,
          barDir: "col",
          barGapWidthPct: 45,
          chartColors: [HEX.bar, HEX.gray, HEX.gray, HEX.gray],
          valAxisHidden: true,
          valAxisMinVal: 0,
          valAxisMaxVal: 64,
          showValue: true,
          dataLabelPosition: "outEnd",
          dataLabelFormatCode: "0",
          dataLabelFontSize: 16,
          altText: t(
            `Задачи Solomon с числом машин лучшего известного решения: SynAPS-MobiRoute ${f.engine}, PyVRP ${f.pyvrp}, VROOM ${f.vroom}, jsprit ${f.jsprit} из 56`,
            `Solomon instances at the best known fleet size: SynAPS-MobiRoute ${f.engine}, PyVRP ${f.pyvrp}, VROOM ${f.vroom}, jsprit ${f.jsprit} of 56`,
          ),
        },
      );
      const rx = 7.8;
      const rw = W - MX - rx;
      this.text(s, "ortools head", t(`Против OR-Tools: ${o.instances} задач по ${o.seconds} ${sec}`, `Against OR-Tools: ${o.instances} instances, ${o.seconds} ${sec} each`), { x: rx, y: TOP, w: rw, h: 0.34, fontSize: 15, bold: true });
      const tally = [
        [String(o.better), t("лучше", "better"), C.accent1],
        [String(o.equal), t("так же", "equal"), C.text1],
        [String(o.worse), t("хуже", "worse"), C.text1],
      ];
      const tw = (rw - 2 * 0.25) / 3;
      tally.forEach(([value, label, color], i) => {
        const x = rx + i * (tw + 0.25);
        this.card(s, `tally ${i + 1}`, { x, y: 2.68, w: tw, h: 1.38 });
        this.text(s, `tally ${i + 1} value`, value, { x, y: 2.8, w: tw, h: 0.72, fontSize: 40, bold: true, color, align: "center" });
        this.text(s, `tally ${i + 1} label`, label, { x, y: 3.55, w: tw, h: 0.34, fontSize: 14, color: C.text1, align: "center" });
      });
      this.text(s, "cargo value", `${this.range(o.cargo_cheaper_pct)}%`, { x: rx, y: 4.32, w: rw, h: 0.55, fontSize: 30, bold: true, color: C.accent1 });
      this.text(
        s,
        "cargo label",
        t(
          `дешевле грузовые дни со смешанным парком, и машин нужно на ${this.range(o.cargo_fewer_vehicles)} меньше`,
          `cheaper on freight days with a mixed fleet, with ${this.range(o.cargo_fewer_vehicles)} fewer vehicles`,
        ),
        { x: rx, y: 4.9, w: rw, h: 0.55, color: C.text1 },
      );
      this.text(
        s,
        "pyvrp",
        t(
          `Где уступаем: на задачах в 1000 клиентов при оценке только по расстоянию PyVRP ближе к лучшему известному решению — +${n(F.gh1000_gap_pct.pyvrp)}% против +${n(F.gh1000_gap_pct.engine)}%.`,
          `Where we are behind: on 1,000-customer instances scored by distance alone PyVRP is closer to the best known solution, +${n(F.gh1000_gap_pct.pyvrp)}% against +${n(F.gh1000_gap_pct.engine)}%.`,
        ),
        { x: rx, y: 5.62, w: rw, h: 0.9, fontSize: 13, color: C.text2 },
      );
    }

    // 10 ---------------------------------------------------------------- speed
    {
      const sp = F.speedup;
      const fz = F.fuzz;
      const s = this.slide({
        section: SECTIONS.evidence,
        key: "10 speed",
        kicker: t("Скорость", "Speed"),
        title: t(
          `Ядро на Rust ускоряет поиск в ${Math.floor(sp.eight_types)}–${Math.round(sp.darp)} раза и даёт те же планы бит в бит`,
          `The Rust kernel speeds the search up ${Math.floor(sp.eight_types)}–${Math.round(sp.darp)} times and returns the same plans bit for bit`,
        ),
        source: t(
          "docs/benchmarks/vrp-speed.md, realtime-dispatch.md · Linux x86_64, Python 3.13, один поток",
          "docs/benchmarks/vrp-speed.md, realtime-dispatch.md · Linux x86_64, Python 3.13, one thread",
        ),
        notes: t(
          `Горячая часть поиска — вставка заказов и проверка расписания — переписана на Rust. Это ускорение, а не второй алгоритм: тесты требуют одинаковых планов вплоть до всей траектории ALNS. Больше всего выигрывает перевозка людей с лимитами поездки, в ${n(sp.darp)} раза; на дне с разделённым перерывом узким местом стали операторы, которые пока на Python. Дифференциальный прогон сверил ${fz.insertions_k} тысяч вставок, ${fz.plans_k} тысяч планов и ${fz.instances} случайных задач — расхождений нет.`,
          `The hot part of the search, order insertion and the schedule check, is rewritten in Rust. It is a speed-up, not a second algorithm: tests require identical plans down to the whole ALNS trajectory. Passenger trips with ride-time limits gain the most, ${n(sp.darp)} times; on the split-break day the bottleneck moved to operators still in Python. A differential run compared ${fz.insertions_k} thousand insertions, ${fz.plans_k} thousand plans and ${fz.instances} random instances, with no differences.`,
        ),
      });
      const cw = 7.6;
      this.text(s, "chart head", t("Ускорение против эталона на Python, раз", "Speed-up over the Python reference, times"), { x: MX, y: TOP, w: cw, h: 0.34, fontSize: 15, bold: true });
      const x = "×";
      const rows = [
        [t("Перевозка людей (DARP)", "Passenger trips (DARP)"), sp.darp],
        [t("Забор и доставка (PDPTW)", "Pickup and delivery (PDPTW)"), sp.pdptw],
        [t("Окна (VRPTW)", "Time windows (VRPTW)"), sp.vrptw],
        [t("Грузовой день с пробками", "Freight day with rush hours"), sp.traffic],
        [t("Разделённый перерыв", "Split break"), sp.split_break],
        [t("Восемь типов машин", "Eight vehicle types"), sp.eight_types],
      ];
      this.chart(
        s,
        "speed-up",
        pres.ChartType.bar,
        [{ name: t("Ускорение", "Speed-up"), labels: rows.map(([label, v]) => `${label} · ${n(v, 1)}${x}`), values: rows.map(([, v]) => v) }],
        {
          x: MX,
          y: 2.7,
          w: cw,
          h: 3.75,
          barDir: "bar",
          barGapWidthPct: 55,
          chartColors: [HEX.bar],
          catAxisOrientation: "maxMin",
          valAxisHidden: true,
          valAxisMinVal: 0,
          valAxisMaxVal: 45,
          layout: { x: 0.43, y: 0.02, w: 0.55, h: 0.96 },
          altText: t(
            `Ускорение ядра на Rust: ${rows.map(([label, v]) => `${label} в ${n(v, 1)} раза`).join(", ")}`,
            `Rust kernel speed-up: ${rows.map(([label, v]) => `${label} ${n(v, 1)} times`).join(", ")}`,
          ),
        },
      );
      const rx = 8.75;
      const rw = W - MX - rx;
      this.stat(s, "dispatch", {
        x: rx,
        y: TOP,
        w: rw,
        h: 2.0,
        value: `<${NBSP}${n(F.dispatch_p95_ms)}${NBSP}${t("мс", "ms")}`,
        label: t(
          `на ответ по новой заявке в 95% случаев; пересчёт OR-Tools — ${n(F.ortools_resolve_p95_s)}${NBSP}с`,
          `to answer a new order in 95% of cases; an OR-Tools re-solve takes ${n(F.ortools_resolve_p95_s)}${NBSP}s`,
        ),
      });
      this.stat(s, "fuzz", {
        x: rx,
        y: 4.45,
        w: rw,
        h: 2.0,
        value: "0",
        label: t(
          `расхождений с эталоном: ${fz.insertions_k} тыс. вставок, ${fz.plans_k} тыс. планов и ${fz.instances} случайных задач`,
          `differences from the reference: ${fz.insertions_k} thousand insertions, ${fz.plans_k} thousand plans, ${fz.instances} random instances`,
        ),
      });
    }

    pres.addSection({ title: SECTIONS.effect });

    // 11 ---------------------------------------------------------------- ladder
    {
      const lp = F.ladder_pct;
      const s = this.slide({
        section: SECTIONS.effect,
        key: "11 ladder",
        kicker: t("Эффект: пробег", "Effect: distance"),
        title: t(
          "Пробег сокращает ранняя информация о заявке, а не частая переоптимизация",
          "Distance falls with earlier information about orders, not with more re-optimisation",
        ),
        source: t(
          "Синтетическая смена цехового транспорта: 140 перевозок, 9 машин, 3 дня · docs/benchmarks/plan-ahead.md",
          "A synthetic plant shift: 140 moves, 9 vehicles, 3 days · docs/benchmarks/plan-ahead.md",
        ),
        notes: t(
          `Одни и те же 140 перевозок, окна и машины; меняется только момент, когда диспетчер узнаёт о заявке. Переоптимизация без новых сведений почти не двигает пробег: в среднем ${n(lp.reopt)}%. Заявка за 60 минут до готовности груза сокращает пробег на ${this.range(F.ladder_m60_range_pct)}%, порожний — на ${this.range(F.ladder_m60_empty_pct)}%, а план смены утром позволяет обслужить тот же объём шестью машинами вместо девяти. За 120 минут решения фиксируются слишком рано, и выполненных заявок становится меньше; рабочая точка — 30–60 минут или план смены.`,
          `The same 140 moves, windows and vehicles; only the moment the dispatcher learns about a move changes. Re-optimisation without new information barely moves the distance: ${n(lp.reopt)}% on average. A move announced 60 minutes before the cargo is ready cuts distance by ${this.range(F.ladder_m60_range_pct)}% and empty running by ${this.range(F.ladder_m60_empty_pct)}%, and a shift plan known in the morning serves the same volume with six vehicles instead of nine. At 120 minutes decisions are fixed too early and fewer orders are served; the working point is 30–60 minutes or a shift plan.`,
        ),
      });
      const cw = 7.75;
      this.text(
        s,
        "chart head",
        t("Сокращение пробега против базы того же дня, среднее по трём дням, %", "Distance saved against the same day's baseline, mean of three days, %"),
        { x: MX, y: TOP, w: cw, h: 0.34, fontSize: 15, bold: true },
      );
      const steps = [
        [t("Только переоптимизация", "Re-optimisation only"), lp.reopt],
        [t("Заявка за 15 мин", "Order 15 min ahead"), lp.m15],
        [t("Заявка за 30 мин", "Order 30 min ahead"), lp.m30],
        [t("Заявка за 60 мин", "Order 60 min ahead"), lp.m60],
        [t("Заявка за 120 мин*", "Order 120 min ahead*"), lp.m120],
        [t("План смены утром", "Shift plan in the morning"), lp.morning],
      ];
      this.chart(
        s,
        "ladder",
        pres.ChartType.bar,
        [{ name: t("Пробег", "Distance"), labels: steps.map(([label, v]) => `${label} · ${n(v, 1)}%`), values: steps.map(([, v]) => Math.abs(v)) }],
        {
          x: MX,
          y: 2.7,
          w: cw,
          h: 3.75,
          barDir: "bar",
          barGapWidthPct: 55,
          chartColors: [HEX.gray, HEX.bar, HEX.bar, HEX.bar, HEX.bar, HEX.bar],
          catAxisOrientation: "maxMin",
          valAxisHidden: true,
          valAxisMinVal: 0,
          valAxisMaxVal: 27,
          layout: { x: 0.42, y: 0.02, w: 0.56, h: 0.96 },
          altText: t(
            `Сокращение пробега: ${steps.map(([label, v]) => `${label.replaceAll("*", "")} ${n(v, 1)}%`).join(", ")}`,
            `Distance saved: ${steps.map(([label, v]) => `${label.replaceAll("*", "")} ${n(v, 1)}%`).join(", ")}`,
          ),
        },
      );
      const rx = 8.85;
      const rw = W - MX - rx;
      this.stat(s, "fleet", {
        x: rx,
        y: TOP,
        w: rw,
        h: 1.85,
        size: 34,
        value: t(`${F.fleet_shift_plan.to} вместо ${F.fleet_shift_plan.from}`, `${F.fleet_shift_plan.to} instead of ${F.fleet_shift_plan.from}`),
        label: t("машин обслуживают тот же объём по плану смены, на каждом из трёх дней", "vehicles serve the same volume with a shift plan, on each of the three days"),
      });
      this.stat(s, "empty", {
        x: rx,
        y: 4.2,
        w: rw,
        h: 1.45,
        size: 34,
        value: `${this.range(F.ladder_m60_empty_pct)}%`,
        label: t("меньше порожний пробег при заявке за 60 минут", "less empty running with orders 60 minutes ahead"),
      });
      this.text(
        s,
        "caveat",
        t(
          `* За 120 минут решения фиксируются слишком рано: выполненных заявок на ${this.range(F.late_fewer_orders)} меньше. Рабочая точка — 30–60 минут или план смены.`,
          `* At 120 minutes decisions are fixed too early: ${this.range(F.late_fewer_orders)} fewer orders are served. The working point is 30–60 minutes or a shift plan.`,
        ),
        { x: rx, y: 5.8, w: rw, h: 0.8, fontSize: 12, color: C.text2 },
      );
    }

    // 12 ---------------------------------------------------------------- roubles
    {
      const r = F.roubles_m;
      const d = F.roubles_distance_pct;
      const m = F.effect_model;
      const s = this.slide({
        section: SECTIONS.effect,
        key: "12 roubles",
        kicker: t("Эффект: рубли", "Effect: roubles"),
        title: t(
          `Модель на ${m.vehicles} машин: заявки за час до готовности груза дают ${n(r.m60[0], 1)}–${Math.round(r.m60[2])} млн ₽ в год`,
          `In a ${m.vehicles}-vehicle model, orders placed an hour ahead are worth ${n(r.m60[0], 1)}–${Math.round(r.m60[2])} million roubles a year`,
        ),
        source: t(
          "benchmark/effect.py; формула, ставки и их источники — docs/kamaz.md, раздел «Эффект в рублях»",
          "benchmark/effect.py; the formula, rates and their sources are in docs/kamaz.md (in Russian)",
        ),
        notes: t(
          `Модель масштабирует смену цехового транспорта на заводской парк: ${m.vehicles} машин, ${m.shifts} смены, ${m.days} рабочих дней, ${n(m.km_per_shift, 1)} км за машино-смену. Низкий сценарий берёт худший из трёх дней и низкие ставки, базовый — среднее, высокий — лучший день и высокие ставки. Километр несёт только топливо, шины и ремонт. Строки о парке дают деньги, только если машину и водителя действительно снимают с линии. Это ценность ранней информации о заявках; на данных перевозчика её измеряет пилот.`,
          `The model scales the plant shift to a factory fleet: ${m.vehicles} vehicles, ${m.shifts} shifts, ${m.days} working days, ${n(m.km_per_shift, 1)} km per vehicle shift. The low scenario takes the worst of the three days and low rates, the base one the mean, the high one the best day and high rates. A kilometre carries only fuel, tyres and repairs. The fleet rows pay only if a vehicle and its driver are really taken off the line. This is the value of early information about orders; a pilot measures it on a carrier's data.`,
        ),
      });
      this.text(
        s,
        "table head",
        t("Эффект, млн ₽ в год: низкий, базовый и высокий сценарий", "Effect, million roubles a year: low, base and high scenario"),
        { x: MX, y: TOP, w: 8.3, h: 0.34, fontSize: 15, bold: true },
      );
      const line = () => ({ type: "solid", pt: 0.75, color: HEX.line });
      const head = (value, align = "right") => ({ text: value, options: { bold: true, fontSize: 12, color: C.text2, lang: this.L, align, border: [null, null, { type: "solid", pt: 1, color: HEX.line }, null], margin: [2, 6, 6, 6] } });
      const cell = (value, extra = {}) => ({ text: value, options: { fontSize: 14, color: C.text1, lang: this.L, align: "right", valign: "middle", border: [null, null, line(), null], margin: [7, 6, 7, 6], ...extra } });
      const row = (label, dist, values) => [
        cell(label, { align: "left", bold: true }),
        cell(`${n(dist, 1)}%`),
        cell(n(values[0], 1)),
        cell(n(values[1], 1), { bold: true, color: C.accent1 }),
        cell(n(values[2], 1)),
      ];
      const rows = [
        [head(t("Что меняется", "What changes"), "left"), head(t("Пробег", "Distance")), head(t("Низкий", "Low")), head(t("Базовый", "Base")), head(t("Высокий", "High"))],
        row(t("Заявки за 60 мин до готовности груза", "Orders 60 min before the cargo is ready"), d.m60, r.m60),
        row(t("Все заявки смены известны утром", "All shift orders known in the morning"), d.morning, r.morning),
        row(t("План смены и парк меньше на 11%", "Shift plan with an 11% smaller fleet"), d.plan, r.ninth),
        row(t("План смены и парк меньше на треть — потолок модели", "Shift plan with a third fewer vehicles, the model's ceiling"), d.plan, r.third),
      ];
      s.addTable(rows, { objectName: `${s.key}: table`, x: MX, y: 2.68, w: 8.3, colW: [3.85, 1.1, 1.1, 1.15, 1.1] });
      const rx = 9.3;
      const rw = W - MX - rx;
      const u = F.roubles_units_m;
      this.stat(s, "one percent", {
        x: rx,
        y: TOP,
        w: rw,
        h: 1.62,
        size: 30,
        value: this.range(u.one_pct, 1),
        label: t("млн ₽ в год стоит 1% пробега такого парка", "million roubles a year: the worth of 1% of this fleet's distance"),
      });
      this.stat(s, "vehicle", {
        x: rx,
        y: 4.0,
        w: rw,
        h: 1.62,
        size: 30,
        value: this.range(u.vehicle, 1),
        label: t("млн ₽ в год даёт машина с водителем, снятая с линии", "million roubles a year: one vehicle with its driver off the line"),
      });
      this.text(
        s,
        "caveat",
        t(
          `Модель: ${m.vehicles} машин, ${m.shifts} смены, ${m.days} рабочих дней, ${n(m.km_per_shift, 1)} км за машино-смену, ставки по открытым ценам ${DATA.month.ru.replace("декабрь", "декабря")} года. Это ценность ранней информации о заявках; на данных перевозчика её измеряет пилот.`,
          `The model: ${m.vehicles} vehicles, ${m.shifts} shifts, ${m.days} working days, ${n(m.km_per_shift, 1)} km per vehicle shift, rates from public prices of ${DATA.month.en}. It is the value of early information about orders; a pilot measures it on a carrier's data.`,
        ),
        { x: MX, y: 5.82, w: CW, h: 0.75, fontSize: 13, color: C.text2 },
      );
    }

    // 13 ---------------------------------------------------------------- route sheets
    {
      const c = F.chelny;
      const s = this.slide({
        section: SECTIONS.effect,
        key: "13 route sheets",
        kicker: t("Для диспетчера", "For the dispatcher"),
        title: t(
          "Из координат — в маршрутные листы, показатели парка и цены заказов",
          "From coordinates to route sheets, fleet indicators and order prices",
        ),
        source: t(
          "README: «Из координат в маршрутные листы», «Показатели парка», «Цены заказов»",
          "README: From coordinates to route sheets, Fleet indicators, Prices of orders",
        ),
        notes: t(
          `Синтетический день в Набережных Челнах: склад, три поставщика, ${c.orders} заказов, свои и наёмные машины. ALNS закрывает день ${c.vehicles} машинами, из наёмных нужен один грузовик. Рядом с планом движок пишет показатели парка: пробег ${n(c.distance_km, 1)} км, из них порожний ${n(c.empty_km, 1)}, коэффициент использования пробега ${n(c.beta_pct, 1)}%. Выезд по лемме 4 — так поздно, как позволяет самое раннее возвращение — освобождает ${n(c.lemma_hours, 1)} часа смены. Цены заказов дают двойственные оценки LP: рента показывает, каких машин мало, — фургон ${n(c.rent_van)} ₽, грузовик ${n(c.rent_truck)} ₽, а пересчёт дня с ещё одной машиной даёт точную экономию: ${n(c.resolved_van)} ₽ и ${n(c.resolved_truck)} ₽.`,
          `A synthetic day in Naberezhnye Chelny: a depot, three suppliers, ${c.orders} orders, own and hired vehicles. ALNS covers the day with ${c.vehicles} vehicles, one hired truck among them. Beside the plan the engine writes fleet indicators: ${n(c.distance_km, 1)} km, ${n(c.empty_km, 1)} of them empty, a distance utilisation of ${n(c.beta_pct, 1)}%. Departing as Lemma 4 says, as late as the earliest return allows, frees ${n(c.lemma_hours, 1)} hours of shift time. Order prices come from the LP duals: the rent shows which vehicles are short, ${n(c.rent_van)} ₽ for a van and ${n(c.rent_truck)} ₽ for a truck, and re-solving the day with one more vehicle gives the exact saving, ${n(c.resolved_van)} ₽ and ${n(c.resolved_truck)} ₽.`,
        ),
      });
      const iw = 8.0;
      const box = this.image(s, "route sheets", path.join(ASSETS, `sheets.${this.lang}.png`), { x: MX, y: TOP, w: iw }, t(
        `Маршрутные листы синтетического дня в Набережных Челнах: ${c.vehicles} машин, ${n(c.distance_km, 1)} км, ${n(c.plan_rub)} ₽; у каждой машины на шкале с 7 до 17 часов погрузка, выгрузки, ожидание и перерыв`,
        `Route sheets of the synthetic Naberezhnye Chelny day: ${c.vehicles} vehicles, ${n(c.distance_km, 1)} km, ${n(c.plan_rub)} ₽; for each vehicle, loading, drops, waiting and the break on a 07:00 to 17:00 axis`,
      ));
      this.text(
        s,
        "caption",
        t(
          `Синтетический день в Набережных Челнах: ${c.orders} заказов, ${c.vehicles} машин, из них одна наёмная. Листы выходят в CSV для учётной системы, Markdown для водителя и SVG с диаграммой Ганта.`,
          `A synthetic day in Naberezhnye Chelny: ${c.orders} orders, ${c.vehicles} vehicles, one of them hired. Sheets come out as CSV for the accounting system, Markdown for the driver and an SVG Gantt chart.`,
        ),
        { x: MX, y: TOP + box.h + 0.2, w: iw, h: 0.95, color: C.text1 },
      );
      const rx = 9.0;
      const rw = W - MX - rx;
      const kpis = [
        {
          value: `${n(c.distance_km, 1)}${NBSP}${t("км", "km")}`,
          label: t(`пробег дня; с грузом — ${n(c.beta_pct, 1)}%`, `the day's distance; ${n(c.beta_pct, 1)}% of it loaded`),
        },
        {
          value: `${n(c.lemma_hours, 1)}${NBSP}${t("ч", "h")}`,
          label: t("смены освобождает выезд по лемме 4, маршруты те же", "of shift time freed by departing as Lemma 4 says"),
        },
        {
          value: `${n(c.gap_pct, 1)}%`,
          label: t(`от плана до оценки LP по пулу из ${n(c.pool)} маршрутов`, `from the plan to the LP bound over a pool of ${n(c.pool)} routes`),
        },
      ];
      kpis.forEach((kpi, i) => this.stat(s, `kpi ${i + 1}`, { x: rx, y: TOP + i * 1.5, w: rw, h: 1.38, size: 26, ...kpi }));
    }

    pres.addSection({ title: SECTIONS.quality });

    // 14 ---------------------------------------------------------------- quality
    {
      const q = F.tests;
      const fz = F.fuzz;
      const s = this.slide({
        section: SECTIONS.quality,
        key: "14 quality",
        kicker: t("Качество", "Quality"),
        title: t(
          "Каждую цифру повторяет команда, а тесты не пускают обещаний сильнее доказанного",
          "A command reproduces every figure, and tests block claims stronger than the evidence",
        ),
        source: t(
          "README, раздел «Тесты и качество кода» · benchmark/mutation_smoke.py, benchmark/fuzz_differential.py",
          "README, Tests and code quality · benchmark/mutation_smoke.py, benchmark/fuzz_differential.py",
        ),
        notes: t(
          `Каждая таблица в документации написана скриптом из каталога benchmark, и повторный прогон с тем же зерном даёт те же стоимости. Тестов ${q.fast_suite}, из них ${q.hypothesis} — свойства на Hypothesis, покрытие ${q.coverage_pct}%. Тесты ловят все ${q.mutations} намеренно внесённых ошибок. Отдельный тест пересчитывает число эталонов, которое называет сайт, и не пускает в README и на сайт оптимум без доказательства и экономию без данных перевозчика.`,
          `Every table in the documentation is written by a script in benchmark, and a re-run with the same seed gives the same costs. There are ${q.fast_suite} tests, ${q.hypothesis} of them Hypothesis properties, with ${q.coverage_pct}% coverage. The tests catch all ${q.mutations} deliberately planted bugs. A separate test recounts the instances the site names and keeps ‘optimal’ without proof and ‘savings’ without a carrier's data out of the README and the site.`,
        ),
      });
      const tiles = [
        { value: n(q.fast_suite), label: t(`тестов в быстром наборе, из них ${q.hypothesis} — свойства на Hypothesis`, `tests in the fast suite, ${q.hypothesis} of them Hypothesis properties`) },
        { value: `${q.coverage_pct}%`, label: t("покрытие кода тестами", "code coverage") },
        { value: t(`${q.mutations} из ${q.mutations}`, `${q.mutations} of ${q.mutations}`), label: t("намеренно внесённых ошибок ловят тесты", "deliberately planted bugs caught by the tests") },
        {
          value: "0",
          label: t(
            `расхождений ядра Rust с эталоном: ${fz.insertions_k} тыс. вставок, ${fz.plans_k} тыс. планов, ${fz.instances} задач`,
            `differences between the Rust kernel and the reference: ${fz.insertions_k}k insertions, ${fz.plans_k}k plans, ${fz.instances} instances`,
          ),
        },
        {
          value: String(F.instances),
          label: t(
            "эталонов на сайте пересчитывает тест; он же не пускает «оптимум» без доказательства и «экономию» без данных",
            "instances on the site are recounted by a test, which also blocks ‘optimal’ without proof and ‘savings’ without data",
          ),
        },
        {
          value: "CI",
          label: t(
            "mypy --strict, ruff, clippy, pip-audit, CodeQL, cargo audit и gitleaks; Actions закреплены по SHA",
            "mypy --strict, ruff, clippy, pip-audit, CodeQL, cargo audit and gitleaks; Actions pinned by SHA",
          ),
        },
      ];
      const tw = (CW - 2 * 0.3) / 3;
      tiles.forEach((tile, i) => this.stat(s, `tile ${i + 1}`, { x: MX + (i % 3) * (tw + 0.3), y: TOP + Math.floor(i / 3) * 2.2, w: tw, h: 2.0, size: 36, ...tile }));
    }

    // 14a ---------------------------------------------------------------- practices
    {
      const s = this.slide({
        section: SECTIONS.quality,
        key: "14a practices",
        kicker: t("Мировые практики", "World practice"),
        title: t("Проект следует тому, как маршрутизацию проверяют в исследованиях и внедряют в отрасли", "The project follows how routing is tested in research and rolled out in industry"),
        source: t(
          "DIMACS VRP Challenge 2021–2022 · PyVRP (2024) · Ropke, Pisinger (2006) · McConnell и др. (2011) · INFORMS: UPS ORION",
          "DIMACS VRP Challenge 2021–2022 · PyVRP (2024) · Ropke, Pisinger (2006) · McConnell et al. (2011) · INFORMS: UPS ORION",
        ),
        notes: t(
          "Пять практик, по которым мир судит о маршрутизации, и как каждая сделана здесь. Решатели сравнивают на открытых эталонах по разрыву к лучшему известному решению; так устроен и конкурс DIMACS 2021–2022. Основа — сильная метаэвристика: на конкурсе почти все лидеры были построены на HGS, PyVRP занял первое место в треке VRPTW; здесь ALNS, и задачи, где PyVRP впереди, опубликованы. Точный метод служит мерилом на малых задачах. Результат сложного алгоритма проверяют отдельным простым кодом по сертификату — это идея сертифицирующих алгоритмов. И внедряют по шагам с измерением, как UPS внедряла ORION.",
          "Five practices by which the world judges routing, and how each is done here. Solvers are compared on public instances by the gap to the best known solution; the DIMACS challenge of 2021–2022 works the same way. The base is a strong metaheuristic: at the challenge most leaders were built on HGS, and PyVRP won the VRPTW track; here it is ALNS, and the instances where PyVRP is ahead are published. An exact method is the yardstick on small instances. A complex algorithm's result is checked by separate simple code through a certificate, the idea of certifying algorithms. And deployment goes step by step with measurement, as UPS rolled out ORION.",
        ),
      });
      const head = (value) => ({ text: value, options: { bold: true, fontSize: 12, color: C.text2, lang: this.L, border: [null, null, { type: "solid", pt: 1, color: HEX.line }, null], margin: [2, 8, 6, 0] } });
      const cell = (value, extra = {}) => ({ text: value, options: { fontSize: 14, color: C.text1, lang: this.L, border: [null, null, { type: "solid", pt: 0.75, color: HEX.line }, null], margin: [6, 8, 6, 0], valign: "middle", ...extra } });
      const rows = [
        [head(t("Практика", "Practice")), head(t("Где принята", "Where it is standard")), head(t("Как здесь", "How it is done here"))],
        [
          cell(t("Открытые эталоны и разрыв к лучшему известному", "Public instances and the gap to the best known"), { bold: true }),
          cell(t("Solomon, Cordeau, CVRPLIB; конкурс DIMACS 2021–2022", "Solomon, Cordeau, CVRPLIB; the DIMACS challenge 2021–2022")),
          cell(t(`${F.instances} эталонов, разрыв по каждому на сайте`, `${F.instances} instances, the gap for each on the site`)),
        ],
        [
          cell(t("Сильная метаэвристика", "A strong metaheuristic"), { bold: true }),
          cell(t("HGS (PyVRP — 1-е место в VRPTW на DIMACS), ALNS", "HGS (PyVRP won the DIMACS VRPTW track), ALNS")),
          cell(t("ALNS на ядре Rust; задачи, где PyVRP впереди, опубликованы", "ALNS on a Rust kernel; the instances where PyVRP leads are published")),
        ],
        [
          cell(t("Точный метод как мерило", "An exact method as the yardstick"), { bold: true }),
          cell(t("CP-SAT и MIP на малых задачах", "CP-SAT and MIP on small instances")),
          cell(t(`ALNS совпал с доказанным оптимумом на ${F.exact_match.alns_matches} задачах из ${F.exact_match.instances}`, `ALNS matched the proven optimum on ${F.exact_match.alns_matches} of ${F.exact_match.instances} instances`)),
        ],
        [
          cell(t("Независимая проверка результата", "An independent check of the result"), { bold: true }),
          cell(t("Сертифицирующие алгоритмы", "Certifying algorithms")),
          cell(t("Верификатор не делит код с поиском; отказ — отрицательный цикл с минутами", "The verifier shares no code with the search; a refusal is a negative cycle with minutes")),
        ],
        [
          cell(t("Внедрение по шагам с измерением", "Step-by-step rollout with measurement"), { bold: true }),
          cell(t("UPS ORION: поэтапно, больше 10 лет", "UPS ORION: in stages, over more than 10 years")),
          cell(t("Ретроспектива, теневой режим, чередование смен с правилом отката", "A retrospective, a shadow mode, alternating shifts with a rollback rule")),
        ],
      ];
      s.addTable(rows, { objectName: `${s.key}: table`, x: MX, y: TOP, w: CW, colW: [3.35, 3.9, 4.883] });
    }

    // 15 ---------------------------------------------------------------- limits
    {
      const s = this.slide({
        section: SECTIONS.quality,
        key: "15 limits",
        kicker: t("Границы", "Limits"),
        title: t(
          "Границы модели названы заранее; данные перевозчика — следующий шаг",
          "The model's limits are stated up front; a carrier's data is the next step",
        ),
        source: t("README, раздел «Ограничения»; полный список — docs/limitations.ru.md", "README, Limitations; the full list is in docs/limitations.md"),
        notes: t(
          "Что проверено и чего пока нет. Движок измерен на открытых эталонах и синтетических днях, при равном времени против четырёх открытых решателей, а ядро на Rust сверено с эталоном на Python. Чего нет: данных перевозчика — их даёт пилот; реальных дорог по умолчанию — офлайн расстояние считается по прямой с коэффициентом извилистости, а для дорог нужен сервер OSRM или Valhalla; запрета въезда по времени суток и многодневных рейсов. Полный список с планами — в docs/limitations.",
          "What is verified and what is not yet. The engine is measured on public instances and synthetic days, at equal time against four open solvers, and the Rust kernel is checked against the Python reference. Not yet: a carrier's data, which a pilot provides; real roads by default, since offline distance is a straight line with a detour factor and roads need an OSRM or Valhalla server; time-of-day access bans and multi-day trips. The full list with plans is in docs/limitations.",
        ),
      });
      const cols = [
        {
          head: t("Проверено", "Verified"),
          mark: "✓",
          fill: C.accent3,
          items: [
            t(`${F.instances} открытых эталонов и синтетические дни`, `${F.instances} public instances and synthetic days`),
            t("Равное время против OR-Tools, PyVRP, VROOM и jsprit", "Equal time against OR-Tools, PyVRP, VROOM and jsprit"),
            t("Ядро на Rust повторяет эталон на Python бит в бит", "The Rust kernel matches the Python reference bit for bit"),
            t("Перерывы, несколько рейсов, пробки и заявки по ходу дня", "Breaks, several trips, rush hours and orders during the day"),
          ],
        },
        {
          head: t("Пока нет", "Not yet"),
          mark: "…",
          fill: HEX.gray,
          items: [
            t("Данных перевозчика: их даёт пилот", "A carrier's data: a pilot provides it"),
            t("Реальных дорог по умолчанию: офлайн расстояние — по прямой с коэффициентом извилистости, для дорог нужен OSRM или Valhalla", "Real roads by default: offline distance is a straight line with a detour factor; roads need OSRM or Valhalla"),
            t("Запрета въезда по времени суток и многодневных рейсов с суточным отдыхом", "Time-of-day access bans and multi-day trips with daily rest"),
            t("Пробок и нескольких рейсов в диспетчере заявок: такой день он отклоняет с кодом ошибки", "Rush hours and several trips in the in-day dispatcher: it rejects such a day with an error code"),
          ],
        },
      ];
      const cw = (CW - 0.3) / 2;
      cols.forEach((col, i) => {
        const x = MX + i * (cw + 0.3);
        this.card(s, `column ${i + 1}`, { x, y: TOP, w: cw, h: 3.85 });
        this.badge(s, `column ${i + 1} mark`, col.mark, x + 0.3, TOP + 0.28, { size: 0.46, fill: col.fill });
        this.text(s, `column ${i + 1} head`, col.head, { x: x + 0.92, y: TOP + 0.28, w: cw - 1.2, h: 0.46, fontSize: 20, bold: true, valign: "middle" });
        this.text(
          s,
          `column ${i + 1} items`,
          col.items.map((item, k) => ({ text: item, options: { bullet: { indent: 18 }, breakLine: k < col.items.length - 1, paraSpaceAfter: 10 } })),
          { x: x + 0.3, y: TOP + 1.0, w: cw - 0.6, h: 2.7, fontSize: 15, color: C.text1 },
        );
      });
    }

    pres.addSection({ title: SECTIONS.pilot });

    // 16 ---------------------------------------------------------------- pilot
    {
      const p = F.pilot;
      const s = this.slide({
        section: SECTIONS.pilot,
        key: "16 pilot",
        kicker: t("Пилот", "Pilot"),
        title: t(
          "Пилот: две недели на истории перевозчика, бесплатно, данные не покидают его серверы",
          "Pilot: two weeks on a carrier's history, free, and the data stays on its servers",
        ),
        source: t("Протокол пилота: docs/kamaz.md, раздел «Пилот» · vrp-import, vrp-verify, vrp-compare", "Pilot protocol: docs/kamaz.md, section ‘Пилот’ (in Russian) · vrp-import, vrp-verify, vrp-compare"),
        notes: t(
          `Пилот — ретроспектива на истории перевозчика, на его серверах под NDA. Первая неделя: выгрузка ${p.days} рабочих дней, проверка фактических планов тем же верификатором и пересчёт тех же дней: заявки по ходу смены, за 30 и 60 минут, план смены утром. Вторая неделя: сравнение с фактом и отчёт в рублях по ставкам перевозчика. Ретроспектива даёт верхнюю оценку; реализованный эффект на парке измеряют теневой режим и чередование по сменам. Метрики и правило остановки фиксируются до старта.`,
          `The pilot is a retrospective on a carrier's history, on its servers under an NDA. Week one: an export of ${p.days} working days, the actual plans checked by the same verifier, and the same days re-planned with orders during the shift, 30 and 60 minutes ahead, and a shift plan in the morning. Week two: a comparison with what happened and a report in roubles at the carrier's rates. A retrospective gives an upper bound; a shadow mode and alternating shifts measure the effect realised on the fleet. Metrics and the stop rule are fixed before the start.`,
        ),
      });
      const phases = [
        [
          t("Неделя 1", "Week 1"),
          t(
            `Выгрузка ${p.days} рабочих дней: заявки с моментом создания, окна, машины, фактические маршруты. Проверка фактических планов и пересчёт тех же дней.`,
            `An export of ${p.days} working days: orders with their creation time, windows, vehicles and actual routes. The actual plans are checked and the same days re-planned.`,
          ),
        ],
        [
          t("Неделя 2", "Week 2"),
          t(
            "Сравнение с фактом по тем же дням: пробег, порожний пробег, машины, выполненные заявки, перерывы и рубли по ставкам перевозчика.",
            "A comparison with the actual days: distance, empty running, vehicles, orders served, breaks and roubles at the carrier's rates.",
          ),
        ],
        [
          t("Дальше — по решению", "Then, if agreed"),
          t(
            `Теневой режим на ${this.range(p.shadow_weeks)} недель, затем чередование по сменам с правилом отката, записанным до старта.`,
            `A shadow mode for ${this.range(p.shadow_weeks)} weeks, then alternating shifts with a rollback rule written down before the start.`,
          ),
        ],
      ];
      const pw = (CW - 2 * 0.3) / 3;
      phases.forEach(([head, body], i) => {
        const x = MX + i * (pw + 0.3);
        this.card(s, `phase ${i + 1}`, { x, y: TOP, w: pw, h: 2.5 });
        this.badge(s, `phase ${i + 1} number`, String(i + 1), x + 0.28, TOP + 0.28);
        this.text(s, `phase ${i + 1} head`, head, { x: x + 0.9, y: TOP + 0.28, w: pw - 1.15, h: 0.46, fontSize: 18, bold: true, valign: "middle" });
        this.text(s, `phase ${i + 1} body`, body, { x: x + 0.28, y: TOP + 0.98, w: pw - 0.56, h: 1.4, color: C.text1 });
      });
      const notes = [
        [
          t(`Почему ${p.days} дней`, `Why ${p.days} days`),
          t(
            `При разбросе разницы планов по дням σ = ${p.sigma_pct}% эффект в ${p.delta_pct}% различим при уровне 5% и мощности 80%: n ≈ (2,8σ/δ)² = ${p.days}.`,
            `With a day-to-day spread of σ = ${p.sigma_pct}%, a ${p.delta_pct}% effect is detectable at 5% significance and 80% power: n ≈ (2.8σ/δ)² = ${p.days}.`,
          ),
        ],
        [
          t("Что нужно от перевозчика", "What the carrier provides"),
          t(
            "Заявки и маршруты в любом табличном виде, справочник машин, ставки рубля за километр и за час. Персональные данные не нужны.",
            "Orders and routes in any table format, a vehicle list, rates per kilometre and per hour. No personal data is needed.",
          ),
        ],
      ];
      const nw = (CW - 0.3) / 2;
      notes.forEach(([head, body], i) => {
        const x = MX + i * (nw + 0.3);
        this.text(s, `note ${i + 1} head`, head, { x, y: 5.0, w: nw, h: 0.34, fontSize: 15, bold: true });
        this.text(s, `note ${i + 1} body`, body, { x, y: 5.4, w: nw, h: 0.95, color: C.text1 });
      });
    }

    // 17 ---------------------------------------------------------------- next steps
    {
      const s = this.slide({
        layout: "DARK",
        section: SECTIONS.pilot,
        key: "17 next",
        kicker: t("Дальше", "Next"),
        title: t("Посмотреть, проверить, повторить", "See it, check it, reproduce it"),
        notes: t(
          "Три шага для тех, кто хочет проверить сам. Сайт показывает всё в браузере: проверку маршрута, маршрутные листы, цены заказов и сравнения. docs/reading.md за пять минут объясняет, какое решение принимает программа, какой метод когда и где проходят границы модели. А одна команда строит маршрутные листы синтетического дня на своей машине. QR-код ведёт на сайт; там же лежит эта презентация в PDF и PowerPoint.",
          "Three steps for anyone who wants to check for themselves. The site shows everything in a browser: checking a route, route sheets, order prices and comparisons. docs/reading.md explains in five minutes what the program decides, which method to use when and where the model ends. And one command builds the route sheets of the synthetic day on your own machine. The QR code leads to the site, where this deck is also available as PDF and PowerPoint.",
        ),
      });
      const rows = [
        {
          head: t("Посмотреть", "See it"),
          body: [
            { text: t("Сайт с интерактивными примерами: ", "The site with interactive examples: "), options: { color: C.accent6 } },
            { text: "konkovdv.github.io/SynAPS-MobiRoute", options: { color: C.accent5, hyperlink: { url: LINK.site, tooltip: t("Сайт проекта", "Project site") } } },
          ],
        },
        {
          head: t("Проверить", "Check it"),
          body: [
            { text: t("Пять минут чтения: ", "A five-minute read: "), options: { color: C.accent6 } },
            { text: "docs/reading.md", options: { color: C.accent5, hyperlink: { url: LINK.reading, tooltip: "docs/reading.md" } } },
            { text: t(" — какое решение принимает программа и где границы модели", ": what the program decides and where the model ends"), options: { color: C.accent6 } },
          ],
        },
        {
          head: t("Повторить", "Reproduce it"),
          body: [
            { text: "mobiroute vrp-solve --geo examples/chelny-day.geo.json", options: { color: C.background1, fontFace: "Courier New", fontSize: 13, breakLine: true } },
            { text: "    --sheets --out-dir out-chelny", options: { color: C.background1, fontFace: "Courier New", fontSize: 13 } },
          ],
        },
      ];
      rows.forEach((row, i) => {
        const y = 2.3 + i * 1.22;
        this.badge(s, `step ${i + 1} number`, String(i + 1), MX, y, { fill: C.accent5, color: C.text1 });
        this.text(s, `step ${i + 1} head`, row.head, { x: MX + 0.7, y: y - 0.02, w: 5.9, h: 0.42, fontSize: 20, bold: true, color: C.background1 });
        this.text(s, `step ${i + 1} body`, row.body, { x: MX + 0.7, y: y + 0.42, w: 6.0, h: 0.66, fontSize: 15 });
      });
      this.text(
        s,
        "legal",
        t(
          "Независимый проект по открытым источникам; не связан с упомянутыми компаниями и проектами. Нормы права описаны как ограничения модели, это не юридическая консультация.",
          "An independent project built from public sources; not affiliated with the companies or projects mentioned. Legal rules are described as model constraints, not legal advice.",
        ),
        { x: MX, y: 6.12, w: 6.7, h: 0.6, fontSize: 10, color: C.accent6 },
      );
      const ix = 7.75;
      const iw = W - MX - ix;
      s.addShape(pres.ShapeType.rect, { objectName: `${s.key}: screenshot frame`, x: ix - 0.02, y: 2.28, w: iw + 0.04, h: (iw * imageSize(path.join(ASSETS, `site.${this.lang}.jpg`)).h) / imageSize(path.join(ASSETS, `site.${this.lang}.jpg`)).w + 0.04, fill: { color: HEX.darkLine }, line: { type: "none" } });
      const shot = this.image(s, "site screenshot", path.join(ASSETS, `site.${this.lang}.jpg`), { x: ix, y: 2.3, w: iw }, t(
        "Первый экран сайта SynAPS-MobiRoute: заголовок «Маршруты для смешанного парка» и кнопки к примерам",
        "The first screen of the SynAPS-MobiRoute site: the heading ‘Routes for a mixed fleet’ and buttons to the examples",
      ));
      const qy = 2.3 + shot.h + 0.3;
      const qs = 1.05;
      this.card(s, "qr tile", { x: ix, y: qy, w: qs, h: qs, fill: { color: C.background1 }, rectRadius: 0.1 });
      const qr = await QRCode.toDataURL(LINK.site, { errorCorrectionLevel: "M", margin: 0, width: 600, color: { dark: "#1d1d1fff", light: "#ffffffff" } });
      s.addImage({ data: qr.replace(/^data:/, ""), x: ix + 0.09, y: qy + 0.09, w: qs - 0.18, h: qs - 0.18, altText: t("QR-код со ссылкой на сайт проекта", "A QR code linking to the project site"), objectName: `${s.key}: qr code` });
      this.text(
        s,
        "qr caption",
        t("Наведите камеру: сайт с примерами, эта презентация в PDF и PowerPoint", "Point a camera here: the site with examples and this deck as PDF and PowerPoint"),
        { x: ix + qs + 0.25, y: qy, w: iw - qs - 0.25, h: qs, fontSize: 13, color: C.accent6, valign: "middle" },
      );
    }

    pres.addSection({ title: SECTIONS.appendix });

    // 18 ---------------------------------------------------------------- questions
    {
      const o = F.ortools;
      const s = this.slide({
        section: SECTIONS.appendix,
        key: "18 questions",
        kicker: t("Приложение", "Appendix"),
        title: t("Короткие ответы на частые вопросы", "Short answers to common questions"),
        source: t("Подробнее: docs/reading.md, docs/comparison.md, docs/limitations.ru.md", "More: docs/reading.md, docs/comparison.md, docs/limitations.md"),
        notes: t(
          "Шесть вопросов, которые задают чаще всего. Если вопроса нет на слайде, ответ, скорее всего, в docs/reading.md или в docs/comparison.md: там сравнение с OR-Tools, VROOM, PyVRP, jsprit, Timefold и Яндекс Маршрутизацией.",
          "The six questions asked most often. If a question is not on the slide, the answer is most likely in docs/reading.md or in docs/comparison.md, which compares the engine with OR-Tools, VROOM, PyVRP, jsprit, Timefold and Yandex Routing.",
        ),
      });
      const qa = [
        [
          t("Чем это лучше OR-Tools?", "Why not just OR-Tools?"),
          t(
            `При равных ${o.seconds} с на ${o.instances} задачах ALNS лучше на ${o.better} и не хуже ни на одной. OR-Tools остаётся в коде как базовая линия.`,
            `With the same ${o.seconds} s on ${o.instances} instances ALNS is better on ${o.better} and worse on none. OR-Tools stays in the code as the baseline.`,
          ),
        ],
        [
          t("Зачем точные методы?", "Why exact methods?"),
          t(
            `Они доказывают оптимум малых задач и проверяют эвристику: на ${F.exact_match.instances} задачах из ${F.exact_match.instances} ALNS с ним совпал.`,
            `They prove the optimum of small instances and keep the heuristic honest: ALNS matched it on ${F.exact_match.instances} of ${F.exact_match.instances}.`,
          ),
        ],
        [
          t("Можно проверить чужой план?", "Can it check another system's plan?"),
          t(
            "Да: vrp-verify принимает план любой системы в JSON и отвечает вердиктом с причинами в минутах.",
            "Yes: vrp-verify takes a plan from any system as JSON and answers with a verdict and the minutes missing.",
          ),
        ],
        [
          t("Нужны реальные дороги?", "Are real roads needed?"),
          t(
            "Для пилота — да: матрицы даёт сервер OSRM или Valhalla с грузовым профилем. Офлайн расстояние считается по прямой.",
            "For a pilot, yes: an OSRM or Valhalla server with a truck profile gives the matrices. Offline, distance is a straight line.",
          ),
        ],
        [
          t("Сколько это стоит?", "What does it cost?"),
          t(
            "Код открыт под MIT, лицензионного платежа нет. Пилот бесплатный; затраты — интеграция и сопровождение.",
            "The code is MIT-licensed, with no licence fee. The pilot is free; the costs are integration and support.",
          ),
        ],
        [
          t("Откуда рубли?", "Where do the roubles come from?"),
          t(
            `Из модели: смена цехового транспорта, пересчитанная на ${F.effect_model.vehicles} машин по открытым ставкам. Цифры перевозчика даёт пилот.`,
            `From a model: a plant shift scaled to ${F.effect_model.vehicles} vehicles at public rates. A carrier's own figures come from a pilot.`,
          ),
        ],
      ];
      const qw = (CW - 2 * 0.3) / 3;
      qa.forEach(([q, a], i) => {
        const x = MX + (i % 3) * (qw + 0.3);
        const y = TOP + Math.floor(i / 3) * 2.25;
        this.card(s, `question ${i + 1}`, { x, y, w: qw, h: 2.08 });
        this.badge(s, `question ${i + 1} mark`, "?", x + 0.25, y + 0.25, { size: 0.4 });
        this.text(s, `question ${i + 1} text`, q, { x: x + 0.78, y: y + 0.22, w: qw - 1.0, h: 0.46, fontSize: 15, bold: true, valign: "middle" });
        this.text(s, `answer ${i + 1}`, a, { x: x + 0.25, y: y + 0.85, w: qw - 0.5, h: 1.12, color: C.text1 });
      });
    }

    const file = path.join(OUT, `SynAPS-MobiRoute.${this.lang}.pptx`);
    await pres.writeFile({ fileName: file, compression: true });
    await applyTheme(file, THEME);
    return file;
  }
}

// ---------------------------------------------------------------- theme writer
// pptxgenjs writes Office's stock palette into
// the theme, so the deck's own colours go in after writeFile(), together with two fixes for
// faults that make PowerPoint offer a repair.

const SLOTS = ["dk1", "lt1", "dk2", "lt2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6", "hlink", "folHlink"];
const DASHES = ["solid", "dot", "dash", "lgDash", "dashDot", "lgDashDot", "lgDashDotDot", "sysDash", "sysDot", "sysDashDot", "sysDashDotDot"];

// Typography that line breaking cannot be trusted with: a non-breaking space keeps a dash with the
// word before it, a one-letter Russian word with the word after it, and a number with its unit.
const UNIT = "(?:мс|с|км|ч|мин|млн|тыс|машин|машины|задач|заказов|маршрутов|раза|ms|s|km|h|min|million|vehicles|instances|orders|routes|times)";
function nbsp(text) {
  return text
    .replace(/ (—|–) /g, "\u00a0$1 ")
    .replace(/(^|[\s(«])([вксоуаиВКСОУАИ]) /gu, "$1$2\u00a0")
    .replace(new RegExp(`(\\d) (?=${UNIT}(?![\\p{L}]))`, "gu"), "$1\u00a0");
}

async function applyTheme(file, theme) {
  const zip = await JSZip.loadAsync(fs.readFileSync(file));
  const part = "ppt/theme/theme1.xml";
  const scheme = `<a:clrScheme name="${theme.name}">${SLOTS.map((k) => `<a:${k}><a:srgbClr val="${theme.colors[k]}"/></a:${k}>`).join("")}</a:clrScheme>`;
  const xml = (await zip.file(part).async("string"))
    .replace(/<a:clrScheme\b[\s\S]*?<\/a:clrScheme>/, () => scheme)
    .replace(/(<a:(?:theme|fontScheme)\b[^>]*?\bname=")[^"]*"/g, (_, head) => `${head}${theme.name}"`);
  if (!xml.includes(scheme)) throw new Error(`${part} has no colour scheme to replace`);
  zip.file(part, xml);
  for (const name of Object.keys(zip.files)) {
    if (!name.endsWith(".xml")) continue;
    let body = await zip.file(name).async("string");
    const bad = body.match(/<a:srgbClr val="((?![0-9A-Fa-f]{6}")[^"]*)"/);
    if (bad) throw new Error(`${name}: <a:srgbClr val="${bad[1]}"> is not a hex colour; a scheme colour went to a hex-only option`);
    const dash = [...body.matchAll(/<a:prstDash val="([^"]*)"/g)].find((m) => !DASHES.includes(m[1]));
    if (dash) throw new Error(`${name}: <a:prstDash val="${dash[1]}"> is not a dash style`);
    if (/^ppt\/slides\/slide\d+\.xml$/.test(name)) {
      const typo = body.replace(/<a:t>([^<]*)<\/a:t>/g, (_, t) => `<a:t>${nbsp(t)}</a:t>`);
      if (typo !== body) { body = typo; zip.file(name, body); }
    }
    if (body.includes('<c:crossesAt val="autoZero"/>')) {
      body = body.replaceAll('<c:crossesAt val="autoZero"/>', '<c:crosses val="autoZero"/>');
      zip.file(name, body);
    }
  }
  for (const name of Object.keys(zip.files)) if (zip.files[name].dir) delete zip.files[name];
  fs.writeFileSync(file, await zip.generateAsync({ type: "nodebuffer", compression: "DEFLATE", compressionOptions: { level: 9 } }));
}

// ---------------------------------------------------------------- main

fs.mkdirSync(OUT, { recursive: true });
const langs = process.argv.slice(2).filter((a) => a === "ru" || a === "en");
for (const lang of langs.length ? langs : ["ru", "en"]) {
  const file = await new Deck(lang).build();
  console.log(path.relative(ROOT, file));
}
