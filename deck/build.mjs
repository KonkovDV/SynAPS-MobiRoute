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
  blueTint: "EAF1FB", // the engine's column in a comparison table
  green: "1A7F37",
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

// The Russian noun form after a count: 1 тест, 2 теста, 5 тестов, 1091 тест.
function plural(count, one, few, many) {
  const [d10, d100] = [count % 10, count % 100];
  if (d10 === 1 && d100 !== 11) return one;
  return d10 >= 2 && d10 <= 4 && (d100 < 12 || d100 > 14) ? few : many;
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
    this.sources = [];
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
            options: { name: "title", type: "title", x: MX, y: 1.55, w: 6.7, h: 2.75, fontSize: 48, bold: true, color: C.background1, margin: 0, valign: "top", align: "left" },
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

  // A slide on a layout, in a section, with its title and kicker filled in. The source line is
  // added last, after the slide's content, so a screen reader reads it last too.
  slide({ layout = "CONTENT", section, key, kicker, title, source, notes }) {
    const s = this.pres.addSlide({ masterName: layout, sectionTitle: section });
    s.key = key;
    if (title) s.addText(title, { placeholder: "title", lang: this.L });
    if (kicker) s.addText(kicker, { placeholder: "kicker", lang: this.L });
    if (source) this.sources.push([s, source]);
    if (notes) s.addNotes(notes);
    return s;
  }

  // A source line with every repository path in it linked to the file on GitHub. A bare file
  // name after a path ("docs/benchmarks/a.md, b.md") lives in the same folder.
  sourceRuns(source) {
    const runs = [];
    let at = 0;
    let folder = "";
    for (const m of source.matchAll(/\bREADME\b|\b(?:docs|benchmark|src|examples)\/(?:[\w.-]+\/)*(?:[\w.-]+\.(?:md|py)|[\w-]+\/?)?|\b[\w-]+\.(?:md|py)\b/g)) {
      let file = m[0];
      if (file === "README") file = this.lang === "ru" ? "README.md" : "README.en.md";
      else if (file.includes("/")) folder = file.slice(0, file.lastIndexOf("/") + 1);
      else file = folder + file;
      file = file.replace(/\/$/, "");
      const local = path.join(ROOT, file);
      if (!fs.existsSync(local)) throw new Error(`source line names ${file}, which is not in the repository`);
      const kind = fs.statSync(local).isDirectory() ? "tree" : "blob";
      if (m.index > at) runs.push({ text: source.slice(at, m.index) });
      runs.push({ text: m[0], options: { color: this.C.text2, hyperlink: { url: `${DATA.repo}/${kind}/main/${file}`, tooltip: file } } });
      at = m.index + m[0].length;
    }
    if (at < source.length) runs.push({ text: source.slice(at) });
    return runs;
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
    if (label === "→") {
      // A font draws this arrow as a hairline; a shape keeps it as bold as the other marks.
      const [aw, ah] = [size * 0.5, size * 0.38];
      s.addShape(this.pres.ShapeType.rightArrow, {
        objectName: `${s.key}: ${name} arrow`,
        x: x + (size - aw) / 2,
        y: y + (size - ah) / 2,
        w: aw,
        h: ah,
        fill: { color },
        line: { type: "none" },
      });
      return;
    }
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
      quality: t("Качество и рабочая зона", "Quality and scope"),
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
          "SynAPS-MobiRoute is an open routing engine for a mixed fleet: own and hired vehicles of several types, time windows, drivers' breaks, several trips, rush hours and orders during the day. By design, the search for a plan and its check are kept apart. An independent verifier that shares no code with the search re-checks every plan. The picture shows the optimal plan of the Cordeau a2-16 instance, checked by the verifier.",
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
          `Суть в трёх фразах. План уходит водителю без проверки, и ошибка всплывает уже в рейсе. Движок строит план по всем правилам сразу, а независимый верификатор пересчитывает каждый рейс и называет, каких минут не хватает. Следующий шаг — пилот на истории перевозчика. За этим четыре числа. ${F.instances} открытых эталонов, и каждый план прошёл проверку. 40 из 40: на случайных задачах полной модели ALNS находит оптимум, который доказал CP-SAT. Меньше ${n(F.dispatch_p95_ms)} мс: столько занимает ответ на новую заявку в 95% случаев. ${Math.round(-F.ladder_pct.m60)}%: столько пробега экономит заявка, поданная за час до готовности груза, на синтетической смене цехового транспорта.`,
          `The story in three sentences. Plans reach drivers unchecked, and errors surface on the road. The engine plans with every rule at once, and an independent verifier re-checks each trip and names the minutes missing. The next step is a pilot on a carrier's history. Four figures stand behind this. ${F.instances} public instances, and every plan passed the check. 40 of 40: on random instances of the full model ALNS finds the optimum CP-SAT proved. Under ${n(F.dispatch_p95_ms)} ms: the time to answer a new order in 95% of cases. ${Math.round(-F.ladder_pct.m60)}%: the distance saved when an order comes an hour before the cargo is ready, on a synthetic plant-transport shift.`,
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
          value: `${Math.round(-F.ladder_pct.m60)}%`,
          label: t("меньше пробег, когда цех подаёт заявку за час до готовности груза", "less distance when a workshop sends the order an hour before the cargo is ready"),
        },
      ];
      const tw = (CW - 3 * 0.3) / 4;
      tiles.forEach((tile, i) => this.stat(s, `stat ${i + 1}`, { x: MX + i * (tw + 0.3), y: TOP, w: tw, h: 2.1, ...tile }));
      const cards = [
        {
          head: t("Проблема", "The problem"),
          body: t(
            "План уходит водителю без проверки. Ошибка всплывает уже в рейсе: машина опоздала, перерыву нет места.",
            "Plans reach drivers unchecked. Errors surface on the road: a vehicle runs late, a break has no room.",
          ),
        },
        {
          head: t("Решение", "The solution"),
          body: t(
            "Движок строит план с окнами, перерывами, рейсами и пробками. Верификатор пересчитывает каждый рейс и называет недостающие минуты.",
            "The engine plans with windows, breaks, trips and rush hours. The verifier re-checks every trip and names the minutes missing.",
          ),
        },
        {
          head: t("Следующий шаг", "Next step"),
          body: t(
            "Пилот: две недели на истории перевозчика, бесплатно, на его серверах. В отчёте пробег, машины, заявки, перерывы и рубли.",
            "A pilot: two weeks on a carrier's history, free, on its own servers. The report: distance, vehicles, orders, breaks, roubles.",
          ),
        },
      ];
      const cw = (CW - 2 * 0.3) / 3;
      cards.forEach((card, i) => {
        const x = MX + i * (cw + 0.3);
        this.card(s, `card ${i + 1}`, { x, y: 4.55, w: cw, h: 1.98, fill: { color: i === 2 ? C.accent1 : C.background2 } });
        const color = i === 2 ? C.background1 : C.text1;
        this.text(s, `card ${i + 1} head`, card.head, { x: x + 0.28, y: 4.76, w: cw - 0.56, h: 0.35, fontSize: 16, bold: true, color });
        this.text(s, `card ${i + 1} body`, card.body, { x: x + 0.28, y: 5.17, w: cw - 0.56, h: 1.2, fontSize: 14, color });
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
          "Перевозчику нужен план, который водитель проедет. Справа — что ломается, когда правило выпадает из модели. Без нормы 4,5 часа за рулём и 45 минут отдыха в дне из 120 заказов остаётся 2–9 маршрутов, где перерыву нет места. План на скоростях свободной дороги опаздывает в часы пик на 9–13 маршрутах. Один рейс на машину успевает к 52–55 магазинам из 60, два рейса закрывают все 60. Движок держит все восемь правил слева в одной модели.",
          "A carrier needs a plan the driver can drive. On the right is what breaks when a rule drops out of the model. Without the 4.5-hour driving and 45-minute rest rule, a 120-order day keeps 2–9 routes with no room for a break. A plan at free-flow speeds runs late in rush hours on 9–13 routes. One trip per vehicle reaches 52–55 of 60 stores; two trips cover all 60. The engine holds all eight rules on the left in one model.",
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

    // 4 ---------------------------------------------------------------- why now
    {
      const u = F.ups_orion;
      const s = this.slide({
        section: SECTIONS.problem,
        key: "04 why now",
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
          `Диспетчерская система выдаёт план, и до выезда никто не проверяет, что его можно выполнить по правилам. Ошибку видно, когда машина уже опоздала или водитель нарушил режим отдыха. А правила строже: с 1 сентября 2026 года действует приказ Минтранса № 160 о режиме труда и отдыха, в тот же день стали обязательны электронные перевозочные документы, с 1 марта 2027 года тахографы ставят только из госреестра. Мировой ориентир — UPS ORION: по оценке UPS, оптимизация маршрутов экономит около ${u.miles_m} млн миль и ${u.gallons_m} млн галлонов топлива в год. К полному внедрению UPS шла больше ${u.years} лет, и эффект дали данные о реальных днях и доверие водителей. Отсюда порядок работы: сначала проверка плана и ретроспектива на истории перевозчика.`,
          `Today a dispatch system issues a plan, and nobody checks before departure that it can be driven within the rules. The error shows when the vehicle is already late or the driver has broken the rest rules. And the rules are tightening: since 1 September 2026 a new Ministry of Transport order on drivers' working and rest time applies, electronic transport documents became mandatory the same day, and from 1 March 2027 tachographs must come from the state register. The world reference is UPS ORION: by UPS's estimate, route optimisation saves about ${u.miles_m} million miles and ${u.gallons_m} million gallons of fuel a year. UPS took more than ${u.years} years to reach full deployment, and the effect came from data on real days and from drivers' trust. Hence the order of work: checking plans and a retrospective on a carrier's history come first.`,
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
          "Чем больше планов пишут программы, тем ценнее проверка с точным ответом: «расписание есть» или «не хватает 8,8 минуты».",
          "The more plans software writes, the more a check with an exact answer is worth: ‘a schedule exists’ or ‘8.8 minutes are missing’.",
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
      this.text(s, "case lesson head", t("Вывод", "The takeaway"), { x: cx + 0.3, y: TOP + 2.4, w: cw - 0.6, h: 0.36, fontSize: 15, bold: true });
      this.text(
        s,
        "case lesson",
        t(
          `ORION шёл к полному внедрению больше ${u.years} лет; эффект дали данные о реальных днях и доверие водителей. Отсюда первый шаг — проверка плана на истории перевозчика: польза видна через две недели, систему менять не нужно.`,
          `ORION took more than ${u.years} years to reach full deployment; the effect came from data on real days and drivers' trust. So the first step here is checking plans on a carrier's history: the value shows in two weeks, with no change to its system.`,
        ),
        { x: cx + 0.3, y: TOP + 2.78, w: cw - 0.6, h: 1.45, color: C.text1 },
      );
    }

    // 5 ---------------------------------------------------------------- architecture
    {
      const s = this.slide({
        section: SECTIONS.problem,
        key: "05 architecture",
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
        [t("Вход", "Input"), t("Заказы, окна, груз, машины и смены: JSON, таблицы Excel или координаты", "Orders, windows, cargo, vehicles, shifts: JSON, Excel tables or\u00a0coordinates")],
        [t("Поиск", "Search"), t("ALNS на ядре Rust, точные CP-SAT и MIP, вставка заявок по\u00a0ходу\u00a0дня", "ALNS on a Rust kernel, exact CP-SAT and MIP, orders inserted during the day")],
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
          "Незнакомое правило не проходит молча: решатель отвечает кодом ошибки, а не неверным планом.",
          "A solver never skips a rule it does not know: it answers with an error code, not a wrong plan.",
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

    // 6 ---------------------------------------------------------------- certificate
    {
      const s = this.slide({
        section: SECTIONS.problem,
        key: "06 certificate",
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

    // 7 ---------------------------------------------------------------- methods
    {
      const s = this.slide({
        section: SECTIONS.problem,
        key: "07 methods",
        kicker: t("Методы", "Methods"),
        title: t("Метод выбирается по размеру задачи и сроку ответа", "Task size and the time to answer choose the method"),
        source: t("docs/reading.md, раздел «Какой метод когда»", "docs/reading.md, section on which method to use when"),
        notes: t(
          "Один движок, несколько методов, и выбирает их размер задачи и срок ответа. Малую задачу решают точно: CP-SAT и та же модель как MIP на SCIP, HiGHS и CBC. Утренний план на сотни заказов ALNS строит за секунды, а его качество видно по разрыву к лучшему известному решению, опубликованному по каждому эталону. Новую заявку диспетчер вставляет в непроехавшую часть маршрута за доли миллисекунды. Режим auto выбирает метод сам и печатает причину.",
          "One engine, several methods, chosen by the size of the task and the time to answer. A small instance is solved exactly: CP-SAT, and the same model as MIP on SCIP, HiGHS and CBC. ALNS builds a morning plan for hundreds of orders in seconds, and its quality shows in the gap to the best known solution, published for every instance. The dispatcher inserts a new order into the undriven part of a route in a fraction of a millisecond. The auto mode picks the method itself and prints the reason.",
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
          cell(t("План на сотни заказов за секунды; разрыв к лучшему известному решению — на сайте по каждому эталону", "A plan for hundreds of orders in seconds; the gap to the best known solution is on the site for every instance")),
        ],
        [
          cell(t("Заявка пришла сейчас", "An order arrives now"), { bold: true }),
          cell(t("Вставка в непроехавшую часть маршрута", "Insertion into the undriven part of a route")),
          cell(t(`Ответ быстрее ${n(F.dispatch_p95_ms)} мс в 95% случаев; окна принятых заявок соблюдаются`, `An answer under ${n(F.dispatch_p95_ms)} ms in 95% of cases; accepted windows hold`)),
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

    pres.addSection({ title: SECTIONS.evidence });

    // 8 ---------------------------------------------------------------- a2-16
    {
      const a = F.a2_16;
      const s = this.slide({
        section: SECTIONS.evidence,
        key: "08 a2-16",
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
          `Одна задача — пять решателей. CP-SAT доказывает опубликованный оптимум ${n(a.optimum)} за ${n(a.cpsat_s)} с, SCIP — за ${n(a.scip_s)} с, HiGHS — за ${n(a.highs_s)} с, а CBC за 60 секунд оставляет разрыв ${a.cbc_gap_pct}%. ALNS приходит к тому же оптимуму за ${n(a.alns_s)} с. Доказательство даёт точный метод, и ALNS сверен с ним на многих задачах: на 40 случайных задачах полной модели — оптимум все 40 раз, а когда от части заказов выгоднее отказаться, — 87 раз из 90.`,
          `One instance, five solvers. CP-SAT proves the published optimum of ${n(a.optimum)} in ${n(a.cpsat_s)} s, SCIP in ${n(a.scip_s)} s, HiGHS in ${n(a.highs_s)} s, while CBC still has a ${a.cbc_gap_pct}% gap after 60 seconds. ALNS reaches the same optimum in ${n(a.alns_s)} s. The exact method supplies the proof, and ALNS is checked against it on many instances: the optimum on all 40 random instances of the full model, and 87 times out of 90 when dropping some orders pays.`,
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
        [t(`${F.exact_match.alns_matches} из ${F.exact_match.instances}`, `${F.exact_match.alns_matches} of ${F.exact_match.instances}`), t("задач по 8 заказов: ALNS находит оптимум, доказанный CP-SAT", "8-order instances: ALNS finds the optimum, proven by CP-SAT")],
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

    // 9 ---------------------------------------------------------------- benchmarks
    {
      const s = this.slide({
        section: SECTIONS.evidence,
        key: "09 benchmarks",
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
          body: [
            t(`На всех ${F.solomon.at_reference_fleet} — число машин лучшего известного решения`, `All ${F.solomon.at_reference_fleet} at the best known fleet size`),
            t(
              `Медианный разрыв ${n(F.solomon.median_gap_pct, 1)}%, худший ${n(F.solomon.max_gap_pct, 1)}%`,
              `Median gap ${n(F.solomon.median_gap_pct, 1)}%, worst ${n(F.solomon.max_gap_pct, 1)}%`,
            ),
          ],
        },
        {
          name: "Cordeau",
          kind: t("DARP · перевозка людей", "DARP · passenger trips"),
          count: F.cordeau.instances,
          body: [
            t(`Опубликованный оптимум на ${F.cordeau.matched_reference} задачах`, `The published optimum on ${F.cordeau.matched_reference} instances`),
            t(`Средний разрыв ${n(F.cordeau.mean_gap_pct, 1)}%`, `Mean gap ${n(F.cordeau.mean_gap_pct, 1)}%`),
          ],
        },
        {
          name: "Sartori–Buriol",
          kind: t("PDPTW · забор и доставка", "PDPTW · pickup and delivery"),
          count: F.sartori_buriol.instances,
          body: [
            t(`${F.sartori_buriol.at_reference_fleet} — с числом машин лучшего известного решения`, `${F.sartori_buriol.at_reference_fleet} at the best known fleet size`),
            t(`Медианный разрыв ${n(F.sartori_buriol.median_gap_pct)}%`, `Median gap ${n(F.sartori_buriol.median_gap_pct)}%`),
          ],
        },
        {
          name: "Li & Lim",
          kind: t("PDPTW · забор и доставка", "PDPTW · pickup and delivery"),
          count: F.lilim.instances,
          body: [t("Совпадает с лучшим известным решением", "Matches the best known solution")],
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
        // The fact first, then the gap behind it, quieter and in a paragraph of its own.
        const body = f.body.map((text, k) => ({
          text,
          options: { color: k ? C.text2 : C.text1, fontSize: k ? 13 : 14, breakLine: k < f.body.length - 1, paraSpaceBefore: k ? 6 : 0 },
        }));
        this.text(s, `family ${i + 1} body`, body, { x: x + 0.25, y: TOP + 1.82, w: fw - 0.5, h: 1.42 });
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

    // 10 ---------------------------------------------------------------- comparison
    {
      const o = F.ortools;
      const f = F.solomon_fleet;
      const s = this.slide({
        section: SECTIONS.evidence,
        key: "10 comparison",
        kicker: t("Сравнение", "Comparison"),
        title: t(
          `При равном времени движок обходит OR-Tools на ${o.better} задачах из ${o.instances} и не проигрывает ни одной`,
          `At equal time the engine beats OR-Tools on ${o.better} of ${o.instances} instances and loses none`,
        ),
        source: t(
          "docs/benchmarks/ortools-vs-alns.md, solvers.md · один поток, оба плана проверяет один верификатор",
          "docs/benchmarks/ortools-vs-alns.md, solvers.md · one thread, one verifier scores both plans",
        ),
        notes: t(
          `Сравнение при равном времени и на одном верификаторе. Против OR-Tools в открытой конфигурации PCI + GLS: ${o.instances} задач по ${o.seconds} секунд, лучше на ${o.better}, одинаково на ${o.equal}, хуже ни на одной; грузовые дни со смешанным парком на ${this.range(o.cargo_cheaper_pct)}% дешевле и обходятся на ${o.cargo_fewer_vehicles} ${plural(o.cargo_fewer_vehicles, "машину", "машины", "машин")} меньше. На Solomon, где сначала считается число машин, движок держит число машин лучшего известного решения на всех ${f.engine} задачах, PyVRP — на ${f.pyvrp}. PyVRP силён в чистом расстоянии на задачах в 1000 клиентов, а по числу машин и правилам для водителей впереди движок.`,
          `A comparison at equal time on one verifier. Against OR-Tools in the open PCI + GLS configuration: ${o.instances} instances at ${o.seconds} seconds each, better on ${o.better}, equal on ${o.equal}, worse on none; freight days with a mixed fleet are ${this.range(o.cargo_cheaper_pct)}% cheaper with ${o.cargo_fewer_vehicles} fewer vehicle${o.cargo_fewer_vehicles === 1 ? "" : "s"}. On Solomon, where the fleet size counts first, the engine holds the best known fleet size on all ${f.engine} instances, PyVRP on ${f.pyvrp}. PyVRP is strong on pure distance at 1,000 customers, while the engine leads on fleet size and drivers' rules.`,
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
        [String(o.equal), t("вровень", "tied"), C.text1],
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
          `дешевле грузовые дни со смешанным парком, и машин нужно на ${o.cargo_fewer_vehicles} меньше`,
          `cheaper on freight days with a mixed fleet, with ${o.cargo_fewer_vehicles} fewer vehicle${o.cargo_fewer_vehicles === 1 ? "" : "s"}`,
        ),
        { x: rx, y: 4.9, w: rw, h: 0.55, color: C.text1 },
      );
      this.text(
        s,
        "pyvrp",
        t(
          `На 1000 клиентах у PyVRP короче расстояние: +${n(F.gh1000_gap_pct.pyvrp)}% против +${n(F.gh1000_gap_pct.engine)}%. Движок впереди по числу машин и ставит перерывы водителя — в открытом PyVRP их нет.`,
          `At 1,000 customers PyVRP is shorter on pure distance: +${n(F.gh1000_gap_pct.pyvrp)}% against +${n(F.gh1000_gap_pct.engine)}%. The engine wins on fleet size and schedules drivers' breaks, which open-source PyVRP lacks.`,
        ),
        { x: rx, y: 5.62, w: rw, h: 0.9, fontSize: 13, color: C.text2 },
      );
    }

    // 11 ---------------------------------------------------------------- capabilities
    {
      const s = this.slide({
        section: SECTIONS.evidence,
        key: "11 capabilities",
        kicker: t("Возможности", "Capabilities"),
        title: t(
          "Движок отличает проверка с сертификатом и доказанный оптимум на той же модели",
          "What sets the engine apart: a check with a certificate and a proven optimum on the same model",
        ),
        source: t(
          "По документации проектов на 14.11.2026; прочерк — функции в ней нет · docs/comparison.md",
          "From each project's documentation, 14 Nov 2026; a dash: not in it · docs/comparison.md",
        ),
        notes: t(
          "Таблица сверена по документации проектов на 14 ноября 2026 года; прочерк значит, что функции в документации нет. Окна и разнородный парк умеют все. Рейсы, перерывы и пробки есть не у каждого, а у движка все три работают в одной модели. Двух нижних строк в документации остальных четырёх нет: доказанного оптимума на той же модели и проверки плана с сертификатом «почему нельзя». Полная таблица, с jsprit и Timefold, — в docs/comparison.md.",
          "The table is checked against each project's documentation as of 14 November 2026; a dash means the feature is not in that documentation. Everyone handles windows and a mixed fleet. Trips, breaks and rush hours are patchy elsewhere, while the engine runs all three in one model. The two bottom rows appear in none of the other four projects' documentation: a proven optimum on the same model and a plan check with a ‘why not’ certificate. The full table, with jsprit and Timefold, is in docs/comparison.md.",
        ),
      });
      const tint = (i) => (i === 1 ? { fill: { color: HEX.blueTint } } : {});
      const rule = (pt) => [null, null, { type: "solid", pt, color: HEX.line }, null];
      const head = (value, i) => ({ text: value, options: { bold: true, fontSize: 12, color: i === 1 ? C.accent1 : C.text2, lang: this.L, align: i ? "center" : "left", valign: "bottom", border: rule(1), margin: [6, 8, 6, 8], ...tint(i) } });
      const mark = (value, i) => {
        const yes = value === "✓";
        const no = value === "—";
        return {
          text: value,
          options: {
            fontSize: yes || no ? 18 : 13,
            bold: yes,
            color: yes ? HEX.green : no ? HEX.gray : C.text1,
            lang: this.L,
            align: "center",
            valign: "middle",
            border: rule(0.75),
            margin: [7, 6, 7, 6],
            ...tint(i),
          },
        };
      };
      const label = (value) => ({ text: value, options: { fontSize: 14, bold: true, color: C.text1, lang: this.L, valign: "middle", border: rule(0.75), margin: [7, 8, 7, 0] } });
      const Y = "✓";
      const N = "—";
      const table = [
        [t("Окна времени и разнородный парк", "Time windows and a mixed fleet"), [Y, Y, Y, Y, Y]],
        [t("Несколько рейсов за смену", "Several trips per shift"), [Y, t("вручную", "by hand"), N, Y, Y]],
        [t("Перерыв водителя", "The driver's break"), [Y, Y, Y, "Enterprise", N]],
        [t("Пробки по часам суток", "Rush hours by time of day"), [Y, N, N, N, Y]],
        [t("Доказанный оптимум на\u00a0той\u00a0же\u00a0модели", "A proven optimum on the same model"), [Y, N, N, N, N]],
        [t("Проверка плана с сертификатом «почему нельзя»", "A plan check with a ‘why not’ certificate"), [Y, N, N, N, N]],
        [t("Лицензия", "Licence"), ["MIT", "Apache-2.0", "BSD-2", "MIT", t("сервис", "service")]],
      ];
      const rows = [
        [head("", 0), ...["MobiRoute", "OR-Tools", "VROOM", "PyVRP", t("Яндекс Маршрутизация", "Yandex Routing")].map((name, i) => head(name, i + 1))],
        ...table.map(([name, values]) => [label(name), ...values.map((v, i) => mark(v, i + 1))]),
      ];
      const first = 3.9;
      const rest = (CW - first) / 5;
      s.addTable(rows, { objectName: `${s.key}: table`, x: MX, y: TOP, w: CW, colW: [first, rest, rest, rest, rest, rest] });
    }

    // 12 ---------------------------------------------------------------- speed
    {
      const sp = F.speedup;
      const least = Math.floor(Math.min(...Object.values(sp)));
      const most = Math.round(Math.max(...Object.values(sp)));
      const fz = F.fuzz;
      const s = this.slide({
        section: SECTIONS.evidence,
        key: "12 speed",
        kicker: t("Скорость", "Speed"),
        title: t(
          `Ядро на Rust ускоряет поиск в ${least}–${most} ${plural(most, "раз", "раза", "раз")} и даёт те же планы бит в бит`,
          `The Rust kernel speeds the search up ${least}–${most} times and returns the same plans bit for bit`,
        ),
        source: t(
          "docs/benchmarks/vrp-speed.md, realtime-dispatch.md · Linux x86_64, Python 3.13, один поток",
          "docs/benchmarks/vrp-speed.md, realtime-dispatch.md · Linux x86_64, Python 3.13, one thread",
        ),
        notes: t(
          `Горячая часть поиска — вставка заказов и проверка расписания — переписана на Rust. Алгоритм тот же: тесты требуют одинаковых планов вплоть до всей траектории ALNS. Больше всего выигрывает перевозка людей с лимитами поездки, в ${n(sp.darp)} раза; на грузовых днях заметная часть времени уходит на цену маршрута для каждого типа машины, она считается на Python, и это следующий резерв скорости. Дифференциальный прогон сверил ${fz.insertions_k} тысяч вставок, ${fz.plans_k} тысяч планов и ${fz.instances} случайных задач — расхождений нет.`,
          `The hot part of the search, order insertion and the schedule check, is rewritten in Rust. The algorithm is the same: tests require identical plans down to the whole ALNS trajectory. Passenger trips with ride-time limits gain the most, ${n(sp.darp)} times; on freight days a good part of the time goes into pricing a route on every vehicle type, which is Python and the next reserve of speed. A differential run compared ${fz.insertions_k} thousand insertions, ${fz.plans_k} thousand plans and ${fz.instances} random instances, with no differences.`,
        ),
      });
      const cw = 7.6;
      this.text(s, "chart head", t("Ускорение против эталона на Python, раз", "Speed-up over the Python reference, times"), { x: MX, y: TOP, w: cw, h: 0.34, fontSize: 15, bold: true });
      const x = "×";
      const rows = [
        [t("Перевозка людей (DARP)", "Passenger trips (DARP)"), sp.darp],
        [t("Забор и доставка (PDPTW)", "Pickup and delivery (PDPTW)"), sp.pdptw],
        [t("Грузовой день с пробками", "Freight day with rush hours"), sp.traffic],
        [t("Окна (VRPTW)", "Time windows (VRPTW)"), sp.vrptw],
        [t("Восемь типов машин", "Eight vehicle types"), sp.eight_types],
        [t("Разделённый перерыв", "Split break"), sp.split_break],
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
          `на ответ по новой заявке в 95% случаев, а пересчёт в OR-Tools занимает ${n(F.ortools_resolve_p95_s)}${NBSP}с`,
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

    // 13 ---------------------------------------------------------------- ladder
    {
      const lp = F.ladder_pct;
      const s = this.slide({
        section: SECTIONS.effect,
        key: "13 ladder",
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
          `Одни и те же 140 перевозок, окна и машины; меняется только момент, когда диспетчер узнаёт о заявке. Переоптимизация без новых сведений почти не двигает пробег: в среднем ${n(lp.reopt)}%. Заявка за 60 минут до готовности груза сокращает пробег на ${this.range(F.ladder_m60_range_pct)}%, порожний — на ${this.range(F.ladder_m60_empty_pct)}%, а с планом смены утром тот же объём везут шесть машин вместо девяти. За 120 минут пробег падает ещё сильнее, но неровно: на ${this.range(F.ladder_m120_range_pct)}% в зависимости от дня; рабочая точка — 60 минут или план смены.`,
          `The same 140 moves, windows and vehicles; only the moment the dispatcher learns about a move changes. Re-optimisation without new information barely moves the distance: ${n(lp.reopt)}% on average. A move announced 60 minutes before the cargo is ready cuts distance by ${this.range(F.ladder_m60_range_pct)}% and empty running by ${this.range(F.ladder_m60_empty_pct)}%, and a shift plan known in the morning serves the same volume with six vehicles instead of nine. At 120 minutes the distance falls further but less evenly, by ${this.range(F.ladder_m120_range_pct)}% depending on the day; the working point is 60 minutes or a shift plan.`,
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
          `* Выигрыш неровный: ${this.range(F.ladder_m120_range_pct)}% в зависимости от дня. Рабочая точка — 60 минут или план смены.`,
          `* The gain is uneven: ${this.range(F.ladder_m120_range_pct)}% depending on the day. The working point is a shift plan or orders 60 minutes ahead.`,
        ),
        { x: rx, y: 5.8, w: rw, h: 0.8, fontSize: 12, color: C.text2 },
      );
    }

    // 14 ---------------------------------------------------------------- roubles
    {
      const r = F.roubles_m;
      const d = F.roubles_distance_pct;
      const m = F.effect_model;
      const s = this.slide({
        section: SECTIONS.effect,
        key: "14 roubles",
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
          `Модель масштабирует смену цехового транспорта на заводской парк: ${m.vehicles} машин, ${m.shifts} смены, ${m.days} рабочих дней, ${n(m.km_per_shift, 1)} км за машино-смену. Низкий сценарий берёт худший из трёх дней и низкие ставки, базовый — среднее, высокий — лучший день и высокие ставки. Километр несёт только топливо, шины и ремонт. Строки о парке превращаются в деньги, когда машину с водителем снимают с линии. Всё это — цена ранней информации о заявках, и на данных перевозчика её считает пилот.`,
          `The model scales the plant shift to a factory fleet: ${m.vehicles} vehicles, ${m.shifts} shifts, ${m.days} working days, ${n(m.km_per_shift, 1)} km per vehicle shift. The low scenario takes the worst of the three days and low rates, the base one the mean, the high one the best day and high rates. A kilometre carries only fuel, tyres and repairs. The fleet rows turn into money when a vehicle and its driver come off the line. All of this is the value of early information about orders, and a pilot computes it on a carrier's data.`,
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
          `Модель: ${m.vehicles} машин, ${m.shifts} смены, ${m.days} рабочих дней, ${n(m.km_per_shift, 1)} км за машино-смену, ставки по открытым ценам ${DATA.month.ru.replace("декабрь", "декабря")} года. На данных перевозчика ту же цифру считает пилот.`,
          `The model: ${m.vehicles} vehicles, ${m.shifts} shifts, ${m.days} working days, ${n(m.km_per_shift, 1)} km per vehicle shift, rates from public prices of ${DATA.month.en}. A pilot computes the same figure on a carrier's data.`,
        ),
        { x: MX, y: 5.82, w: CW, h: 0.75, fontSize: 13, color: C.text2 },
      );
    }

    // 15 ---------------------------------------------------------------- route sheets
    {
      const c = F.chelny;
      const s = this.slide({
        section: SECTIONS.effect,
        key: "15 route sheets",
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
          `Синтетический день в Набережных Челнах: склад, три поставщика, ${c.orders} заказов, свои и наёмные машины. ALNS закрывает день ${c.vehicles} машинами, из наёмных нужен один грузовик. Рядом с планом движок пишет показатели парка: пробег ${n(c.distance_km, 1)} км, из них порожний ${n(c.empty_km, 1)}, коэффициент использования пробега ${n(c.beta_pct, 1)}%. Выезд без простоя — так поздно, как позволяет самое раннее возвращение, — освобождает ${n(c.lemma_hours, 1)} часа смены; это лемма 4 математической постановки. LP-оценка по пулу из ${n(c.pool)} маршрутов показывает, что перекомбинация маршрутов пула даст не больше ${n(c.gap_pct, 1)}%. Цены заказов дают двойственные оценки LP: рента показывает, каких машин мало, — фургон ${n(c.rent_van)} ₽, грузовик ${n(c.rent_truck)} ₽, а пересчёт дня с ещё одной машиной даёт точную экономию: ${n(c.resolved_van)} ₽ и ${n(c.resolved_truck)} ₽.`,
          `A synthetic day in Naberezhnye Chelny: a depot, three suppliers, ${c.orders} orders, own and hired vehicles. ALNS covers the day with ${c.vehicles} vehicles, one hired truck among them. Beside the plan the engine writes fleet indicators: ${n(c.distance_km, 1)} km, ${n(c.empty_km, 1)} of them empty, a distance utilisation of ${n(c.beta_pct, 1)}%. Departing without idling, as late as the earliest return allows, frees ${n(c.lemma_hours, 1)} hours of shift time; this is Lemma 4 of the formulation. The LP bound over a pool of ${n(c.pool)} routes shows that recombining the pool's routes would save no more than ${n(c.gap_pct, 1)}%. Order prices come from the LP duals: the rent shows which vehicles are short, ${n(c.rent_van)} ₽ for a van and ${n(c.rent_truck)} ₽ for a truck, and re-solving the day with one more vehicle gives the exact saving, ${n(c.resolved_van)} ₽ and ${n(c.resolved_truck)} ₽.`,
        ),
      });
      const iw = 8.0;
      const box = this.image(s, "route sheets", path.join(ASSETS, `sheets.${this.lang}.png`), { x: MX, y: TOP, w: iw }, t(
        `Маршрутные листы синтетического дня в Набережных Челнах: ${c.vehicles} машин, ${n(c.distance_km, 1)} км, ${n(c.plan_rub)} ₽; у каждой машины на шкале с 8 до 16 часов загрузка на складе, погрузки, выгрузки и ожидание`,
        `Route sheets of the synthetic Naberezhnye Chelny day: ${c.vehicles} vehicles, ${n(c.distance_km, 1)} km, ${n(c.plan_rub)} ₽; for each vehicle, loading at the depot, pickups, drops and waiting on an 08:00 to 16:00 axis`,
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
          label: t("смены освобождает выезд без простоя; маршруты те же", "of shift time freed by leaving without idling"),
        },
        {
          value: `${n(c.gap_pct, 1)}%`,
          label: t(`предел выигрыша от новых сочетаний ${n(c.pool)} маршрутов`, `the ceiling on savings from recombining ${n(c.pool)} pooled routes`),
        },
      ];
      kpis.forEach((kpi, i) => this.stat(s, `kpi ${i + 1}`, { x: rx, y: TOP + i * 1.5, w: rw, h: 1.38, size: 26, ...kpi }));
    }

    pres.addSection({ title: SECTIONS.quality });

    // 16 ---------------------------------------------------------------- quality
    {
      const q = F.tests;
      const fz = F.fuzz;
      const s = this.slide({
        section: SECTIONS.quality,
        key: "16 quality",
        kicker: t("Качество", "Quality"),
        title: t(
          "Каждую цифру повторяет команда, а тесты сверяют тексты с данными",
          "A command reproduces every figure, and tests hold the texts to the data",
        ),
        source: t(
          "README, раздел «Тесты и качество кода» · benchmark/mutation_smoke.py, benchmark/fuzz_differential.py",
          "README, Tests and code quality · benchmark/mutation_smoke.py, benchmark/fuzz_differential.py",
        ),
        notes: t(
          `Каждая таблица в документации написана скриптом из каталога benchmark, и повторный прогон с тем же зерном даёт те же стоимости. Тестов ${q.fast_suite}, из них ${q.hypothesis} — свойства на Hypothesis, покрытие ${q.coverage_pct}%. Тесты ловят все ${q.mutations} намеренно внесённых ошибок. Отдельные тесты сверяют тексты с данными: число эталонов на сайте — с файлами, число тестов в README — с набором, а громкие обещания об оптимуме и экономии без доказательства в README и на сайт не пройдут.`,
          `Every table in the documentation is written by a script in benchmark, and a re-run with the same seed gives the same costs. There are ${q.fast_suite} tests, ${q.hypothesis} of them Hypothesis properties, with ${q.coverage_pct}% coverage. The tests catch all ${q.mutations} deliberately planted bugs. Separate tests hold the texts to the data: the instance count on the site to the files, the test count in the README to the suite, and loud promises of optimality or savings without proof never reach the README or the site.`,
        ),
      });
      const tiles = [
        { value: n(q.fast_suite), label: t(`${plural(q.fast_suite, "тест", "теста", "тестов")} в быстром наборе, из них ${q.hypothesis} — свойства на Hypothesis`, `tests in the fast suite, ${q.hypothesis} of them Hypothesis properties`) },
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
            "эталонов на сайте тест сверяет с файлами: число в тексте всегда равно числу задач",
            "instances on the site, counted against the files by a test, so the text always matches the data",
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

    // 17 ---------------------------------------------------------------- practices
    {
      const s = this.slide({
        section: SECTIONS.quality,
        key: "17 practices",
        kicker: t("Мировые практики", "World practice"),
        title: t(
          "Движок проверяют и внедряют по правилам, принятым в исследованиях и у лидеров отрасли",
          "The engine is tested and rolled out the way research and industry leaders do it",
        ),
        source: t(
          "DIMACS VRP Challenge 2021–2022 · Wouda и др. (2024) · остальные источники — docs/comparison.md",
          "DIMACS VRP Challenge 2021–2022 · Wouda et al. (2024) · other sources: docs/comparison.md",
        ),
        notes: t(
          `Шесть практик, по которым мир судит о маршрутизации, и как каждая сделана здесь. Решатели сравнивают на открытых эталонах по разрыву к лучшему известному решению — так устроен и конкурс DIMACS 2021–2022. Основа — сильная метаэвристика: на конкурсе почти все лидеры стояли на HGS, PyVRP занял первое место в треке VRPTW; здесь работает ALNS на ядре Rust, и на Solomon он держит число машин лучшего известного решения на всех ${F.solomon.at_reference_fleet} задачах. Точный метод служит мерилом на малых задачах. Результат сложного алгоритма проверяет отдельный простой код по сертификату — это идея сертифицирующих алгоритмов. Правила рабочего времени водителя входят в саму модель, как в работах Гёля. И внедряют по шагам с измерением, как UPS внедряла ORION.`,
          `Six practices by which the world judges routing, and how each is done here. Solvers are compared on public instances by the gap to the best known solution; the DIMACS challenge of 2021–2022 works the same way. The base is a strong metaheuristic: at the challenge most leaders were built on HGS, and PyVRP won the VRPTW track; here ALNS runs on a Rust kernel and holds the best known fleet size on all ${F.solomon.at_reference_fleet} Solomon instances. An exact method is the yardstick on small instances. Separate simple code checks a complex algorithm's result through a certificate, the idea of certifying algorithms. Drivers' working-time rules sit inside the model itself, as in Goel's work. And rollout goes step by step with measurement, as UPS rolled out ORION.`,
        ),
      });
      const head = (value) => ({ text: value, options: { bold: true, fontSize: 12, color: C.text2, lang: this.L, border: [null, null, { type: "solid", pt: 1, color: HEX.line }, null], margin: [2, 8, 6, 0] } });
      const cell = (value, extra = {}) => ({ text: value, options: { fontSize: 14, color: C.text1, lang: this.L, border: [null, null, { type: "solid", pt: 0.75, color: HEX.line }, null], margin: [5, 8, 5, 0], valign: "middle", ...extra } });
      const rows = [
        [head(t("Практика", "Practice")), head(t("Где принята", "Where it is standard")), head(t("Как здесь", "How it is done here"))],
        [
          cell(t("Открытые эталоны и разрыв к лучшему известному", "Public instances and the gap to the best known"), { bold: true }),
          cell(t("Solomon, Cordeau, CVRPLIB; конкурс DIMACS 2021–2022", "Solomon, Cordeau, CVRPLIB; the DIMACS challenge 2021–2022")),
          cell(t(`${F.instances} эталонов, разрыв по каждому на сайте`, `${F.instances} instances, the gap for each on the site`)),
        ],
        [
          cell(t("Сильная метаэвристика", "A strong metaheuristic"), { bold: true }),
          cell(t("ALNS (Ropke, Pisinger 2006); HGS — основа PyVRP, 1-е место в VRPTW на DIMACS", "ALNS (Ropke, Pisinger 2006); HGS, the core of PyVRP, which won the DIMACS VRPTW track")),
          cell(t(`ALNS на ядре Rust: число машин лучшего известного решения на всех ${F.solomon.at_reference_fleet} задачах Solomon`, `ALNS on a Rust kernel: the best known fleet size on all ${F.solomon.at_reference_fleet} Solomon instances`)),
        ],
        [
          cell(t("Точный метод как мерило", "An exact method as the yardstick"), { bold: true }),
          cell(t("CP-SAT и MIP на малых задачах", "CP-SAT and MIP on small instances")),
          cell(t(`ALNS совпал с доказанным оптимумом на ${F.exact_match.alns_matches} задачах из ${F.exact_match.instances}`, `ALNS matched the proven optimum on ${F.exact_match.alns_matches} of ${F.exact_match.instances} instances`)),
        ],
        [
          cell(t("Независимая проверка результата", "An independent check of the result"), { bold: true }),
          cell(t("Сертифицирующие алгоритмы (McConnell и др. 2011)", "Certifying algorithms (McConnell et al. 2011)")),
          cell(t("Верификатор не делит код с поиском; отказ — отрицательный цикл с минутами", "The verifier shares no code with the search; a refusal is a negative cycle with minutes")),
        ],
        [
          cell(t("Режим труда водителя в самой модели", "Drivers' working time inside the model"), { bold: true }),
          cell(t("Goel 2009; Goel, Vidal 2014: регламент ЕС 561/2006", "Goel 2009; Goel, Vidal 2014: EU Regulation 561/2006")),
          cell(t("Перерыв 45 мин после 4,5 ч за рулём, можно 15 + 30 — по 561/2006 и приказу № 160", "A 45-min break after 4.5 h at the wheel, split 15 + 30 too, per 561/2006 and Russian order 160")),
        ],
        [
          cell(t("Внедрение по шагам с измерением", "Step-by-step rollout with measurement"), { bold: true }),
          cell(t("UPS ORION (Holland и др. 2017): поэтапно, больше 10 лет", "UPS ORION (Holland et al. 2017): in stages, over more than 10 years")),
          cell(t("Ретроспектива, теневой режим, чередование смен с правилом отката", "A retrospective, a shadow mode, alternating shifts with a rollback rule")),
        ],
      ];
      s.addTable(rows, { objectName: `${s.key}: table`, x: MX, y: TOP, w: CW, colW: [3.35, 4.1, 4.683] });
    }

    // 18 ---------------------------------------------------------------- scope
    {
      const s = this.slide({
        section: SECTIONS.quality,
        key: "18 scope",
        kicker: t("Рабочая зона", "Scope"),
        title: t(
          "Сегодня движок закрывает перерывы, рейсы и пробки; дороги и данные перевозчика добавляет пилот",
          "Today the engine covers breaks, trips and rush hours; a pilot adds roads and the carrier's data",
        ),
        source: t(
          "README, раздел «Область применения» · план развития — docs/comparison.md · полный список — docs/limitations.ru.md",
          "README, Scope · roadmap: docs/comparison.md · the full list: docs/limitations.md",
        ),
        notes: t(
          `Что работает сегодня, что добавляет пилот и что дальше по плану развития. Движок измерен на открытых эталонах и синтетических днях, при равном времени против четырёх открытых решателей, а ядро на Rust сверено с эталоном на Python. Пилот приносит данные перевозчика, дорожные матрицы OSRM или Valhalla с грузовым профилем, ставки и правила цехов. В плане развития — запрет въезда по часам суток, многодневные рейсы с суточным и недельным отдыхом, пробки и несколько рейсов в живом диспетчере. Сегодня такой день диспетчер отклоняет с кодом ошибки, так что неверный план до водителя не доходит. План развития — в docs/comparison.md, полный список — в docs/limitations.`,
          `What works today, what a pilot adds and what comes next on the roadmap. The engine is measured on public instances and synthetic days, at equal time against four open solvers, and the Rust kernel is checked against the Python reference. A pilot brings the carrier's data, OSRM or Valhalla road matrices with a truck profile, its rates and workshop rules. On the roadmap: time-of-day access bans, multi-day trips with daily and weekly rest, rush hours and several trips in the live dispatcher. Today the dispatcher refuses such a day with an error code, so a wrong plan never reaches a driver. The roadmap is in docs/comparison.md, the full list in docs/limitations.`,
        ),
      });
      const cols = [
        {
          head: t("Работает сегодня", "Works today"),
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
          head: t("Добавляет пилот", "A pilot adds"),
          mark: "+",
          fill: C.accent1,
          items: [
            t(`${F.pilot.days} дней истории перевозчика: заявки, машины, фактические маршруты`, `${F.pilot.days} days of the carrier's history: orders, vehicles, actual routes`),
            t("Дорожные матрицы OSRM или Valhalla с грузовым профилем", "Road matrices from OSRM or Valhalla with a truck profile"),
            t("Ставки перевозчика и правила его цехов", "The carrier's rates and its workshop rules"),
          ],
        },
        {
          head: t("В плане развития", "On the roadmap"),
          mark: "→",
          fill: HEX.gray,
          items: [
            t("Запрет въезда по часам суток", "Time-of-day access bans"),
            t("Многодневные рейсы с суточным и недельным отдыхом", "Multi-day trips with daily and weekly rest"),
            t("Пробки и несколько рейсов в живом диспетчере; сегодня такой день он отклоняет с кодом ошибки", "Rush hours and several trips in the live dispatcher, which today refuses such a day with an error code"),
          ],
        },
      ];
      const cw = (CW - 2 * 0.3) / 3;
      cols.forEach((col, i) => {
        const x = MX + i * (cw + 0.3);
        this.card(s, `column ${i + 1}`, { x, y: TOP, w: cw, h: 3.75 });
        this.badge(s, `column ${i + 1} mark`, col.mark, x + 0.28, TOP + 0.28, { size: 0.46, fill: col.fill });
        this.text(s, `column ${i + 1} head`, col.head, { x: x + 0.9, y: TOP + 0.28, w: cw - 1.15, h: 0.46, fontSize: 18, bold: true, valign: "middle" });
        this.text(
          s,
          `column ${i + 1} items`,
          col.items.map((item, k) => ({ text: item, options: { bullet: { indent: 16 }, breakLine: k < col.items.length - 1, paraSpaceAfter: 9 } })),
          { x: x + 0.28, y: TOP + 0.98, w: cw - 0.5, h: 2.6, fontSize: 15, color: C.text1 },
        );
      });
    }

    pres.addSection({ title: SECTIONS.pilot });

    // 19 ---------------------------------------------------------------- path to a carrier
    {
      const sh = F.pilot.shadow_weeks;
      const s = this.slide({
        section: SECTIONS.pilot,
        key: "19 path",
        kicker: t("Путь к перевозчику", "Route to a carrier"),
        title: t(
          "Начинаем с проверки: она встаёт поверх любой системы",
          "We start with the check: it sits on top of any system",
        ),
        source: t("docs/investor.md, раздел «С чего начинать» · docs/kamaz.md, раздел «Пилот»", "docs/investor.md, section on where to start (in Russian) · docs/kamaz.md, pilot section"),
        notes: t(
          `Новый планировщик означает смену системы перевозчика, а такие проекты идут годами. Проверка встаёт поверх любой системы: план выгружается в JSON, vrp-verify отвечает кодом 0, 2 или 3 и списком причин. Отсюда три ступени. Аудит плана: доля маршрутов без законного расписания, причины и минуты по каждому рейсу — это первые две недели пилота. Библиотека для разработчиков TMS: проверка и вставка заказа внутри их системы, через HTTP-сервис или Docker. Планировщик целиком — после теневого режима на ${this.range(sh)} недель и чередования смен, когда доверие заработано. Код открыт, так что перевозчик платит за проверку, внедрение и ответственность за результат.`,
          `A new planner means changing a carrier's system, and such projects take years. A check sits on top of any system: the plan is exported as JSON, and vrp-verify answers with code 0, 2 or 3 and a list of reasons. Hence three stages. A plan audit: the share of routes with no legal schedule, the reasons and the minutes for each trip; this is the first two weeks of a pilot. A library for TMS developers: checking and order insertion inside their system, through the HTTP service or Docker. The full planner follows a ${this.range(sh)}-week shadow mode and alternating shifts, once trust is earned. The code is open, so a carrier pays for checking, rollout and accountability for the result.`,
        ),
      });
      const items = [
        [
          t("Аудит плана", "Plan audit"),
          t(
            "Доля маршрутов без законного расписания, причины и минуты по каждому рейсу — для перевозчика или его заказчика.",
            "The share of routes with no legal schedule, the reasons and the minutes for each trip, for a carrier or its customer.",
          ),
          t("Первые две недели пилота", "The first two weeks of a pilot"),
        ],
        [
          t("Библиотека для TMS", "A library for TMS"),
          t(
            `Проверка и вставка заказа внутри чужой системы; вставка отвечает быстрее ${n(F.dispatch_p95_ms)}${NBSP}мс в 95% случаев.`,
            `Checking and order insertion inside another system; an insertion answers in under ${n(F.dispatch_p95_ms)}${NBSP}ms in 95% of cases.`,
          ),
          t("В любой момент: HTTP-сервис и Docker", "Any time: the HTTP service and Docker"),
        ],
        [
          t("Весь планировщик", "The full planner"),
          t(
            "Утренний план, заявки по ходу дня, маршрутные листы и цены заказов.",
            "The morning plan, orders during the day, route sheets and order prices.",
          ),
          t(`После ${this.range(sh)} недель теневого режима и чередования смен`, `After a ${this.range(sh)}-week shadow mode and alternating shifts`),
        ],
      ];
      const pw = (CW - 2 * 0.3) / 3;
      const ph = 2.75;
      items.forEach(([head, body, when], i) => {
        const x = MX + i * (pw + 0.3);
        this.card(s, `stage ${i + 1}`, { x, y: TOP, w: pw, h: ph });
        this.badge(s, `stage ${i + 1} number`, String(i + 1), x + 0.28, TOP + 0.28);
        this.text(s, `stage ${i + 1} head`, head, { x: x + 0.9, y: TOP + 0.28, w: pw - 1.15, h: 0.46, fontSize: 18, bold: true, valign: "middle" });
        this.text(s, `stage ${i + 1} body`, body, { x: x + 0.28, y: TOP + 0.98, w: pw - 0.56, h: 1.1, color: C.text1 });
        this.text(s, `stage ${i + 1} when`, when, { x: x + 0.28, y: TOP + ph - 0.62, w: pw - 0.56, h: 0.4, fontSize: 14, bold: true, color: C.accent1, valign: "bottom" });
        if (i < 2) {
          s.addShape(pres.ShapeType.line, {
            objectName: `${s.key}: arrow ${i + 1}`,
            x: x + pw + 0.04,
            y: TOP + 0.51,
            w: 0.22,
            h: 0,
            line: { color: HEX.gray, width: 2, endArrowType: "triangle" },
          });
        }
      });
      const by = TOP + ph + 0.25;
      this.text(
        s,
        "how",
        [
          { text: t("Системе перевозчика менять ничего не нужно: ", "Nothing in the carrier's system has to change: "), options: { bold: true } },
          { text: t("план выгружается в JSON, а\u00a0", "the plan is exported as JSON, and ") },
          { text: "mobiroute vrp-verify", options: { fontFace: "Courier New", bold: true } },
          { text: t(" отвечает кодом 0, 2 или 3 и списком причин с минутами.", " answers with code 0, 2 or 3 and a list of reasons with minutes.") },
        ],
        { x: MX, y: by, w: CW, h: 0.65, fontSize: 16, color: C.text1 },
      );
      this.card(s, "model", { x: MX, y: by + 0.72, w: CW, h: 0.75, rectRadius: 0.12 });
      this.text(
        s,
        "model text",
        [
          { text: t("Бизнес-модель. ", "Business model. "), options: { bold: true } },
          {
            text: t(
              "Код открыт под MIT и бесплатен: перевозчик платит за проверку, внедрение и ответственность за результат.",
              "The code is MIT-licensed, with no licence fee: a carrier pays for checking, rollout and accountability for the result.",
            ),
          },
        ],
        { x: MX + 0.3, y: by + 0.72, w: CW - 0.6, h: 0.75, valign: "middle", color: C.text1 },
      );
    }

    // 20 ---------------------------------------------------------------- pilot
    {
      const p = F.pilot;
      const s = this.slide({
        section: SECTIONS.pilot,
        key: "20 pilot",
        kicker: t("Пилот", "Pilot"),
        title: t(
          "Пилот: две недели на истории перевозчика, бесплатно, данные не покидают его серверы",
          "Pilot: two weeks on a carrier's history, free, and the data stays on its servers",
        ),
        source: t("Протокол пилота: docs/kamaz.md, раздел «Пилот» · vrp-import, vrp-verify, vrp-compare", "Pilot protocol: docs/kamaz.md, section ‘Пилот’ (in Russian) · vrp-import, vrp-verify, vrp-compare"),
        notes: t(
          `Пилот — ретроспектива на истории перевозчика, на его серверах под NDA. Первая неделя: выгрузка ${p.days} рабочих дней, проверка фактических планов тем же верификатором и пересчёт тех же дней: заявки по ходу смены, за 30 и 60 минут, план смены утром. Вторая неделя: сравнение с фактом и отчёт в рублях по ставкам перевозчика. Ретроспектива показывает потенциал, а теневой режим и чередование смен переводят его в эффект на парке. Метрики и правило остановки записываются до старта.`,
          `The pilot is a retrospective on a carrier's history, on its servers under an NDA. Week one: an export of ${p.days} working days, the actual plans checked by the same verifier, and the same days re-planned with orders during the shift, 30 and 60 minutes ahead, and a shift plan in the morning. Week two: a comparison with what happened and a report in roubles at the carrier's rates. A retrospective shows the potential, and a shadow mode with alternating shifts turns it into an effect on the fleet. Metrics and the stop rule are written down before the start.`,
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

    // 21 ---------------------------------------------------------------- next steps
    {
      const s = this.slide({
        layout: "DARK",
        section: SECTIONS.pilot,
        key: "21 next",
        kicker: t("Дальше", "Next"),
        title: t("Любую цифру из презентации можно проверить самому", "Every figure in this deck can be checked on your own"),
        notes: t(
          "Всё открыто, и проверка не требует ни звонка, ни NDA. Сайт показывает всё в браузере: проверку маршрута, маршрутные листы, цены заказов и сравнения. docs/reading.md за пять минут объясняет, какое решение принимает программа, какой метод когда и что покрывает модель. Одна команда строит маршрутные листы синтетического дня на своём компьютере. QR-код ведёт на сайт, там же эта презентация в PDF и PowerPoint.",
          "Everything is open, and checking it takes neither a call nor an NDA. The site shows it all in a browser: checking a route, route sheets, order prices and comparisons. docs/reading.md explains in five minutes what the program decides, which method to use when and what the model covers. One command builds the route sheets of the synthetic day on your own computer. The QR code leads to the site, which also holds this deck as PDF and PowerPoint.",
        ),
      });
      const rows = [
        {
          head: t("Открыть сайт", "Open the site"),
          body: [
            { text: t("Сайт с интерактивными примерами: ", "The site with interactive examples: "), options: { color: C.accent6 } },
            { text: "konkovdv.github.io/SynAPS-MobiRoute", options: { color: C.accent5, hyperlink: { url: LINK.site, tooltip: t("Сайт проекта", "Project site") } } },
          ],
        },
        {
          head: t("Прочитать за пять минут", "Read for five minutes"),
          body: [
            
            { text: "docs/reading.md", options: { color: C.accent5, hyperlink: { url: LINK.reading, tooltip: "docs/reading.md" } } },
            { text: t(" — какое решение принимает программа, какой метод когда и что покрывает модель", ": what the program decides, which method to use when and what the model covers"), options: { color: C.accent6 } },
          ],
        },
        {
          head: t("Запустить у себя", "Run it yourself"),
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
          "Независимый проект. Компании и продукты названы по открытым источникам.",
          "An independent project. Companies and products are named from public sources.",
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

    // 22 ---------------------------------------------------------------- questions
    {
      const o = F.ortools;
      const s = this.slide({
        section: SECTIONS.appendix,
        key: "22 questions",
        kicker: t("Приложение", "Appendix"),
        title: t("Короткие ответы на частые вопросы", "Short answers to common questions"),
        source: t("Подробнее: docs/reading.md, docs/comparison.md, docs/limitations.ru.md", "More: docs/reading.md, docs/comparison.md, docs/limitations.md"),
        notes: t(
          "Шесть вопросов, которые задают чаще всего. Остальные ответы — в docs/reading.md и docs/comparison.md: там сравнение с OR-Tools, VROOM, PyVRP, jsprit, Timefold и Яндекс Маршрутизацией.",
          "The six questions asked most often. The other answers are in docs/reading.md and docs/comparison.md, which compares the engine with OR-Tools, VROOM, PyVRP, jsprit, Timefold and Yandex Routing.",
        ),
      });
      const qa = [
        [
          t("Чем это лучше OR-Tools?", "Why not just OR-Tools?"),
          t(
            `При равных ${o.seconds} с на ${o.instances} задачах ALNS лучше на ${o.better}, на остальных ${o.equal} — вровень. OR-Tools остаётся в коде базовой линией.`,
            `With the same ${o.seconds} s on ${o.instances} instances ALNS wins ${o.better} and ties the other ${o.equal}. OR-Tools stays in the code as the baseline.`,
          ),
        ],
        [
          t("Зачем точные методы?", "Why exact methods?"),
          t(
            `Они доказывают оптимум малых задач и держат эвристику в тонусе: на ${F.exact_match.instances} задачах из ${F.exact_match.instances} ALNS с ним совпал.`,
            `They prove the optimum of small instances and keep the heuristic sharp: ALNS matched it on ${F.exact_match.instances} of ${F.exact_match.instances}.`,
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
            "Для пилота — да, и это готово: матрицы даёт сервер OSRM или Valhalla с грузовым профилем.",
            "For a pilot, yes, and it is ready: an OSRM or Valhalla server with a truck profile provides the matrices.",
          ),
        ],
        [
          t("Сколько это стоит?", "What does it cost?"),
          t(
            "Код открыт под MIT, платы за лицензию нет. Пилот бесплатный; деньги идут на внедрение и сопровождение.",
            "The code is MIT-licensed, with no licence fee. The pilot is free; the money goes into rollout and support.",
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

    // 23 ---------------------------------------------------------------- glossary
    {
      const s = this.slide({
        section: SECTIONS.appendix,
        key: "23 glossary",
        kicker: t("Приложение", "Appendix"),
        title: t("Словарь: десять терминов со слайдов", "Glossary: ten terms from the slides"),
        source: t("Подробнее — docs/reading.md, математика — docs/mathematical-formulation.ru.md", "More in docs/reading.md; the mathematics is in docs/mathematical-formulation.md"),
        notes: t(
          "Короткие определения терминов, которые встречаются на слайдах. Подробнее — в docs/reading.md, математика с доказательствами — в docs/mathematical-formulation.",
          "Short definitions of the terms used on the slides. More in docs/reading.md; the mathematics with proofs is in docs/mathematical-formulation.",
        ),
      });
      const terms = [
        ["ALNS", t("Эвристика поиска: раз за разом разрушает часть плана и собирает заново, а удачным ходам даёт больший вес.", "A search heuristic: it keeps destroying part of the plan and rebuilding it, giving more weight to moves that pay off.")],
        ["CP-SAT, MIP", t("Точные методы: находят оптимум и доказывают, что лучше нет. Работают на малых задачах.", "Exact methods: they find the optimum and prove nothing is better. They work on small instances.")],
        [t("Верификатор", "Verifier"), t("Отдельный код, который заново считает время, груз, перерывы и стоимость плана; с поиском кода не делит.", "Separate code that recomputes a plan's times, loads, breaks and cost; it shares no code with the search.")],
        [t("Сертификат", "Certificate"), t("Цикл отрицательного веса в графе правил: доказательство, что расписания нет, и число недостающих минут.", "A negative-weight cycle in the graph of rules: proof that no schedule exists, with the minutes missing.")],
        [t("Эталон", "Benchmark"), t("Открытая задача из литературы с опубликованным лучшим известным решением.", "A public instance from the literature with a published best known solution.")],
        [t("Разрыв", "Gap"), t("На сколько процентов план дороже лучшего известного решения.", "How much more a plan costs than the best known solution, in per cent.")],
        ["VRPTW, PDPTW, DARP", t("Развоз с окнами; забор и доставка в одном рейсе; перевозка людей с лимитом времени в пути.", "Delivery with time windows; pickup and delivery on one trip; passenger trips with a ride-time limit.")],
        [t("LP-оценка", "LP bound"), t("Нижняя граница стоимости: из заданного набора маршрутов дешевле плана не собрать.", "A lower bound on cost: no plan built from a given set of routes can be cheaper.")],
        [t("Порожний пробег", "Empty running"), t("Километры без груза: от выгрузки до следующей погрузки.", "Kilometres driven without cargo, from a drop to the next pickup.")],
        [t("Теневой режим", "Shadow mode"), t("Движок планирует рядом с диспетчером на тех же заявках, а парк работает как прежде.", "The engine plans alongside the dispatcher on the same orders while the fleet works as before.")],
      ];
      const rule = (pt) => [null, null, { type: "solid", pt, color: HEX.line }, null];
      const head = (value) => ({ text: value, options: { bold: true, fontSize: 12, color: C.text2, lang: this.L, border: rule(1), margin: [2, 8, 6, 0] } });
      const term = (value) => ({ text: value, options: { fontSize: 14, bold: true, color: C.accent1, lang: this.L, valign: "top", border: rule(0.75), margin: [6, 8, 6, 0] } });
      const meaning = (value) => ({ text: value, options: { fontSize: 14, color: C.text1, lang: this.L, valign: "top", border: rule(0.75), margin: [6, 8, 6, 0] } });
      const gw = (CW - 0.4) / 2;
      [terms.slice(0, 5), terms.slice(5)].forEach((part, i) => {
        const rows = [[head(t("Термин", "Term")), head(t("Что значит", "What it means"))], ...part.map(([a, b]) => [term(a), meaning(b)])];
        s.addTable(rows, { objectName: `${s.key}: table ${i + 1}`, x: MX + i * (gw + 0.4), y: TOP, w: gw, colW: [1.85, gw - 1.85] });
      });
    }

    for (const [s, source] of this.sources) s.addText(this.sourceRuns(source), { placeholder: "source", lang: this.L });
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

// Typography that line breaking cannot be trusted with. A non-breaking space keeps a dash with the
// word before it; a one-letter word, a short Russian preposition or particle and the English article
// with the word after it, and «же», «ли», «бы» with the word before; a number with its unit and
// «12 of 18» in one piece; and the phrases in GLUE, where a break would leave one short word alone
// on the last line of a box.
const UNIT = [
  "мс", "с", "км", "ч", "мин", "минут", "минуты", "млн", "тыс", "машин", "машины", "задач", "задачах",
  "заказов", "маршрутов", "раза", "недель", "случаев", "случайных",
  "ms", "s", "km", "h", "min", "minutes", "million", "thousand", "vehicles", "instances", "orders",
  "routes", "times", "random",
].join("|");
const SHORT_RU = "в|к|с|о|у|а|и|на|по|до|из|от|за|об|во|со|ко|не|ни";
const GLUE = [
  "mixed fleet", "fleet size", "driver's break", "orders pays", "order prices",
  "without idling", "Gantt chart", "VRPTW track", "the result", "the model", "error code",
  "and Docker", "come from?", "the baseline", "small instances", "as before", "B_v − B_u ≤ w", "15 + 30",
  "два рейса", "трёх дней", "без простоя", "ловят тесты", "самой модели", "чужой план?",
  "ним совпал", "известным решением", "как прежде",
].map((phrase) => [xmlText(phrase), xmlText(phrase).replaceAll(" ", "\u00a0")]);

function xmlText(text) {
  return text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll("'", "&apos;").replaceAll('"', "&quot;");
}

function nbsp(text) {
  let out = text
    .replace(/ (—|–) /g, "\u00a0$1 ")
    .replace(new RegExp(`(?<=^|[\\s(«])(${SHORT_RU}) `, "giu"), "$1\u00a0")
    .replace(/ (же|ли|бы)(?=$|[\s.,;:!?»)])/gu, "\u00a0$1")
    .replace(/(?<=^|[\s(‘])(an?) (?=[\p{L}\d‘])/giu, "$1\u00a0")
    .replace(/(\d) (of|из) (?=\d)/gu, "$1\u00a0$2\u00a0")
    .replace(/№ (?=\d)/gu, "№\u00a0")
    .replace(/(?<=^|\s)(gap|worst|разрыв|худший) (?=\d)/gu, "$1\u00a0")
    .replace(new RegExp(`(\\d%?) (?=(?:${UNIT})(?![\\p{L}]))`, "gu"), "$1\u00a0");
  for (const [plain, glued] of GLUE) out = out.replaceAll(plain, glued);
  return out;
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
      // Every table on the slides opens with a header row; say so, for screen readers.
      const typo = body
        .replace(/<a:t>([^<]*)<\/a:t>/g, (_, t) => `<a:t>${nbsp(t)}</a:t>`)
        .replaceAll("<a:tblPr/>", '<a:tblPr firstRow="1"/>');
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
