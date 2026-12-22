# Changelog

## Unreleased

### Added
- The price of a promised time. A finished plan now says what an order costs in
  every window it could be promised, without planning again
  (`vrp/promise.py`): a place in a route gives one interval of possible
  service starts, so one scan prices all windows at once, 0.2 ms for an order
  of a 45-order day. And it says which promises to move
  (`vrp/bundles.py`): sets of customers who, if all of them take another hour,
  make a vehicle unnecessary. On a well-planned day a single move is worth
  next to nothing; the money is in the sets. Routes seen by a search that may
  break windows at a price go into the set-partitioning model, which picks the
  best plan at several prices of consent. The discounts, the odds and the
  order of the calls follow from one number per customer, learned from
  answers (`vrp/consent.py`); what a set is worth at most does not depend on
  it. No offer buys more than 95 % certainty: the last percent would cost more
  than everything before it. Checked against an enumeration of every insertion
  on days of nine kinds, and every plan by the verifier.
- That search runs in the kernel (`src/vrp/bundles.rs`, kernel 0.9.0): the
  whole loop, not one call of it, 30 times faster on a cargo day and 44 times
  on a shuttle day with one thread, and four searches run side by side. Same
  routes, same order, same prices as the reference in Python.
- Set partitioning can leave out the routes that cannot matter
  (`narrow=True`, used by that search). A route whose reduced cost in the LP
  is above the gap between the LP bound and a known plan is in no better plan,
  so the exact model gets a small part of the pool and the optimum stays the
  same.
- A plan written with order numbers can name a return to the depot:
  `"reload"` between the trips of a van. Such plans needed the engine's own
  node number there.
- A road matrix is asked for by place, not by stop. A supplier or a dock comes
  up in many orders, and every stop there was a row and a column of its own:
  200 orders from one warehouse made a table of 401 points, now of 201 places,
  a quarter of the cells to compute or, with a paid matrix service, to pay for.
  The engine gets the same matrices to the last bit. The offline matrix
  computes both directions of a pair at once, and a missing road is named by
  its ends (`GEO_OSRM_NO_ROUTE:55.73,52.37->55.76,52.45`), not by two numbers.
- A matrix source that remembers (`geo.Remembered`). A day with one order more
  is the last day and one row and one column: OSRM and Valhalla are asked for
  these two only, 801 cells instead of 160,801 on a day of 400 places, and for
  nothing where every place is known. The matrices are the same to the last
  bit.
- The search is held to the best of all plans. `tests/vrp_oracle.py` lists
  every plan of a day of two to four orders and up to four vehicles: every
  order of stops, every return to the depot, every split, every refusal, with
  not a line of the search in it. `tests/test_vrp_optimum.py` compares ALNS
  with it on days of nine kinds (plain, breaks, second trips, rush hours, a
  shift paid with its waiting, orders at a price, two prices of a vehicle, a
  matrix without the triangle inequality), 30 of each in the fast suite and
  1,000 in the slow one. No plan is ever cheaper than the optimum, and the
  best of three runs misses it on 6 days of 9,000; they are listed by seed
  with the reason. The first run, one seed and 400 iterations, misses it on 10
  where the engine missed 27 before. The exact model finds the optimum of every
  day it takes and proves that the rest cannot be served.
- A new trip is a place like any other. The repair puts orders between stops a
  route already has, so it could lengthen a trip but not start one: a van with
  room for five pallets left the second order of four at the depot, and store
  days hired trucks while the own vans made one trip of three. Every vehicle
  with trips to spare is now offered an empty one before each repair
  (`vrp/trips.py`), an order left out is tried with a reload at every place of
  every route, and a reload whose two trips fit into one goes. On 24 store days
  with two seeds and 1,000 iterations each the plans cost 9.6% less (95%
  interval 8.1 to 11.2), 2.5% less with breaks and 3.6% less in traffic.
- Vehicle types and refusals are chosen in one problem. A route is priced on
  every type without the optional orders that do not pay there, and the
  transportation problem over those prices picks both (Lemma 7 in the
  formulation). One after the other they went wrong: the cheap van went to the
  route it saved most on, that route was then refused, and with it the one the
  van would have paid for. The types are also chosen between the removal and
  the repair on half of the steps, and a random part of the orders left out is
  offered the room before the orders just removed.
- A merge may take a vehicle that is in use. Its route moves to another type,
  whose route may move on, along the cheapest chain to a spare vehicle; the
  merge pays for the chain. A large vehicle used to stay with the small route
  that got it first, and two routes that needed it together were never tried.
- The exact mode takes its start from the best of four searches instead of one.
  On 14-order days one search of 2,000 iterations ends at the best known plan in
  78% of runs and was once 30% dearer; the best of four in 88%, never more than
  2% dearer, for a second of extra time. The warm-start study now measures its
  gaps against twelve longer runs as well.
- When waiting is paid (`time_cost = "duty"`), every order of a new best plan is
  tried at every place of its route at the full price of the shift
  (`vrp/reorder.py`); the repair prices legs, not waiting.
- The router clients ask again. OSRM and Valhalla answers 429, 502, 503 and 504
  are retried twice, after 0.5 and 2 s; any other refusal carries the reason the
  router gave (`GEO_OSRM_TooBig:Too many table coordinates`), and a page that is
  not JSON leaves its status (`GEO_OSRM_HTTP_502`) instead of a traceback.
- Slides in Russian and English, 23 each, as PDF and PowerPoint with speaker
  notes: why now, how the check works, the comparison with OR-Tools, PyVRP,
  VROOM and Yandex Routing, the effect in kilometres and roubles, world
  practice, scope and roadmap, the path to a carrier and the pilot, a FAQ and
  a glossary. Shown on the site (a strip of previews, each named by its slide
  title and opening its page) and in both READMEs. One pptxgenjs script builds
  both languages from `deck/facts.json`, where every figure names its source;
  each source line links to the file in the repository, and the build stops
  if the file is missing. `deck/render.py` makes tagged PDFs with the
  document language and a bookmark per slide, and the previews. See
  `deck/README.md`.
- `mobiroute serve` and a `Dockerfile`: the engine as an HTTP JSON service on the
  standard library. `GET /healthz` for probes, `POST /v1/solve` (`alns`, `exact`
  or `auto`; `auto` returns the choice and its reason), `POST /v1/verify` for a
  plan from any system. Every refusal is JSON with a code; limits on the body,
  the orders, the matrices, the exact model and the time; at most `--max-solves`
  solves at once, one more is answered 503 `BUSY` with `Retry-After`. No
  outbound calls, bodies never logged, SIGTERM lets requests in progress finish.
  The image runs as UID 10001 with no compiler inside.
- `mobiroute vrp-import --orders --vehicles --depots --out`: a day from three
  CSV tables as 1C, Excel or a TMS export them (UTF-8, Windows-1251 or
  UTF-16; `;`, `,` or tab; decimal commas; Russian or English headers) into
  the geo format `vrp-solve --geo` takes. Columns it does not read are
  listed; a refused cell is named by table, row and column
  (`TABLE_BAD_NUMBER:orders:row 7:demand_kg`). `examples/csv` holds a day in
  Naberezhnye Chelny written the way Russian Excel saves CSV;
  `docs/tables.md` and `docs/tables.ru.md` list every column.
