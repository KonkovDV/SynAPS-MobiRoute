# Документация

Документы разложены по читателю. Технические документы есть на русском и
английском; у деловых на русском в конце есть английское резюме.

## Что это и зачем

- [Как читать этот репозиторий](reading.md) — какое решение принимает
  программа, какой метод выбрать под размер задачи и срок ответа, заводская
  смена seed 11. [English](reading.md#english)
- [Записка для инвестора](investor.md) — задача, рынок с источниками, почему
  начинать с проверки планов, риски и ответ на них.
  [English summary](investor.md#english-summary)
- [KAMAZ Digital и «Челнок»](kamaz.md) — лестница эффекта, расчёт в рублях на
  открытых ценах, что получает команда платформы, двухнедельный пилот.
- [Требования перевозок по заявкам](requirements.md) — 52 требования из
  открытых описаний «Челнока» и норм: что задано в модели, что выражается её
  полями, что следующим шагом. [English summary](requirements.md#english)

## Логисту и диспетчеру

- [Грузовой VRP со смешанным парком](cargo-vrp.md) — модель, ввод в
  координатах, маршрутные листы, сценарии.
  [English summary](cargo-vrp.md#english-summary)
- [Грузовые перевозки в России](trucking-ru.md) — режим труда и отдыха,
  документы рейса, дорога и машина, склад и клиент: как каждое правило
  задаётся в модели.
  [English summary](trucking-ru.md#english-summary)
- [Заводской транспорт](industrial-transport.md) — перевозки между цехами по
  заявкам, развозка сотрудников, поставки на линию.
- [Из таблиц в день](tables.ru.md) — заказы, машины и склады из выгрузки 1С
  или Excel, колонки и русские заголовки, фактический план номерами заказов.
  [English](tables.md)
- [Сравнение с другими решателями](comparison.md) — OR-Tools, VROOM, PyVRP,
  jsprit, Timefold, Яндекс Маршрутизация.
  [English summary](comparison.md#english-summary)
- [Область применения](limitations.ru.md) — что движок покрывает, что оставляет
  смежным системам и как читать его числа. [English](limitations.md)

## Инженеру

- [Архитектура](architecture.ru.md) — модули, потоки данных, проектные
  решения. [English](architecture.md)
- [Ядра на Rust](native-acceleration.ru.md) — профилирование, два ядра на
  PyO3, эталон на Python и тесты на совпадение планов.
  [English](native-acceleration.md)
- [Ядро DARP](darp-kernel.ru.md) — перевозки маломобильных пассажиров:
  жёсткие ограничения, правила оператора, диспетчеризация по ходу дня,
  справедливость и приватность. [English](darp-kernel.md)
- [Протокол замеров](benchmark-protocol.ru.md) — как получаются и
  публикуются числа; [таблицы всех замеров](benchmarks/).
  [English](benchmark-protocol.md)
- [Сравнение методов и планов](compare.ru.md) — методы движка и планы других
  систем на одних днях: один верификатор, парные разности, знаковый тест,
  критерий Уилкоксона, бутстрэп. [English](compare.md)
- [HTTP-сервис](service.ru.md) — `mobiroute serve` и `Dockerfile`: решить
  день, проверить любой план, пробы Kubernetes, коды отказов и лимиты.
  [English](service.md)
- [Как внести изменения](../CONTRIBUTING.ru.md) и
  [как сообщить об уязвимости](../SECURITY.ru.md).
  English: [contributing](../CONTRIBUTING.md), [security](../SECURITY.md)

## Математику

- [Математическая постановка](mathematical-formulation.ru.md) — модель,
  вставка за O(1), разностные ограничения и сертификат отрицательного цикла,
  перерывы водителя, несколько рейсов, скорость по часам суток, леммы с
  доказательствами. [English](mathematical-formulation.md)

## In English

The engineering documents are written in English and translated into
Russian:
[mathematical formulation](mathematical-formulation.md),
[architecture](architecture.md), [Rust kernels](native-acceleration.md),
[DARP kernel](darp-kernel.md), [benchmark protocol](benchmark-protocol.md),
[limitations](limitations.md), [comparing methods](compare.md),
[spreadsheet input](tables.md), [HTTP service](service.md). The business documents are in Russian with an
English summary at the end: [reading guide](reading.md#english),
[investor note](investor.md#english-summary),
[freight VRP](cargo-vrp.md#english-summary),
[Russian trucking](trucking-ru.md#english-summary),
[comparison](comparison.md#english-summary),
[requirements map](requirements.md#english).
