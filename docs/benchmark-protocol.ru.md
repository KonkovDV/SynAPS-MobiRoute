# Протокол бенчмарков

[English version](benchmark-protocol.md)

Каждое число в этом репозитории подчиняется следующим правилам.

1. Зафиксированные байты. Экземпляры лежат в репозитории вместе с суммами
   SHA-256; каждая строка результата хранит хеш решённого файла, а
   опубликованное эталонное значение относится только к этим байтам.
2. Независимая проверка. Верификатор заново считает расписание и стоимость
   каждого плана, от какого бы решателя тот ни пришёл. Разрыв приводится
   только для проверенного плана, который обслуживает все заказы.
3. Иерархические эталоны. Там, где эталон сначала ранжирует по числу машин
   (Solomon, Li & Lim, Sartori–Buriol), разрыв по расстоянию приводится
   только при эталонном числе машин; иначе указывается разница в числе
   машин.
4. Записанные условия. Рядом с числами записаны сид, бюджет итераций или
   лимит времени, бэкенд, версия Python и платформа.
5. Никакой оптимальности от эвристик. `OPTIMAL` означает доказательство
   решателя на его собственной модели (CP-SAT, SCIP, HiGHS), и верификатор
   всё равно пересчитывает стоимость плана.
6. Никакой фильтрации. Неудачные и незавершённые прогоны остаются в
   таблицах.
7. Синтетика помечена как синтетика. У сгенерированных дней нет эталона;
   на них решатели сравниваются друг с другом.
8. Сиды и статистические критерии для сравнения методов. Изменение в поиске
   оценивается на нескольких сидах для каждого экземпляра и на парных
   прогонах, по знаково-ранговому критерию Уилкоксона; один сид — это одна
   случайная реализация.
9. Две модели Cordeau. Ядро для перевозок маломобильных пассажиров
   работает по правилам оператора (целые минуты, стоянка у бордюра, запас
   на высадку) и никогда не сравнивается с литературой;
   `benchmarks/academic.py` отказывается выводить такой разрыв. Движок
   расширенного VRP и `benchmarks/cordeau_exact.py` используют
   опубликованную модель и с литературой сравниваются.

## <a id="commands-and-outputs"></a>Команды и выходные файлы

| Таблица | Команда | Результат |
| --- | --- | --- |
| Открытые бенчмарки (130 экземпляров) | `python benchmark/vrp_benchmark.py --iterations 30000 --cordeau-iterations 10000` | [benchmarks/vrp-public-benchmarks.md](benchmarks/vrp-public-benchmarks.md) |
| ALNS против доказанных оптимумов | `python benchmark/exact_vs_alns.py --instances 40` | [benchmarks/exact-vs-alns.md](benchmarks/exact-vs-alns.md) |
| OR-Tools Routing против ALNS при равном времени | `python benchmark/ortools_vs_alns.py --time-limit 10` | [benchmarks/ortools-vs-alns.md](benchmarks/ortools-vs-alns.md) |
| ALNS, PyVRP, VROOM и jsprit при равном времени | `python benchmark/solvers_study.py` (нужны `pyvrp`, `pyvroom`, JDK и Maven; подробности в скрипте) | [benchmarks/solvers.md](benchmarks/solvers.md) |
| Политики диспетчеризации по ходу дня | `python benchmark/realtime_dispatch.py --with-ortools` | [benchmarks/realtime-dispatch.md](benchmarks/realtime-dispatch.md) |
| Ранняя подача заявок на заводских сменах; наименьший парк | `python benchmark/plan_ahead.py` | [benchmarks/plan-ahead.md](benchmarks/plan-ahead.md) |
| Те же результаты в рублях для парка завода (модель на открытых ценах) | `python benchmark/effect.py --vehicles 150` | стандартный вывод; приведён в [kamaz.md](kamaz.md#эффект-в-рублях) |
| Python против ядра на Rust | `python benchmark/measure_vrp_speed.py` | [benchmarks/vrp-speed.md](benchmarks/vrp-speed.md) |
| На что прогон ALNS тратит время (`cProfile`) | `python benchmark/profile_vrp.py` | [benchmarks/vrp-profile.md](benchmarks/vrp-profile.md) |
| Решатели на a2-16 (CP-SAT, MIP, граница LP) | `python benchmark/solver_lab.py` | [benchmarks/solver-lab-a2-16.md](benchmarks/solver-lab-a2-16.md) |
| Перерывы, рейсы и часы пик на синтетических днях | `python benchmark/rules_study.py` | [benchmarks/rules.md](benchmarks/rules.md) |
| Пять сидов на Solomon R2/RC2, критерий Уилкоксона | `python benchmark/seed_study.py` | [benchmarks/seed-study.md](benchmarks/seed-study.md) |
| Разбиение множества: CP-SAT против SCIP / HiGHS / CBC | `python benchmark/setpart_study.py` | [benchmarks/setpart-solvers.md](benchmarks/setpart-solvers.md) |
| Стресс-день для перевозок маломобильных пассажиров | `python benchmark/run_stress_day.py` | `benchmark/results/` |

Сырые JSON пишутся в `benchmark/results/` (в репозиторий не попадают), а
таблицы Markdown в `docs/benchmarks/` генерируют те же скрипты.