- `mobiroute vrp-compare`: methods (`alns`, `ortools`, `exact`) and plans
  from other systems on the same days. Every plan is re-checked by the
  verifier and priced by one cost model; each method is paired with the
  reference by relative differences per day, with the exact sign test, the
  Wilcoxon signed-rank test (exact up to 25 untied days, otherwise the
  normal approximation with tie and continuity corrections) and a percentile
  bootstrap interval of the mean. A solver that refuses a day's rules leaves
  one skipped cell, not a failed comparison. Report in Markdown (Russian or
  English) and JSON; `docs/compare.md` and `docs/compare.ru.md`.
- A plan may give a route's stops by order ids (`"stops": ["101", "109",
  "109"]`): the first appearance of an order is its first stop, the second
  its delivery. A carrier's actual routes no longer need this engine's node
  numbers; `vrp-verify` and `vrp-compare --plans` read both forms.
- `benchmark/effect.py` prints the units for a reader's own fleet: 1% of the
  distance and one vehicle with its driver freed for a year.
- `vrp-solve --solver auto` picks the method by the size of the day and the
  budget: the exact mode (CP-SAT warm-started from ALNS, the cheapest verified
  plan kept) up to 16 orders with at least 10 s, ALNS above that size, on a
  shorter budget, on a day with rests, reloads, traffic or a shift paid from
  departure to return (rules the CP-SAT model leaves out), or when `--prices`
  asks for the ALNS route pool. The choice and its reason are printed before
  the summary. The decision lives in `mobiroute.vrp.method`, so the HTTP
  service takes the same one; the threshold comes from the exact-vs-ALNS and
  warm-start studies and is written next to the constants.
- `benchmark/plan_ahead.py`: three synthetic plant shifts (140 moves, nine
  vehicles of three types) with moves announced 15, 30, 60 or 120 minutes
  before the load is ready, or all known in the morning, and the smallest
  fleet whose shift plan serves as many moves as the baseline. A move known an
  hour ahead cuts the distance by 17–18% and the empty distance by 30–32%; the
  shift plan, by 23–31% and 46–52%, with six vehicles instead of nine.
  Re-optimising without new information moves the distance by −6% to +3%.
  Table: `docs/benchmarks/plan-ahead.md`.
- `benchmark/effect.py` scales those shifts to a plant fleet in rubles from
  public unit costs (fuel, driver hours, vehicle prices of December 2026);
  `--vehicles` and `--km-per-shift` change the fleet. It is a model, labelled
  as such wherever it is quoted.
- `docs/requirements.md`: 52 requirements of demand-responsive transport
  taken from Chelnok's public pages and the Ministry of Transport's rules,
  each mapped onto the model with a status: set in the model and checked by
  the verifier (27), expressed with existing fields (12), the next step (9),
  a job of a neighbouring system (4).
- Site: the effect ladder on the dispatch section (distance by lead time,
  mean of three shifts with the range), with the fleet and the rouble model.
- Russian versions of the engineering documents: the mathematical
  formulation, architecture, limitations, the Rust kernels, the DARP kernel,
  the benchmark protocol, CONTRIBUTING and SECURITY. Headings keep the
  English anchors, so a link works in both languages; `docs/README.md` lists
  the documents by reader.
- Tests that every relative link and anchor in the Markdown files resolves,
  that each version number has one value wherever it is written, and that the
  program accepts every command the READMEs, the docs and the site print. Six
  of them, on the site and in `docs/reading.md`, left out `--out-dir` and
  stopped with a usage message.
- Site: a 404 page, a sitemap and hreflang links; the canonical address and
  the description follow the chosen language.
- `mobiroute vrp-verify --instance day.json --plan plan.json` checks a plan
  from this engine or from any other system and names the rules it breaks,
  in Russian or English (`--lang`); `--out-dir` also writes `verdict.json`.
  The plan has the shape of the `solution.json` that `vrp-solve` writes:
  vehicle types and orders by id, stops by node index. A route with no
  schedule comes with its certificate in plain words: the stops, the window
  bounds (as `HH:MM` on a day counted in minutes from midnight) and the
  service and drive minutes of each leg on the route's own profile.
  `Solution.from_json` refuses a file that is not a plan and names a code
  (`PLAN_JSON_INVALID`, `PLAN_UNKNOWN_VEHICLE_TYPE:…`,
  `PLAN_UNKNOWN_ORDER:…`) and reads a plan that breaks a rule as it is, for
  the verifier to judge. Exit codes: 0 when the plan keeps every rule and
  serves every mandatory order, 3 when it keeps every rule but leaves a
  mandatory order without a vehicle, 2 when it breaks a rule or the input is
  refused. `examples/transfer.json` with `transfer-plan.json` is the README
  example, and a test checks that the README shows what the command prints.
- `docs/reading.md`: a five-minute reading of the decision, the method chosen
  by size and answer time, the synthetic plant shift (seed 11) and the limits.
  The public job description of KAMAZ Digital's algorithmic programmer role is
  mapped onto files, including the parts that description asks for and this
  repository does not have. The site opens on the same three points.
- `docs/kamaz.md`: what KAMAZ Digital's demand-responsive transport platform
  "Chelnok" does according to its developer's public cases, which of those
  tasks this engine covers, and how a pilot would measure the effect. The
  effect figures quoted are the developer's own; the engine has not run on
  KAMAZ data, so the document claims no saving. `docs/investor.md`: what is
  here, what is missing and what to check before investing time or money;
  market figures carry a source and a date, estimates are marked as such.

### Fixed
- Taking orders out of a route could leave one that breaks the rules, and ALNS
  went on from it: the only place for the driver's break was at the stop taken
  out, or the direct leg of a road matrix takes longer than the way through that
  stop (a crossing, a one-way street). The remainder is now checked exactly in
  those cases (Lemma 6), and a route that fails is taken apart whole.
- The exact model asked for the direct leg between a pickup and its delivery
  even with other stops between them. On a road matrix where the way through
  one of them is quicker, it called a legal day infeasible or a dearer plan
  optimal. It now asks for the quickest way (`exact.quickest_gaps`).
- In traffic the search tested the shift cap at the earliest and the latest
  departure only and turned down routes that keep it when the driver leaves
  between two rush hours. `traffic.first_within` finds the first departure
  within the cap, in Python and in the kernel (Lemma 3a).
- `min_max_lateness` and `min_total_lateness` left out the driver's break and the
  time of day, so the minutes late they quoted for such a route were too few.
  Both now take the best place of the break, and the earliest departure that
  keeps the shift cap in traffic; `LatePlan` says where the break goes.
- A pair of points without a distance in an OSRM or Valhalla answer became a
  leg of zero kilometres. It is an error now, as a missing duration was; a
  server too old to send distances at all is named (`GEO_OSRM_ANSWER:distances`).
- Live dispatcher. A vehicle still loading at the depot counted as under way to
  its first stop, so an order nearer than that stop could not go first, and the
  goods it was loading could not go with another vehicle that was still there.
  Nothing of its plan is settled now until it drives off, and re-optimisation
  may send it back to the idle ones, with its fee saved. On 400 random days the
  dispatcher accepts 2,881 orders by insertion instead of 2,846, and 2,888 with
  ALNS passes instead of 2,848; the 355 days with equal acceptance cost 3.7% and 4.1% less.
- Fleet reduction counted an optional order left out as one that still has to
  fit, so a day with such an order kept a vehicle it did not need. It now waits
  for the orders that must be served, and keeps a plan with fewer vehicles only
  if it is cheaper as the day prices a vehicle.
- On a plan of a few orders every step took out at least four, that is nearly
  all of it, and rebuilt the same plan; the number now starts at one there.
- The code of a dispatch policy that has no break rule was misspelt:
  `REALTIME_ORTOLS_HAS_NO_BREAK_RULE` is now
  `REALTIME_ORTOOLS_HAS_NO_BREAK_RULE`.
- `mobiroute serve` closes a connection with a lingering close: after the
  answer it reads and drops what the client still sends, for up to 2 s and
  1 MiB. A client still sending a refused body (`411` for a chunked body,
  `413` over `--max-body`) used to lose the answer to a reset about once in
  30 requests (97 broken pipes in 3000); now it reads the answer. A test
  sends the body after the answer and expects an orderly close.
- Site audit (`docs/site-audit.md`): the capabilities table now appears and
  fits on phones, SVG text is at least 11 px, accessible names and chart
  labels follow the page language, the live region announces results only,
  wide tables show they scroll, animations pause off screen, in-page links
  land at the section even past sections not yet laid out, touch icons, a
  CSP, print styles and keyboard access to the price map.
- The certificate figure in the README no longer draws its arrow through the
  label of a node.
- `vrp-solve --solver auto` sent a small day with driver rests, reload stops,
  time-of-day traffic or a shift paid from departure to return to the exact
  mode, which refuses those rules (`EXACT_REST_RULES_UNSUPPORTED`). Such a
  day now goes to ALNS, and the printed reason names the rule.
- The exact mode lived in two copies (the CLI and the comparison); it is one
  function now, `mobiroute.vrp.exact.solve_exact_mode`, which also refuses a
  day the CP-SAT model does not take before the ALNS start instead of after.
- A `DRIVING` certificate could report a deficit of zero or less. When no
  rest position leaves both stints within the limit because the legs step
  over the admissible band (200, 200 and 140 minutes with a 270-minute
  limit), the deficit was the longest leg minus the limit, −70 minutes here.
  It is now the longer stint of the best cut minus the limit, 70 minutes,
  which is positive by construction. Given the route's vehicle type,
  `describe()` reads a depot window with the shift that bounds it, as
  `route_arcs` does.
- Inputs that slipped past the checks or ended in a traceback are refused with
  a code: times so large that the Bellman–Ford sums overflowed to −inf, so
  that an impossible plan came out feasible (`VRP_MATRIX_VALUE`,
  `VRP_NODE_WINDOW_INVALID`); a split break whose counter-resetting part is
  the shorter one (`VRP_BREAK_SPLIT_INVALID`); a fractional fleet in the
  Solomon, Li & Lim and VRPLIB readers and a missing VRPLIB demand; a
  misspelt key in geo or JSON input (`GEO_UNKNOWN_FIELD`,
  `VRP_JSON_UNKNOWN_FIELD`), which loaded the day without the rule it named;
  a string where a list belongs (`"banned_types": "van"` banned the letters
  v, a and n); NaN or infinite speeds, radii and vehicle attributes, with
  which a weight limit or a zone silently matched nothing. A vehicle type with
  trips and nothing to carry no longer fails its own model check.
- Exact model (`solve_exact`): a window narrower than one grid step, lying
  between two grid points, was clamped to the grid point of its opening, so
  the model could visit the node outside its window; on that grid the unit now
  cannot serve the node. A day whose depot never closes had its horizon at
  the latest finite bound, and a route coming back later read as infeasible;
  `open_day_horizon` bounds the return by window openings, services and the
  longest legs. A delivery with no service and no leg after its pickup could
  be taken first at the same minute; a pair now keeps one grid step. A shift
  cap that even an idle unit breaks (the end depot opens too late) made the
  whole model infeasible; it now binds only a used unit.
- OR-Tools baseline: demands were rounded to the nearest unit while
  capacities were rounded down (1.005 at scale 100 gave 100), so an accepted
  load could overfill in real numbers; demands now round up. The baseline
  shares the open-day horizon, and its shift cap binds only a used vehicle
  when even staying home would break it. The run status is named by the
  installed OR-Tools: a table copied from an older version read a
  time-limited run that had found a plan as `FAIL`.
- ALNS: the local-search polish ranks moves by arc cost and could give back
  part of the gain; a polished plan is now kept only when it is not worse. A
  seed outside 0..2⁶⁴−1 raises `ALNS_SEED_INVALID`, where the Rust kernel
  refused it and the Python reference masked it to 64 bits; the CLI checks
  `--seed` before it starts.
- Local search counts the loading time at the start depot before the first
  leg, as `RouteState` and the verifier do, and stays off when time is paid
  as duty time, where a shorter route can wait longer and cost more.
- Regret repair, in Python and in the Rust kernel: an order with fewer
  routes than the regret level counted each missing one at 10¹⁵, so among
  orders with a single route left the cheapest went first, optional or not.
  With one van that carries one order at a time, an optional order took the
  van and both must-serve orders stayed out (2·10⁹ + 50 instead of
  10⁹ + 560), and ALNS never left that plan. Leaving an optional order out is
  now one more option at its penalty; a must-serve order keeps the old value,
  so days where every order must be served are repaired exactly as before.
- Insertion, in Python and in the Rust kernel: the first order on an unused
  vehicle pays the whole route. The start-to-end leg that every candidate
  subtracts was not added back, so opening a vehicle whose start and end
  depots differ looked cheaper by that leg.
- Live dispatcher. A vehicle still at its depot gets the depot's loading time
  before its first leg, as in the static model, and its shift cap runs from
  the start of that service. The load on board counts the collections already
  made, which ride to the end depot, and the depot deliveries loaded at the
  start. A depot delivery goes only to a vehicle that has not driven off: its
  goods wait at the depot and live dispatch has no reload stops, and the
  refusal says so. Every re-optimisation proposal, with or without a rest
  rule, is timed on the original day and kept only when the verifier accepts
  the whole day and its cost falls; the reported gain is that fall. Without a
  rest rule the snapshot's own saving used to be applied and reported, though
  the snapshot prices an emptied route at nothing while the vehicle still
  drives home. A vehicle whose shift is over and that has nothing left to do
  leaves the snapshot, as do idle vehicles that could no longer leave the
  depot.
- Prices: a must-serve order left out of the plan (penalty 10⁹) widened the
  tolerance of `Prices.tight` and of the optimal face by 100 money units;
  such penalties now stay out of that scale (`Prices.left_out`). The rent is
  described as what it is: −v_k of the dual returned, an upper bound on the
  fall of the LP value per extra unit, and the exact rate only when the
  optimal dual is unique. The report's label says so.
- `benchmark/mutation_smoke.py` counted a mutant whose pattern had gone from
  the source as killed, so a refactor could keep "12 of 12" without
  running a test; such a mutant is now reported and fails the run. Files
  get their own text back instead of a `git checkout`, which also threw
  away uncommitted edits.

### Changed
- The checks on GitHub do less work. The tests run in as many processes as the
  runner has cores and count coverage through `sys.monitoring`, which measures a
  line once; `cargo-audit` comes as the release build of the project, pinned by
  its sha256, instead of three minutes of compiling it for a check of seconds.
  The slides give a round number of tests ("1100+"), so a new test no longer
  makes the presentation wrong.
- README: «Ограничения» and «Limitations» are now «Область применения» and
  «Scope», with the roadmap in `docs/comparison.md` linked. The slides, the
  site and both READMEs lead with what the engine does and name the rest as
  scope or roadmap; on the site the list under the reproducibility section is
  «Как читать цифры» / «How to read the figures».
- `docs/reading.md`, `docs/requirements.md` and `docs/industrial-transport.md`
  name what is not in the model yet as the next step: the requirement status
  «нет» is now «следующий шаг», every such row names its first step, and the
  reading guide points to «Область применения» for what the model covers
  today and what the roadmap adds.
- Slides: a short Russian preposition or particle, the English article, a
  number and its unit, «12 of 18» and «15 + 30» no longer split at a line
  end; the cover title fits two lines in both languages; the benchmark cards
  show the result first and the gap under it in smaller type; the glossary
  defines the LP bound in plain Russian.
- `docs/kamaz.md` after an open-source review: the rouble effect is called
  the model's value of early order information, with units for any fleet and
  no comparison to NefAZ's fleet (its 150 units include cranes and forklifts);
  fines and working-time violations apply to shifts on public roads, in-plant
  transport follows the plant's own rule; the model's one rest per route is
  named as stricter than the norm; the two-week stage is a retrospective, and
  the fleet effect is measured by alternating shifts or days rather than by
  workshops; the vendor's case figures carry their caveats (baseline taken
  during the rollout, no control group), the staff buses are a contractor's
  (not shift-work buses), the 2026 status of «По пути» comes from city data;
  Order No. 160 is quoted point by point; the e-waybill note covers one legal
  entity against subsidiaries; Yandex Routing is given at both tariffs.
- `docs/industrial-transport.md` and `docs/requirements.md`: «Челнок Карго»,
  staff buses run by a contractor, and the rest rule worded as in point 11 of
  Order No. 160 (a rest of at least 45 min no later than 4 h 30 min of
  driving).
- `docs/kamaz.md` rewritten around the effect: the ladder from the
  plan-ahead benchmark, the rouble model with its sources, what the platform
  team gets (each item a command), OR-Tools in the configuration of KAMAZ
  Digital's public Habr article against ALNS at equal time, a two-week pilot,
  and company facts brought up to date (ownership 99.83%, chief executive
  since 23.10.2026, revenue 2021–2024, nine-month 2026 results of KAMAZ).
- `docs/reading.md`: the vacancy was published on hh.ru on 10.11.2026 (the
  20.10 date was the record's creation on h.careers); the mapping table now
  points at `--solver auto`, `vrp-compare`, `vrp-import`, `mobiroute serve`
  and the requirements map.
- `vrp-solve` prints its summary in the language of `--lang`, Russian by
  default, as `vrp-verify` does: the verdict, the method, the empty
  kilometres and mileage utilisation, and the mandatory orders left out.
- Formulas are written in the forms GitHub renders: `` $`…`$ `` inline, and
  display formulas in blocks fenced as ```` ```math ````.
