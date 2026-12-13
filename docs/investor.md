# Записка для инвестора

Стоит ли вкладывать в этот движок время или деньги? Ниже то, что можно
проверить самому: факты о рынке даны со ссылками и датами, оценки помечены
как оценки. Источники прочитаны 13 декабря 2026 года.

## Что это

Движок планирует день перевозок со смешанным парком (свои и наёмные машины,
окна, забор и доставка, несколько рейсов, режим труда и отдыха, пробки) и
отдельной программой проверяет любой план, свой или чужой. Если маршрут
нельзя проехать по правилам, проверка называет конфликт в минутах. Код
открыт под MIT. Данных перевозчика и пилота нет.

## Какую задачу он решает

Диспетчерская система выдаёт план, и до выезда никто не проверяет, что его
можно выполнить по правилам. Ошибку замечают поздно, когда машина уже
опоздала, водитель нарушил режим отдыха или пришлось нанять лишнюю машину. А
правила тем временем становятся строже:

- с 01.09.2026 действует приказ Минтранса № 160 о режиме труда и отдыха
  водителей ([официальная публикация](http://publication.pravo.gov.ru/document/0001202605180007));
- с 01.09.2026 обязательны электронные перевозочные документы (Федеральный
  закон № 140-ФЗ от 07.06.2025), так что план и факт рейса появляются в
  цифровом виде ([buh.ru](https://buh.ru/news/s-1-sentyabrya-2026-goda-primenenie-elektronnykh-perevozochnykh-dokumentov-stanet-obyazatelnym.html));
- с 01.03.2027 тахографы можно ставить только из государственного реестра и
  только в зарегистрированных мастерских (приказ Минтранса № 485,
  [ppt.ru](https://ppt.ru/obzory/vstupaet-v-silu/prikaz-mintransa-rossii-13-11-2026-485)).

В грузоперевозки идут деньги на ИИ-агентов: HappyRobot привлёк $150 млн при
оценке $1,2 млрд, Augment — $100 млн
([FreightWaves, 04.08.2026](https://www.freightwaves.com/news/happyrobot-series-c-freighttech-unicorn),
[01.12.2026](https://freightwaves.com/news/augment-raises-100-million-to-expand-ai-agents-across-freight-and-distribution)).
Эти системы ведут переписку и бэк-офис, а о проверке планов в публикациях о
них не говорится. Чем больше планов составляют программы, тем нужнее
проверка, которая отвечает не «похоже на правду», а «расписание есть» или
«не хватает 8,8 минуты».

## С чего начинать: с проверки, а не с ещё одного планировщика

Чтобы продать перевозчику новый планировщик, придётся менять его систему.
Проверку можно поставить поверх любой: план выгружается в JSON, а `mobiroute
vrp-verify` отвечает кодом 0, 2 или 3 и списком причин. Отсюда три продукта,
от простого к сложному:

1. Аудит плана для перевозчика или его заказчика: какая доля маршрутов не
   имеет законного расписания, по каким причинам и на сколько минут. Пример
   есть в [разборе для КАМАЗа](kamaz.md#пилот).
2. Библиотека для разработчиков TMS: проверка и вставка заказа как
   компонент чужой системы. Вставка отвечает быстрее 0,3 мс в 95% случаев
   ([бенчмарк](benchmarks/realtime-dispatch.md)).
3. Планировщик целиком, когда доверие уже заработано.

## Чем это трудно повторить

- Невозможный маршрут доказывается циклом отрицательного веса в графе
  разностных ограничений, и перерыв водителя в этой модели остаётся
  разностным ограничением (лемма 1 и следствия в
  [постановке](mathematical-formulation.md#4a-driver-rests)). У решателей
  вроде OR-Tools перерывы есть, но «нельзя» там означает, что решение не
  нашлось, а не доказательство с минутами ([сравнение](comparison.md)).
- Проверка отделена от поиска: верификатор не импортирует код поиска, и за
  этим следит тест. Ядро на Rust даёт тот же план бит в бит, что эталон на
  Python.
- Цифры открыты: разрыв к лучшему известному решению опубликован по каждому
  из 130 эталонов, есть сравнение с OR-Tools, PyVRP, VROOM и jsprit, в том
  числе на задачах, где впереди PyVRP ([результаты](../README.md#результаты)).

Это преимущество в инженерии, а не в сетевом эффекте или данных. Сильная
команда повторит его примерно за год, а данных клиента, которые повторить
нельзя, пока нет.

## Рынок

Оценки рынка ПО для оптимизации маршрутов на 2025 год расходятся в полтора
раза, от $7,9 млрд до $12,3 млрд, с ростом 10–15% в год
([Mordor](https://www.mordorintelligence.com/industry-reports/route-optimization-software-market),
[GMI](https://www.gminsights.com/industry-analysis/route-optimization-and-planning-software-market),
[Fortune Business Insights](https://www.fortunebusinessinsights.com/route-optimization-software-market-117193),
[IMARC](https://www.imarcgroup.com/route-optimization-software-market)).
Это оценки аналитических агентств, а не перепись, и разброс показывает их
точность.

В России выручка автомобильных перевозчиков за 2025 год составила 2,6 трлн ₽
по оценке M.A.Research и 3,2 трлн ₽ по оценке BusinesStat (методики разные).
Грузовиков на 01.01.2026 было 3,57 млн
([РБК Исследования](https://marketing.rbc.ru/research/53647/)), а TMS, по
оценке Atrax, пользуются около 30% компаний
([ComNews, 16.02.2026](https://www.comnews.ru/content/243800/2026-02-16/2026-w08/1013/buduschee-rossiyskogo-rynka-tms-avtomatizacii-k-intellektualnoy-logistike)).
Оценки рынка TMS в рублях я не нашёл.

## Кто рядом

| Кто | Что | Чем отличается |
| --- | --- | --- |
| Google OR-Tools | открытый решатель, Apache-2.0 | библиотека без проверки и без нормы отдыха; Route Optimization API — от $10 за 1 000 отправлений сверх бесплатного объёма ([прайс](https://developers.google.com/maps/billing-and-pricing/pricing)) |
| PyVRP | открытый решатель, MIT | ведёт Applied Routing; платная версия обещает перерывы по нормам ЕС и США ([README](https://github.com/PyVRP/PyVRP)); на 1000 клиентов по расстоянию он впереди этого движка |
| VROOM | открытый, BSD-2 | ведёт Verso; без независимой проверки |
| Timefold | платформа планирования | $13 млн раунда A в 2026 году, рост выручки в 4 раза за 2025 год ([tech.eu](https://tech.eu/2026/06/23/timefold-raises-13m-series-a-to-scale-scheduling-optimisation-infrastructure/)) |
| Яндекс Маршрутизация | облачный сервис | Lite — от 990 ₽ за курьера в месяц при оплате за год ([тарифы](https://yandex.ru/routing/lite)) |
| «Челнок» (КАМАЗ) | перевозки по заявкам | продаётся по лицензии за машину в месяц; см. [разбор](kamaz.md) |

Сколько платят за такие команды, видно по сделкам: FedEx купил RouteSmart за
$113 млн в 2025 году
([10-K](https://www.sec.gov/Archives/edgar/data/1048911/000104891125000011/fdx-20250531.htm)),
Descartes купил Drivin за $30 млн плюс до $5 млн по результатам
([FreightWaves, 06.07.2026](https://www.freightwaves.com/news/descartes-adds-last-mile-tech-in-latest-deal)).

## Риски

- Нет клиента и пилота. Все цифры получены на открытых эталонах и
  синтетических днях. Это главный риск, и снять его может только пилот.
- Автор один, и от него зависят скорость развития и поддержка.
- Есть бесплатные альтернативы: OR-Tools, PyVRP и VROOM открыты. Платят не
  за решатель, а за внедрение, данные и ответственность.
- Российский рынок перевозок в 2025 году стоял на месте при избытке
  предложения ([M.A.Research](https://ma-research.ru/stati/item/410-v-usloviyakh-izbytochnogo-predlozheniya-i-snizheniya-tarifov-rynok-avtomobilnykh-gruzoperevozok-v-2025-g-voshel-v-stagnatsiyu.html)),
  а крупные промышленные заказчики сокращают капвложения.
- У модели есть пределы: один перерыв на маршрут, нет многодневных рейсов и
  запретов въезда по часам ([ограничения](limitations.md)).

## Что проверить до решения

1. Ретроспективу на 20 днях одного перевозчика: сколько маршрутов его плана
   проверка признаёт невыполнимыми и почему. Если таких почти нет, ставка на
   проверку слабее, чем кажется.
2. Теневой режим на 4–6 недель с метриками, записанными до старта
   ([протокол](kamaz.md#пилот)).
3. Готовность платить: разово за аудит, по подписке за проверку или
   разработчику TMS за библиотеку.

Здесь не утверждается, что движок кому-то сэкономил деньги, работает в
эксплуатации или связан с названными компаниями.

## English summary

The engine plans mixed-fleet delivery days and, in a separate program,
verifies any plan, its own or another system's: when a route cannot be driven
legally, it names the conflicting rules and the missing minutes. The proposed
entry point is verification on top of an existing dispatcher, not a
replacement for it. Its strengths are negative-cycle certificates that keep
driver breaks inside the difference-constraint model, a verifier that shares
no code with the search, a Rust kernel identical to the Python reference, and
published gaps on 130 public instances. The main risks are the lack of
customer data and of a pilot, a single author, and free open-source
alternatives. Market estimates for route optimisation software in 2025 range
from $7.9 bn to $12.3 bn with 10–15% annual growth; the sources are linked
above.