- Docs: the rest rule in the formulation says that the model allows one rest
  per route while the regulations allow more, so a legal route that needs two
  rests is rejected here; the shift-cap lemma starts at the later of the
  depot opening and the shift start; set partitioning keeps $`y_r`$ for orders
  with their own penalty. `docs/limitations.md` adds the one-rest limit, what
  operating time charges, how far a rent can be from the saving of one more
  unit, and what the dispatcher's closing check shows and does not show.
- Site. The first screen states the decision and four numbers. Navigation,
  the play button and the copy buttons sit on a translucent layer; only
  floating controls get it, and it turns solid under
  `prefers-reduced-transparency`, without `backdrop-filter`, with more
  contrast and in forced colours. The benchmark strip uses one hue from light
  to dark, and the fleet map is split into small multiples, one panel per
  vehicle class on a shared scale. A figure of the
  architecture replaces the five-step list: the solvers on one side, the
  verifier on the other, and only vehicle types and stop orders crossing
  between them. In the lab an infeasible plan shows its certificate as a
  waterfall: each condition of the negative cycle adds or takes away minutes,
  merged legs count as one step, and the outlined sum bar is the shortfall;
  the map labels only the stops whose windows or ride limit are in the cycle.
  The Russian page has a Russian timeline of time windows. New social card.
- Rust kernel 0.8.0: `VrpKernel` takes the cost of leaving each order out, and
  the cheapest assignment of vehicles to routes (`min_cost_assignment`) moved
  into the kernel. The bridges check 0.8 (`KERNEL_ABI`, `NATIVE_ABI`), so an
  older build is ignored rather than misread. A freight day of 120 orders and
  eight vehicle types runs 8.5 times faster than the Python reference instead
  of 5.4, with rush hours 12 times instead of 6.5.
- Recomputed with the new search: every table made of synthetic days, the live
  dispatcher, the comparison with OR-Tools at equal time, the warm start, the
  set-partitioning study, the profile and the speed table, with the site, the
  figures and the slides. The 130 public instances keep their plans. Where an
  order may be refused, ALNS now finds the proven optimum on all 90 small days
  instead of 87. Against OR-Tools it is still better on 12 instances of 18 and
  worse on none, and the freight days are 14–15% cheaper (14–17% before). Those
  runs end by the clock, and this machine is slower than the one of the old
  table: OR-Tools itself comes out 0.5–2.4% dearer on the synthetic days. At
  equal time on one machine, over five seeds, the new search is 2.5% cheaper
  than the old one on the 60-order day, 0.6% dearer on the 120-order day, and
  serves 131 orders of the plant day in five runs of five instead of three.
  95% of the dispatcher's answers now take up to 0.4 ms; it was 0.3.

## 0.7.1 — 2026-11-15

### Changed
- Live re-optimisation starts the driving counter at the time already driven
  (Lemma 1c). The snapshot vehicle carries `prior_driving` and, once the
  final break is behind the driver, `break_taken`, so ALNS does not propose a
  suffix that only a fresh driver could drive. A first part already taken
  leaves a single remaining break of the second part's length. The original
  day is still verified, and a proposal replaces the plan only when that cost
  falls. The Rust kernel has no argument for the offset, so such a snapshot
  is repaired by the Python reference.

## 0.7.0 — 2026-11-15

### Added
- Drivers' breaks in the live dispatcher. With a break rule on the vehicle
  types (`vrp-dispatch --rests` sets the one of Ministry of Transport Order
  No. 160: 45 minutes after 4.5 hours of driving, or 15 + 30), every answer
  to an order also places the break in the part of the route not yet driven.
  The count carries the driving already done and a first 15-minute part
  already taken. A whole break goes where both stints stay within the limit;
  a split one books its first part into a planned wait of at least 15
  minutes, set in advance as on a route sheet. A break once begun is never
  moved. An order that leaves the break no legal place is refused, and the
  reason says so. `dispatch.json` lists every break, and the report counts
  them. On the seed-5 plant day the dispatcher plans 3 breaks and accepts 119
  orders against 120 without the rule; every route passes the verifier. The
  ALNS pass sees only the open stops and would count that driving as zero, so
  a proposal is kept only when every new suffix still has a legal break
  (Lemma 1c), the verifier accepts the day and the verified cost falls. A
  break already begun is not an open gap. OR-Tools has no break variable
  (`REALTIME_ORTOLS_HAS_NO_BREAK_RULE`).
- The dispatcher's report counts the orders no vehicle type can carry
  (`uncarriable`) and gives acceptance against the rest
  (`acceptance_of_carriable`); `vrp-dispatch` prints both. On the seed-5
  plant day 5 of 140 moves need the covered van but exceed its 4 pallets or
  1500 kg, so 85.7% of all orders is 88.9% of those the fleet can carry.
- Exact re-sequencing of short routes in ALNS (`vrp.reseat`). On every new
  best plan each left-out order is tried in every route of an allowed type
  with at most 9 stops after the insertion: a depth-first search over the
  orders of the stops that keep each pickup before its delivery, pruned by
  windows, capacity and the cost already spent, with every complete order
  checked by `route_exact` (ride limits, shift cap, breaks). It reaches what
  one destroy-and-repair step cannot: the new pair goes in and a stop already
  on the route moves. On the 20 instances of the warm-start study ALNS now
  reaches the best plan on 17 instead of 16, worst gap 0.9% instead of
  16.02%; seed 2004 ends at the value CP-SAT proves. The step never acts on
  the 130 public instances with the published budgets (checked run by run),
  so their tables stand.
- Site: the dispatch replay switches to the same day under Order No. 160. A
  yellow ring marks a driver on a break, breaks appear in the feed, and the
  policy table has the row with the rule.

### Fixed
- The dispatcher counted the service time at a vehicle's current stop twice
  when it worked out when the vehicle could leave, and refused orders it
  could serve. The seed-5 plant day now accepts 120 orders instead of 118,
  seed 11 134 instead of 131. More orders go to vehicles that still have
  stops ahead (62 instead of 53 on seed 5), so the mean time to pickup rises
  from 16.2 to 20.2 minutes, inside the 40-minute window. A test pins the
  case.

### Changed
- The dispatch table has columns for acceptance of carriable orders and for
  breaks, and the plant day under Order No. 160. One untimed day runs before
  the timed ones: the first run in a fresh process paid for first-call setup.
- Recomputed: the dispatch table, the warm-start study and the exact-vs-ALNS
  study (the same values, new timings) and the site data. The rules study
  came out identical.

## 0.6.2 — 2026-11-15

### Fixed
- Three documents still described 0.5: time-dependent travel and split breaks
  "only on the Python reference". The Rust kernel has run both since 0.6, with
  the same plans. The profiling note, the rules table, the comparison and the
  cargo roadmap now say what the code does, and what is actually still in
  Python (vehicle-type assignment, route merges, the live dispatcher).
- The README and the site said 695 tests. The fast suite collects 717.
- The plant-day mileage figure was rounded to 79%; the measured value is 78.5%.
  The paragraph names seed 11, so it is not read as the seed-5 dispatch table.
- The site's "order, vehicle, driver" row now says where the driver lives:
  the passenger kernel checks the seated driver's qualification, the freight
  model checks vehicle skills and the driving-time rule.
- The Pages workflow pinned its three actions by commit, as the other
  workflows already do.
- `vrp-solve` exited 0 when every served route was legal, even if a
  mandatory order was left out. The exit is 0 only when the verdict is
  feasible and complete, and the summary says `INCOMPLETE`.
- A fleet `count` of `2.7` or `true` in JSON or a geo file was truncated by
  `int()`. Both readers refuse it with `VRP_COUNT_INVALID`. The same holds
  for every other whole number in the JSON format (node ids, depots, reload
  stops, `max_trips`, pickup and delivery nodes) and for the geo `trips.max`:
  `2.7`, `true`, `"6"` and `2.0` are refused instead of becoming 2, 1, 6
  and 2. `trips.max` of 0 is `VRP_TRIPS_INVALID`.
- A large fleet grew the instance with its size: `trips` added
  `count * (max_trips - 1)` reload stops and every matrix grew with their
  square (20,000 vans with three trips asked for 40,000 stops), and the live
  dispatcher built one vehicle per unit. Both now stop at the number of
  orders, which no plan exceeds; the OR-Tools baseline already did.
- Without the Rust build, `mobiroute solve` with `fifo`, `greedy`, `beam`,
  `alns` or `rhc` and `mobiroute demo` ended in a Python traceback. The CLI
  prints one line with the build command and exits 2; the message names the
  heuristics that need the build and the two (`nearest`, `cpsat`) that do
  not. The README said the kernel was optional for the whole package; it is
  optional for the freight engine only.
- `docs/industrial-transport.md` explains the two orders of the seed-11
  plant day that both plans leave out: no vehicle type can carry them (the
  covered van holds 4 pallets and 1500 kg). The morning plan serves all 138
  feasible orders; a test pins the two ids.
- The geo format example showed driver rests and a speed profile in one
  file. That combination is refused; the example no longer contains it.

### Changed
- `vrp-solve` exit statuses: 0, the plan is verified and complete; 2, the
  input was refused or the plan breaks a rule; 3 (new), the plan is verified
  and written but mandatory orders have no vehicle. The CLI lists those
  orders and names the ones no vehicle type can carry, and `--help` states
  the three statuses.
- The fleet, route-sheet and price scripts load when their section comes
  near. The first screen fetches the page script and the verifier it replays.

## 0.6.1 — 2026-11-15

### Added
- Warm start and deterministic runs for the exact CP-SAT model, taken from
  the SynAPS scheduling core. `solve_exact(..., hint=plan)` starts the
  search from a known plan; `deterministic=True` stops on CP-SAT's
  deterministic time instead of the wall clock and runs the workers as one
  interleaved search, so the same input gives the same plan on any machine
  and under any load. The batch size of that search is set explicitly: with
  the default, OR-Tools 9.15 returned another plan on 2 of 8 identical runs.
- `vrp-solve --solver exact` starts CP-SAT from an ALNS plan, adds a cold
  run when the warm one proves nothing, and keeps the cheapest verified plan.
  `docs/benchmarks/warm-start.md` measures it on 20 instances of 14 orders,
  where ALNS alone stops short of the best plan on 4 (by up to 16%): the warm
  run is never worse than ALNS, and the two runs together reach the best
  plan on all 20, every run repeatable.
- `benchmark/instances/NOTICE.md`: authors, source and licence of every
  vendored benchmark set (MIT, Apache-2.0 with its full text, CC BY 4.0),
  which the MIT licence of this repository does not cover. Legal notes in
  both READMEs and in the site footer: an independent project built from
  public sources, no affiliation with the companies the documents mention,
  legal rules described as model constraints and not legal advice; the site
  sets no cookies and loads no third-party services.
- Supply-chain checks, as in the other SynAPS repositories: CodeQL for
  Python, JavaScript and Rust, OpenSSF Scorecard, a gitleaks scan of the whole history, and every third-party
  action pinned by SHA.
- `tests/test_claims.py`: published texts may not promise more than the
  evidence shows, the instance count on the site is recounted from the
  vendored files, the verifier may import nothing from the search (checked
  on the import graph), and no package in the dependency tree, runtime or
  development, is under GPL or AGPL.

### Fixed
- A JSON instance file with a missing or malformed field raised `KeyError`,
  `TypeError` or `OverflowError` from inside the loader; one mutated field in
  three escaped that way. Both loaders (`mobiroute.vrp.io` and the geo
  format) now end every broken file in a `ValueError` with a code
  (`VRP_JSON_FIELD_MISSING:<name>`, `VRP_JSON_FIELD_INVALID:<detail>`), and
  node references, optional numbers and skill lists are type-checked: a bare
  string is no longer split into one-letter skills.

### Changed
- Drivers' working time is cited by Order of the Ministry of Transport of
  Russia No. 160 of 14.04.2026, in force from 1 September 2026 in place of
  Order No. 424 (the limits the engine plans with are the same).
  `docs/trucking-ru.md` is rewritten for a lawyer, a labour-law specialist
  and a logistician: working time and rest point by point, trip documents
  (waybill, electronic transport documents, medical and technical checks),
  road rules and the warehouse side, each with its status in the model.

## 0.6.0 — 2026-11-15

### Fixed
Found by trying to break the engine (`tests/test_vrp_robustness.py`):
- The model accepted `NaN` and infinity, which JSON readers parse: a `NaN`
  service time gave a plan the verifier passed with a cost of `nan`, an
  infinite one made every schedule look feasible. Amounts are now finite and
  not negative, clock times finite, and `+inf` remains only where it means
  "no limit".
- The verifier raised `IndexError` on a plan with an unknown vehicle type, a
  node that does not exist or an unknown request index, and priced a route
  with type `-1` as the last type. These are now violations; the cost covers
  the well-formed routes only. Hypothesis feeds it arbitrary plans.
- With a rest rule the reported shortest shift was that of the first
  admissible rest place, up to 45 minutes longer than the best place when a
  later gap hides the rest in waiting time. Duty-time prices, route sheets and
  the verdict used it. Every place (and pair of places for a split break) is
  now timed and the shortest kept (Lemma 1b of the formulation).
- The exact CP-SAT model and the OR-Tools baseline priced operating time on
  instances that pay the whole shift (`time_cost = "duty"`); both refuse such
  instances now instead of reporting a result for another objective.
- OR-Tools gave every order the must-serve penalty, on both nodes of a pair,
  and drove out to orders cheaper to refuse; the live re-solve policy could
  not tell the new order from old promises. An optional order costs its own
  penalty, once. The re-solve row of `docs/benchmarks/realtime-dispatch.md`
  is rerun: 81.4% of orders accepted (86.4% before), 4.6% cheaper than
  insertion with ALNS passes, 7 minutes later to the pickup.
- An OSRM table request carried every point of the day in its URL (about
  22 kB for a thousand stops); each block request carries its own points.

### Added
- Fleet indicators (`mobiroute.vrp.kpi`): loaded and empty kilometres, the
  mileage utilisation coefficient beta, the dynamic load utilisation gamma
  over loaded kilometres per load dimension, load-kilometres and time on
  duty split into driving, service, rest and waiting. `vrp-solve` writes
  `kpi.md` and a `kpi` block in `verdict.json`; route sheets name each
  vehicle's empty kilometres; the dispatcher's report adds empty running.
- `docs/industrial-transport.md`: in-plant and inter-plant transport,
  line feeding, staff shuttles; what the model covers and what it does not,
  with a live-versus-static comparison on the plant day.
- `vrp-dispatch --orders`; `vrp-solve --time-limit` without `--iterations`
  now runs for the whole budget instead of stopping at 5000 iterations.

### Changed
- The Rust kernel covers time-dependent travel and split breaks, which fell
  back to Python before: 6.5x and 5.5x faster per iteration on the measured
  days, the same plans bit for bit (`docs/benchmarks/vrp-speed.md`).
- The kernel unwinds on panic, so a bug fails one call with a Python
  exception instead of aborting the host process; the Bellman-Ford loop moved
  into its own frame to keep the DARP case as fast as before (faster, in
  fact: 2.45 against 2.63 ms an iteration on a4-48).
- Site: each data file is fetched once and a section loads when it comes
  near; off-screen sections skip layout. On a phone profile: 8 requests
  instead of 16, 200 instead of 331 kB at start, main-thread work down about
  40%, largest contentful paint 0.93 -> 0.81 s.
- Package and kernel 0.6.0; the kernel ABI check moves with them.

## 0.5.0 — 2026-11-14

### Added
- Prices from LP duality (`mobiroute.vrp.prices`, `vrp-solve --prices`): the
  dual of the set-partitioning relaxation over the ALNS route pool prices
  every order and puts a rent on every vehicle type that ran out. The pool is
  enlarged by the plan's routes with one order taken out and on every other
  type that can run them, so an LP-optimal plan prices an order at no less
  than the saving of dropping it (Lemma 5); among the many optimal duals of
  the degenerate LP the one closest to those savings is returned by a second
  LP over the optimal face. `prices.json`, `prices.md` (RU, EN); on the site,
  a map of the Chelny day with orders sized by price and each rent next to
  the day solved again with one more vehicle.
- Orders that may be refused: an order with a finite `penalty` is left out
  when serving it costs more than refusing it, one order at a time and then
  whole routes of optional orders. Before, the repair served whatever fit:
  on 90 small instances with cheap refusals ALNS matched the CP-SAT optimum
  on 16 and cost twice the optimum on average; now it matches on 87, mean gap
  0.3% (`docs/benchmarks/exact-vs-alns.md`, second table).
- `benchmark/profile_vrp.py`: a `cProfile` ranking by own time of one ALNS run
  on the Python reference and on the Rust kernel
  (`docs/benchmarks/vrp-profile.md`), the table every optimisation in
  `docs/native-acceleration.md` started from.
- Split driver break 15 + 30 min (EU Regulation 561/2006 art. 7, Order
  No. 424): the second part where a whole break could go, the first in an
  earlier gap (Lemma 1a); exact in the verifier and the search check; route
  sheets show both parts and only the second resets the driving counter.
- `time_cost = "duty"`: the hourly rate pays the whole shift, waiting
  included (the shortest feasible duration), in the objective, the vehicle
  type choice, set partitioning and route sheets.
- Truck access zones (polygon or circle) with limits on gross weight, axle
  load and height and banned vehicle types, as road signs 3.4 and
  3.11–3.13 set them; truck-aware matrices from Valhalla
  (`vrp-solve --valhalla URL`).
- VRPLIB reader (CVRP, VRPTW; exact, DIMACS and CVRPLIB rounding) and the
  1000-customer Gehring–Homberger and Uchoa X instances with best-known
  solutions.
- `benchmark/solvers_study.py`: ALNS, PyVRP 0.14, VROOM 1.15 and jsprit 2.0
  on the same instances at equal time, one thread, every plan re-checked by
  the verifier (`docs/benchmarks/solvers.md`). Solomon, vehicles first, 10 s:
  ALNS at the best-known vehicle count on 56 of 56 (PyVRP 50, VROOM 32,
  jsprit 30). 1000 customers, distance only, 60 s: PyVRP leads at +1.2% to
  the best known, ALNS is second at +2.9%, VROOM +15%, jsprit +21%. The
  harness took `SHA256SUMS.txt` for an instance and crashed after its last
  run; it now skips the checksum file.
- `docs/trucking-ru.md`: Russian freight rules and practice mapped onto the
  model.
- Input in coordinates (`mobiroute.vrp.geo`, format `mobiroute.vrp.geo.v1`):
  depots with opening hours, orders with `"HH:MM"` windows, pickups at a
  supplier or loads at the depot, collections, demand vectors, skills,
  vehicle types with shifts, prices per km and per hour, rest rules and
  trips, rush-hour profiles. Road matrices offline (great circle times a
  detour factor) or from the OSRM `table` service in blocks of 100 points;
  every malformed document ends in a code (`GEO_FIELD_MISSING:capacity`,
  `GEO_UNKNOWN_DEPOT:van`, `GEO_OSRM_NO_ROUTE:i->j`), never a traceback.
- Route sheets (`mobiroute.vrp.sheets`): one per vehicle with arrival, start
  and end of work, load per dimension and trip, reloads and the driver's
  rest; CSV for an ERP, Markdown in Russian or English and an SVG Gantt
  chart of the day. `vrp-solve --geo FILE [--osrm URL] --sheets [--lang en]`.
  The Russian output says "маршрутный лист" (a trip plan), not "путевой лист":
  the statutory waybill has required details the engine does not produce.
- A driving-time check on every route sheet, as an inspector reads it: the
  longest drive between breaks, driving in the shift and the shift length
  against their limits; a Hypothesis property holds every sheet of random
  feasible routes to them.
- Depot loading time before the first departure (`load_min`), counted in
  the shift and the windows; the loading order of each trip at the depot,
  last drop first; decimal commas in Russian sheets.
- `docs/comparison.md`: OR-Tools, VROOM, jsprit, PyVRP, Timefold and Yandex
  Routing checked against their documentation, the measured head-to-head
  with OR-Tools (better on 12 of 18 instances, worse on none), and the
  research behind the engine with what is taken and what is next.
- The driver's schedule (`schedule.compact_schedule`): the latest departure
  that still returns earliest, a shortest-duration schedule (Lemma 4 in the
  formulation, two Hypothesis properties).
- `examples/chelny-day.geo.json`, a synthetic day in Naberezhnye Chelny, and
  its generator.
- Site: a route-sheets section with the day's map, a Gantt chart of every
  vehicle, the sheet and load profile of the selected one, and a shift-start
  slider that plots the shift length $`D(t_0) = \max(E - t_0, c)`$ of Lemma 4;
  a comparison section; view transitions on theme and language switches,
  anchors clear of the sticky bar, balanced headings, and styles for
  increased contrast and forced colours.
- README (RU, EN): quick start, the model, the algorithms, measured results
  with links to their tables, a map of the code and the key formulas.
- Driver rests (`BreakRule`, 4.5 h of driving / 45 min by default, daily
  driving within twice the limit): the rest's place is chosen per route; a
  fixed place keeps the schedule a system of difference constraints, so the
  verifier still returns certificates (`TRAVEL+REST`, `DRIVING`).
- Multi-trip days: reload stops inside a route (`add_reload_stops`),
  capacity per trip, windows, shift cap and rests per day; trips are chained
  by the merge operator, which can move a hired vehicle's route onto an own
  vehicle's second trip.
- Time-dependent travel (`SpeedProfile`, Ichoua-Gendreau-Potvin model,
  FIFO): exact window tests with the arrival function and its inverse, exact
  shortest duration in the verifier, a sound shift-cap test in the search.
- Merge operator: two routes onto one vehicle, possibly of another type.
  Both instances ALNS missed in the CP-SAT study are now solved optimally.
- Local search for VRPTW (relocate, swap, 2-opt*, 2-opt) with time-window
  segment concatenation on granular neighbourhoods, on every new best plan.
- Set partitioning over the route pool (CP-SAT, SCIP, HiGHS, CBC), optional.
  CP-SAT runs with `linearization_level = 2`: on one worker it then proves a
  Solomon pool optimum in 0.13 s instead of not at all in 10 s.
- Studies: `rules_study.py` (rests, trips, rush hours), `seed_study.py`
  (five seeds on Solomon R2/RC2 with a Wilcoxon signed-rank test),
  `setpart_study.py` (solver choice for set partitioning).
- `dc_day` generator: store deliveries from a DC in two waves.
- Property-based tests (Hypothesis) hold the search's checks to the verifier.

### Performance
- Profiled on a 1000-customer instance (X-n1001-k43, 60 s, one thread):
  8,577 → 24,748 iterations a minute, gap to the best known 5.75% → 3.4%.
  A granular mode from 400 requests (worst removal from the arcs around a
  stop, local search from the changed routes only); a memoized objective;
  Shaw removal and served-request lookup without full scans; in Rust,
  regret-k by linear selection of the k smallest costs and insertion bounds
  without a vector per evaluation. Rust and Python stay bit-identical, and
  instances under 400 requests keep their published trajectories.

### Fixed
- A multi-trip day lost its rush hours: `add_reload_stops` rebuilt every
  road profile without its speed profile, so a geo file with both `trips`
  and `traffic` was planned and verified on free-flow times. The profile is
  now kept, with a regression test through the verifier.
- The OR-Tools baseline fed Routing its matrices through Python callbacks. The
  search spent its wall-clock budget in the interpreter, which handicapped
  the baseline of every equal-time comparison (and made one test fail under
  the coverage tracer, as CI runs it). Matrices are now registered on the
  C++ side; the baseline reaches the C101 optimum in half the time, and the
  comparison tables are rerun: ALNS is better on 12 of 18 instances and equal
  on 6 (was 15 and 3 against the slow baseline), and OR-Tools no longer drops
  an order of Cordeau a2-16.
- Route sheets put the driver's rest before the drive of its gap even where
  Lemma 1 admits it only after the drive, on arrival at the next stop; such
  sheets showed a stint over the limit (the verifier's schedule was right).

### Security
- CSV cells that start like a spreadsheet formula are quoted (OWASP CSV
  injection); Markdown cells escape `|`, line breaks and HTML; the site
  escapes data it writes as HTML; `--osrm` accepts only http(s) URLs.

### Changed
- Kernel and ABI 0.5: rests and reload stops in Rust, bit-identical to the
  Python reference; a kernel of another version is ignored, not trusted.
- CLI input errors go to stderr (still one line, exit status 2).
- `mobiroute.vrp` exports `geo`, `route_sheets`, `sheets_csv` and
  `sheets_markdown`; CI lints the examples and smoke-tests a geo day.
- The OR-Tools baseline, the exact model and the dispatcher refuse instances
  with rests, reload stops or speed profiles with an explicit error.
- One name for one thing: the paratransit kernel's feasibility check is the
  verifier, as in `mobiroute.vrp`. Benchmark evidence fields
  `notary_feasible` and `notary_violations` are now `verifier_feasible` and
  `verifier_violations`; the gap blocker `ALGEBRA_NOT_COMPARABLE` is
  `MODEL_NOT_COMPARABLE`; `vrp.ortools_lane` is `vrp.ortools_baseline`, and
  its error codes start with `ORTOOLS_`. Test modules got descriptive names.
- The live-dispatch table reports the 95th percentile of decision time next
  to the mean and the maximum (a single maximum can be a runtime pause).

### Results
- ALNS reaches the CP-SAT optimum on 40 of 40 random instances (was 38).
- Solomon: all 56 instances at the best-known vehicle count (was 54); worst
  gap 7.0% (was 11.4%, RC202 now 6.1%).
- Rest rule: plans made without it leave 4-6 routes a day with no room for
  a rest; compliant plans cost 2.0-5.5% more.
- Two trips per vehicle cover a 60-store, two-wave day with 12-15
  vehicles; one trip leaves 5-8 stores unserved with 21.
- Rush hours: free-flow plans fail on 8-13 routes a day; traffic-aware
  plans hold at 0-11% more.

## 0.4.0 — 2026-11-13

### Added
- `mobiroute.vrp`, a rich VRP engine for heterogeneous fleets: capacity vectors
  (kg, m³, pallets), fixed and variable costs, own and hired units, skills,
  travel profiles per vehicle type, shift caps; pickup-and-delivery pairs,
  depot deliveries and collections, ride limits.
- Constant-time insertion tests from forward/backward slack and a closed-form
  shortest route duration; ride limits checked exactly with Bellman-Ford on
  the cheapest candidates. Tested against brute force judged by the verifier.
- ALNS with random, worst, related, string (SISR) and route removal, regret
  repair with noise, adaptive weights, simulated annealing, and guided
  ejection search to eliminate vehicles.
- `VrpKernel` in Rust: regret repair, insertion tests, exact route timing and
  the ejection step. Bit-identical to the Python reference, including whole
  ALNS trajectories (`tests/test_vrp_native.py`).
- Exact CP-SAT model of the full model (one circuit per vehicle unit) and a
  study of ALNS against its proven optima (38 of 40 matched).
- Vehicle types of finished routes are re-chosen exactly as a transportation
  problem (min-cost flow by successive shortest paths): insertion alone never
  opens a type whose fee is paid up front, which cost up to 19.6%.
- OR-Tools Routing baseline (PARALLEL_CHEAPEST_INSERTION + GUIDED_LOCAL_SEARCH) on
  the same model and verifier, and an equal-time comparison. The routing model
  holds only depots and order nodes: Routing treats every node it knows as a
  mandatory visit, which made live snapshots unsolvable.
- Minimal-lateness schedules: bisection on Bellman-Ford and an LP on GLOP.
- Live dispatch simulator: freeze what is driven, insert each order on
  arrival, re-optimise the live state written as a static instance; KPIs and
  an OR-Tools re-solve-per-order policy for comparison.
- Generators for a city freight day, an in-plant transport shift and an
  on-demand shuttle; SVG route maps; CLI `vrp-solve` and `vrp-dispatch`.
- Vendored benchmarks with SHA-256 sums and reference tables: 56 Solomon,
  Li & Lim LC101, 25 Sartori-Buriol (real road times), all 48 Cordeau.
- Benchmark runners writing `docs/benchmarks/*.md`.
- Site: mixed-fleet explorer, live dispatch replay, benchmark heat strip,
  OR-Tools and Rust comparisons; earlier: animated a2-16 replay, before/after
  of the scheduling fix, solver race and an in-browser route verifier.

### Changed
- Documentation rewritten around the engine; the notes on the paratransit
  kernel merged into `docs/darp-kernel.md`.
- The solver lab reports how many requests each plan serves. OR-Tools leaves
  one a2-16 request out in 10 s; such a plan is cheaper than the optimum and
  is now labelled incomplete instead of "not verified".
- Site counters follow the measured data, a social preview card is published,
  and the meta descriptions match the engine.
- CI type-checks the benchmark scripts with `mypy --strict` and checks Rust
  formatting.
- Native crate and ABI 0.4.

## 0.3.0 — 2026-11-13

### Fixed
- Appointment pickups wait for the tightened window floor
  `max(earliest, alight − min(max_ride, detour cap) − curb)` in the Rust kernel,
  the Python oracle, the route simulator and the verifier. Before, every simulator
  scheduled pickups as early as possible: Cordeau a2-16 lost 7 of 16 requests
  (each refused even alone). Now greedy, beam, ALNS and RHC serve 16 of 16 and
  the tiny CP-SAT plan verifies as OPTIMAL.
- The verifier refuses pickup dwell beyond the curb wait (`UNEXPLAINED_DWELL`):
  a passenger held onboard at the curb no longer escapes the ride clock and quota.
- `nearest` and `beam` respect the passenger-day quota (they published plans the
  verifier rejected on `ops_quota`).
- `generate --mode large` asked for a depot outside the zone matrix.
- `academic-benchmark` attached the a2-16 reference to any file; it now binds to
  the vendored SHA-256 and reads the instance bytes once.
- CLI input errors print one line and exit 2 instead of a traceback.

### Added
- Cordeau (2006) exactly as published: strict parser, exact CP-SAT model, compact
  two-index MIP (Furtado, Munari & Morabito 2017) on SCIP, HiGHS and CBC, LP
  relaxation bound, and an independent difference-constraint verifier
  (Bellman–Ford). a2-16 reproduces the published optimum 294.25.
- Why-not certificates: an infeasible route returns its negative cycle with the
  missing minutes and an English and a Russian explanation.
- `literature-benchmark` (with `--solver mip`, `--backend`, `--svg`),
  `benchmark/solver_lab.py`, SVG route map and timeline, a GitHub Pages site.
- Native ABI gate: the Python package refuses a `mobiroute_native` wheel from
  another minor line. `clippy -D warnings` in CI; dependency audit workflow.

### Performance
- Profile-guided fixes (pooling verdict, driver index, travel lookup, Shaw
  relatedness, native coercion). Results are identical on 217 mode × solver
  runs. stress_200 day-ahead greedy 47.9 s → 2.8 s; full disruption pipeline
  67.6 s → 13.1 s; medium ALNS 10.1 s → 2.6 s (author's machine, single thread).

## Earlier versions

- **0.2.x (Aug–Sep 2026).** Paratransit kernel hardening: explicit driver
  assignment; greedy pooling insertion with dynamic loads; the Rust
  `InsertionEngine` for insertion scoring (persistent fleet, prefix-state
  walk, copy-on-write fork); tiny CP-SAT that reports `OPTIMAL` only when the
  verifier accepts the plan; operator policy (pooling modes, linked trips,
  quota bases); plan identifiers with parent links for online and recovery
  plans; plan diff with retiming and driver changes; reasons for refused
  trips; Cordeau a2-16 pinned by its SHA-256; a check that keeps a literature
  gap out of reports for runs that are not comparable; the `stress_200` day.
- **0.1.x (Aug 2026).** Domain model and schemas, FIFO and greedy baselines,
  the feasibility verifier, online insertion and disruption recovery, the
  synthetic Moscow-zone generator, fairness and privacy helpers.
