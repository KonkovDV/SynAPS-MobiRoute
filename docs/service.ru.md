# HTTP-сервис

[English version](service.md)

`mobiroute serve` запускает движок как HTTP-сервис с JSON: контейнер за
шлюзом отвечает на пробы, планирует день и проверяет планы других систем.
Сервису нужна только стандартная библиотека (`http.server`), поэтому в
образе есть пакет, его зависимости и ядро на Rust, и больше ничего.

| Запрос | Что делает |
| --- | --- |
| `GET /healthz` | проба живости и готовности: версия и загрузилось ли ядро на Rust |
| `POST /v1/solve` | планирует день и возвращает проверенный план, как его пишет `vrp-solve` |
| `POST /v1/verify` | проверяет план этого движка или любой другой системы, как `vrp-verify --out-dir` пишет `verdict.json` |

День задаётся документом в координатах (`mobiroute.vrp.geo.v1`, см.
[cargo-vrp.md](cargo-vrp.md) и docstring модуля `mobiroute.vrp.geo`) или
собственным JSON движка (`mobiroute.vrp.v1`, тот, что читает
`vrp-solve --instance`). Сервис всегда отвечает в JSON, в том числе при
отказе.

## <a id="running-the-service"></a>Запуск

```sh
mobiroute serve                                  # http://127.0.0.1:8080
mobiroute serve --host 0.0.0.0 --port 9000 --max-body 8000000 --max-time-limit 30
```

| Ключ | По умолчанию | Смысл |
| --- | --- | --- |
| `--host` | `127.0.0.1` | адрес, на котором слушать; образ контейнера слушает `0.0.0.0` |
| `--port` | `8080` | TCP-порт |
| `--max-body` | `4000000` | наибольшее тело запроса в байтах |
| `--max-time-limit` | `60` | сколько секунд может идти решение; больший запрос урезается |
| `--max-solves` | `4` | сколько решений идёт одновременно; лучше задать по лимиту CPU контейнера; лишний запрос получает `503 BUSY` |

Из Python функция `serve()` принимает те же аргументы. `make_server()`
возвращает привязанный к порту сервер, который ещё не обслуживает запросы;
так его запускают тесты:

```python
import threading
from mobiroute.service import make_server

server = make_server(port=0)            # свободный порт
threading.Thread(target=server.serve_forever, daemon=True).start()
print(server.server_port)
...
server.shutdown()
server.server_close()
```

На каждый запрос в stderr пишется одна строка: метод, путь без строки
запроса, статус и миллисекунды. Тела запросов в журнал не попадают: в них адреса и
имена.

```text
mobiroute 0.7.1 serving on http://127.0.0.1:8080 (max body 4000000 bytes, max time limit 60 s, native kernel on)
GET /healthz 200 0.5 ms
POST /v1/solve 200 248.5 ms
POST /v1/solve 400 0.3 ms
stopping: requests in progress finish first
POST /v1/solve 200 4005.1 ms
```

Каждое соединение обслуживает свой поток, поэтому проба получает ответ,
пока день планируется (на тестовой машине — не дольше 20 мс во время
решения). Ctrl-C и SIGTERM (их посылают `docker stop` и Kubernetes)
закрывают порт в пределах полсекунды и дают начатым запросам закончиться;
после этого процесс завершается с кодом 0. Второй Ctrl-C выходит сразу.

## <a id="endpoints"></a>Запросы

### <a id="get-healthz"></a>GET /healthz

```sh
curl -s http://127.0.0.1:8080/healthz
```

```json
{"status": "ok", "version": "0.7.1", "native": true}
```

`native: false` значит, что ядро на Rust не загрузилось: движок тогда
работает через эталонную реализацию на Python, планы те же, только
медленнее. `HEAD /healthz` отдаёт те же заголовки без тела.

### <a id="post-v1solve"></a>POST /v1/solve

| Поле | По умолчанию | Смысл |
| --- | --- | --- |
| `instance` | обязательно | день: документ `mobiroute.vrp.geo.v1` или JSON `mobiroute.vrp.v1` |
| `solver` | `"alns"` | `"alns"`, `"exact"` или `"auto"` |
| `time_limit` | см. ниже | секунды; урезается до `--max-time-limit` |
| `iterations` | см. ниже | итерации ALNS; урезаются до 200 000 |
| `seed` | `7` | целое от 0 до 2⁶⁴ − 1 |

`null` значит «не задано». Поле, которого у запроса нет, отклоняется
(`UNKNOWN_FIELD:time_limt`): лимит с опечаткой не подменяется молча
значением по умолчанию.

Решатели те же, что у `vrp-solve`:

* `alns` делает 5000 итераций. Один `time_limit` без `iterations` значит
  «использовать весь бюджет»: поиск идёт до лимита, но не больше
  200 000 итераций. Если `time_limit` не задан, сервис всё равно
  останавливает поиск на `--max-time-limit`, так что ни один запрос не
  работает без предела.
* `exact` начинает с плана ALNS (2000 итераций или `iterations`) и
  передаёт его CP-SAT как тёплый старт; если тёплый прогон ничего не
  доказал, следует холодный. Каждый прогон получает половину `time_limit`
  (60 с или `--max-time-limit`, если он меньше), выбирается самый дешёвый
  проверенный план. Режим рассчитан на малые дни: модель, где больше
  200 000 дуг, отклоняется с кодом `TOO_LARGE:exact`, как и перерывы
  водителя, несколько рейсов и скорость по часам суток
  (`EXACT_REST_RULES_UNSUPPORTED`, `EXACT_MULTI_TRIP_UNSUPPORTED`,
  `EXACT_TIME_DEPENDENT_TRAVEL_UNSUPPORTED`).
* `auto` принимает то же решение, что `vrp-solve --solver auto`
  (`mobiroute.vrp.method`): `exact` для дня не больше чем из 16 заказов,
  если лимит времени оставляет не меньше 10 с и в дне нет правил, которых
  точная модель не учитывает (перерывы водителя, несколько рейсов за
  смену, пробки по времени суток, оплата смены от выезда до возврата);
  иначе `alns`. В ответе указаны выбранный метод и причина выбора.
  Поле `choice` хранит этот выбор: `method`, `reason` (`rules`, `size`,
  `budget` или `fits`), `rules`, `orders`, `budget_s`, оба порога и `why` —
  строку для журнала; `parameters.solver` остаётся `"auto"`.

Для документа в координатах матрицы считаются офлайн: расстояние по дуге
большого круга, умноженное на `detour` профиля, время — по его
`speed_kmh`. Сервис не обращается к внешним адресам, поэтому ключей OSRM и
Valhalla из `vrp-solve` здесь нет; `osrm_time_factor` и блок `valhalla` в
профиле принимаются, но не используются.

Запрос, день в координатах с двумя заказами:

```json
{
  "instance": {
    "format": "mobiroute.vrp.geo.v1",
    "name": "two-stops",
    "dimensions": ["kg"],
    "depots": [{"id": "D", "lat": 55.75, "lon": 52.40, "open": "06:00", "close": "22:00"}],
    "orders": [
      {"id": "A", "demand": [400],
       "delivery": {"lat": 55.77, "lon": 52.43, "from": "08:00", "to": "12:00",
                    "service_min": 10}},
      {"id": "B", "demand": [300],
       "pickup": {"lat": 55.73, "lon": 52.37, "from": "07:30", "to": "11:00",
                  "service_min": 15},
       "delivery": {"lat": 55.76, "lon": 52.45, "from": "09:00", "to": "16:00",
                    "service_min": 10}}
    ],
    "vehicle_types": [
      {"id": "van", "count": 2, "capacity": [1000], "depot": "D",
       "shift": ["07:00", "19:00"], "cost_per_km": 20, "cost_per_hour": 600,
       "profile": "road"}
    ],
    "profiles": {"road": {"speed_kmh": 30, "detour": 1.3}}
  }
}
```

Ответ (блок `kpi` сокращён):

```json
{
  "solution": {
    "instance": "two-stops",
    "routes": [{"vehicle_type": "van", "nodes": [2, 3, 1]}],
    "unassigned": []
  },
  "verdict": {
    "feasible": true,
    "complete": true,
    "served": ["A", "B"],
    "unassigned": [],
    "violations": [],
    "cost": {"total": 1052.5856, "distance": 17.5646, "vehicles": 1}
  },
  "kpi": {"vehicles": 1, "served": 2, "distance_km": 17.565, "empty_km": 3.783,
          "duty_min": 70.129, "cost": 1052.586, "routes": ["..."]},
  "method": "ALNS 5000 it, native",
  "seconds": 0.095,
  "parameters": {"solver": "alns", "time_limit": 60.0, "iterations": 5000, "seed": 7},
  "clipped": []
}
```

| Поле | Смысл |
| --- | --- |
| `solution` | план в формате `solution.json` из `vrp-solve`; `POST /v1/verify` читает его обратно |
| `verdict` | вердикт независимого верификатора: правила, обслуженные и оставшиеся заказы, стоимость |
| `kpi` | показатели парка, как блок `kpi` в `verdict.json`; `null`, если план нарушает правило или в нём нет маршрутов |
| `method` | метод и чем закончился поиск |
| `seconds` | время решателя; чтение дня и расчёт матриц идут сверх него |
| `parameters` | решатель, лимит времени, итерации и seed, с которыми шло решение, после умолчаний и урезания |
| `clipped` | параметры, урезанные до предела, например `["time_limit"]` |

`nodes` в маршруте — номера мест дня. В документе в координатах сначала
идут склады, затем погрузка и выгрузка каждого заказа в порядке документа,
затем точки повторной загрузки у машин с несколькими рейсами. Выше `1` —
выгрузка заказа A, `2` и `3` — погрузка и выгрузка заказа B.

Отправить файл как день:

```sh
jq '{instance: .}' examples/chelny-day.geo.json \
  | curl -s --data-binary @- -H 'Content-Type: application/json' \
      http://127.0.0.1:8080/v1/solve
```

Один и тот же запрос даёт один и тот же план, пока поиск заканчивается
задолго до лимита времени: seed фиксированы, а прогоны CP-SAT в `exact`
останавливаются по детерминированному времени. Если лимит достигнут или
почти достигнут, план зависит от машины и её загрузки. Чтобы ответы
повторялись, задайте `iterations` и `time_limit` с большим запасом.

### <a id="post-v1verify"></a>POST /v1/verify

| Поле | По умолчанию | Смысл |
| --- | --- | --- |
| `instance` | обязательно | день, как для `/v1/solve` |
| `plan` | обязательно | план в формате `solution.json` |
| `lang` | `"ru"` | язык итоговой строки и объяснений: `"ru"` или `"en"` |

В ответе то, что `vrp-verify --out-dir` пишет в `verdict.json`, и итоговая
строка. У маршрута, которому не помогает никакое расписание, есть
сертификат: номер маршрута (с 1), тип машины, сколько минут не хватает,
конфликтующие ограничения и они же словами.

```sh
jq -n --slurpfile day examples/transfer.json --slurpfile plan examples/transfer-plan.json \
    '{instance: $day[0], plan: $plan[0]}' \
  | curl -s --data-binary @- -H 'Content-Type: application/json' \
      http://127.0.0.1:8080/v1/verify
```

```json
{
  "instance": "transfer",
  "summary": "план невыполним (1 нарушение); обслужено 1 из 1; машин 1; расстояние 282,80; стоимость 282,80",
  "feasible": false,
  "complete": true,
  "violations": ["SCHEDULE:0:short_by=8.80:EARLIEST:1|LATEST:2|TRAVEL:1->2"],
  "certificates": [
    {
      "route": 1,
      "vehicle_type": "truck",
      "short_by": 8.8,
      "labels": ["LATEST:2", "EARLIEST:1", "TRAVEL:1->2"],
      "reasons": [
        "Клиент: начало не позже 12:00",
        "Поставщик: начало не раньше 09:00",
        "Поставщик → Клиент: обслуживание 26 мин, переезд 162,8 мин"
      ]
    }
  ],
  "served": ["T1"],
  "unassigned": [],
  "vehicles": 1,
  "distance": 282.8,
  "cost": 282.8
}
```

Файлы примера — [examples/transfer.json](../examples/transfer.json) и
[examples/transfer-plan.json](../examples/transfer-plan.json). План,
нарушающий правила, — тоже ответ со статусом 200: выполним ли он, говорит
`feasible`. Запрос отклоняется, если день или план нельзя прочитать
(`PLAN_UNKNOWN_ORDER:X`, `PLAN_UNKNOWN_VEHICLE_TYPE:X`, ...).

## <a id="errors"></a>Ошибки

Отказ — это `{"error": "<КОД>"}`. Если вход отклонила модель, код
библиотечный, тот же, что печатает CLI
([ошибки — это коды](architecture.ru.md#errors-are-codes)).

| Статус | Код | Когда |
| --- | --- | --- |
| 400 | `BAD_JSON` | тело не JSON в UTF-8, не объект, содержит `NaN` или `Infinity`, вложено слишком глубоко или короче `Content-Length` |
| 400 | `MISSING_FIELD:instance`, `MISSING_FIELD:plan` | обязательного поля нет или оно `null` |
| 400 | `UNKNOWN_FIELD:<имя>` | поле, которого у запроса нет |
| 400 | `BAD_PARAMETER:<имя>` | у `solver`, `time_limit`, `iterations`, `seed`, `lang` или `instance` неверное значение или тип |
| 400 | код библиотеки | день или план отклонён: `VRP_JSON_FORMAT`, `GEO_FIELD_MISSING:depots`, `PLAN_UNKNOWN_ORDER:X`, `EXACT_REST_RULES_UNSUPPORTED`, ... |
| 400 | `BAD_REQUEST` | `Content-Length` не число, два заголовка расходятся или строка запроса испорчена |
| 404 | `NOT_FOUND` | неизвестный путь |
| 405 | `METHOD_NOT_ALLOWED` | путь известен, метод другой; заголовок `Allow` называет допустимые |
| 408 | `TIMEOUT` | тело перестало приходить на 30 с |
| 411 | `LENGTH_REQUIRED` | нет `Content-Length`; тело частями (chunked) не принимается, его размер заранее неизвестен |
| 413 | `TOO_LARGE` | тело больше `--max-body` (отказ до чтения), больше 5000 заказов, матрицы больше предела по ячейкам или в плане больше остановок, чем мест в дне |
| 413 | `TOO_LARGE:exact` | в точной модели было бы больше 200 000 дуг |
| 500 | `INTERNAL` | ошибка в коде; трассировка уходит в stderr, а не в ответ |
| 503 | `BUSY` | уже идут `--max-solves` решений; `Retry-After: 1` говорит, когда повторить, а шлюз может отправить запрос в другую реплику |
| 501 | `NOT_IMPLEMENTED` | HTTP-метод, которого сервер не знает |

## <a id="limits"></a>Ограничения

| Предел | Значение | Если превышен |
| --- | --- | --- |
| тело запроса | `--max-body`, 4 000 000 байт | `413 TOO_LARGE` по одному заголовку |
| заказов в дне | 5000 | `413 TOO_LARGE`, до построения дня |
| ячеек матриц (мест² × профилей дорог) | 204 020 000: 5000 заказов с погрузкой и выгрузкой и 100 складов на двух профилях | `413 TOO_LARGE`, до построения дня |
| `time_limit` | `--max-time-limit`, 60 с | урезается, попадает в `clipped` |
| `iterations` | 200 000 | урезается, попадает в `clipped` |
| решений одновременно | `--max-solves`, 4 | `503 BUSY` с `Retry-After: 1`; тело читается до ответа, поэтому клиент получает ответ, а не обрыв соединения |
| дуг в точной модели | 200 000 (CP-SAT брал около 4 КБ на дугу) | `413 TOO_LARGE:exact` |
| остановок в проверяемом плане | число мест дня | `413 TOO_LARGE` |
| молчащее соединение | 30 с | соединение закрывается |

### <a id="time-and-memory"></a>Время и память

`time_limit` ограничивает поиск. Чтение дня, расчёт матриц и первый план
идут сверх него и растут с размером дня. `exact` делает два прогона
CP-SAT, каждый останавливается по детерминированному времени с запасом по
настенным часам, поэтому на медленной или загруженной машине запрос может
идти до двух `time_limit` плюс старт ALNS. CP-SAT работает в 8 потоков,
ALNS занимает одно ядро.

На днях в координатах матрицы и первый план заняли около 170 байт на
ячейку матрицы. Замеры на тестовой машине с 4 ядрами (Xeon, 2,1 ГГц):

| День | Мест × профилей | Матрицы | Первый план | Пик памяти |
| --- | --- | --- | --- | --- |
| координаты, 1000 доставок | 1001 × 1 | 0,8 с | 1,8 с | 0,2 ГБ |
| координаты, 2000 доставок | 2001 × 1 | 3,0 с | 7,2 с | 0,75 ГБ |
| координаты, 2000 доставок | 2001 × 2 | 5,6 с | 8,5 с | 1,3 ГБ |
| сгенерированный грузовой день, 2000 заказов | 2716 × 2 | – | 16 с | 4,8 ГБ |

Пределы пропускают дни намного больше, чем помещается в контейнер с
несколькими гигабайтами памяти: самому большому дню в пределе по ячейкам
нужны десятки гигабайт. Задайте контейнеру память под дни, которые
отправляете, а более крупные пусть отклоняет шлюз. Запросы в одном
процессе делят блокировку интерпретатора в Python-части поиска, поэтому
два решения одновременно идут дольше, чем одно: для пропускной
способности добавляйте реплики, а число одновременных решений на реплику
ограничивайте на шлюзе.

## <a id="security"></a>Безопасность

* Сервер слушает 127.0.0.1, если не задано иное. Образ контейнера слушает
  0.0.0.0: там границей служит сеть контейнера.
* Аутентификации и TLS нет. Это задача шлюза или ingress перед сервисом
  (mTLS, OIDC или API-ключи); NetworkPolicy в Kubernetes может пускать
  трафик только от шлюза.
* Сервис не обращается к внешним адресам: матрицы считаются в процессе.
  Он не читает файлы, названные в запросе, не запускает оболочку и не
  исполняет вход. [Раздел о сети в политике безопасности](../SECURITY.ru.md#network)
  называет два обращения, которые библиотека делает по запросу (матрицы
  OSRM и Valhalla); сервис не делает ни одного.
* В строке журнала метод, путь без строки запроса, статус и время. Тела
  запросов не пишутся; трассировка уходит в stderr со скрытыми номерами
  телефонов и адресами почты.
* В ответах названия мест, поэтому они отдаются с
  `Cache-Control: no-store`.
* Вход проверяется так же, как любой вход движка: числа конечны, целые не
  округляются, неизвестные поля отклоняются
  ([враждебный вход — обычный вход](architecture.ru.md#hostile-input-is-ordinary-input)).
* Образ работает под UID 10001, с корневой файловой системой только для
  чтения и без Linux capabilities.

## <a id="docker"></a>Docker

```sh
docker build -t mobiroute .
docker run --rm -p 8080:8080 mobiroute
docker run --rm -p 8080:8080 --read-only --cap-drop ALL --stop-timeout 150 \
    mobiroute --max-time-limit 60
```

Аргументы после имени образа дописываются к
`mobiroute serve --host 0.0.0.0 --port 8080`. Сборка идёт в две стадии:
первая ставит минимальный набор Rust и maturin, собирает wheel ядра
(`native/mobiroute_native`) и собирает wheel-файлы пакета и его
зависимостей; вторая, снова на `python:3.12-slim`, ставит эти wheel-файлы
и ничего больше, так что компилятора в образе нет. Образ занимает около
370 МБ.

* `HEALTHCHECK` раз в 30 с запрашивает `/healthz` через `urllib` из Python:
  curl в slim-образе нет.
* `--stop-timeout` (или `docker stop -t`) даёт начатым запросам время
  закончиться после SIGTERM; 10 с по умолчанию у Docker обрывают долгие
  решения.
* `--build-arg PYTHON_IMAGE=python:3.12-slim@sha256:...` фиксирует базовый
  образ, `--build-arg RUST_TOOLCHAIN=<версия>` — версию Rust.
* Сборка скачивает пакеты из зеркала Debian, rustup, crates.io и PyPI. За
  прокси, который подменяет сертификаты TLS, передайте через
  `PYTHON_IMAGE` базовый образ, доверяющий его CA.

## <a id="kubernetes"></a>Kubernetes

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: mobiroute
spec:
  replicas: 2
  selector:
    matchLabels: {app: mobiroute}
  template:
    metadata:
      labels: {app: mobiroute}
    spec:
      # Дольше самого долгого решения (exact может идти 2 x time_limit) плюс preStop.
      terminationGracePeriodSeconds: 150
      containers:
        - name: mobiroute
          image: registry.example.com/mobiroute:0.7.1
          args: ["--max-time-limit", "60"]
          ports:
            - containerPort: 8080
          readinessProbe:
            httpGet: {path: /healthz, port: 8080}
            periodSeconds: 5
            timeoutSeconds: 2
          livenessProbe:
            httpGet: {path: /healthz, port: 8080}
            initialDelaySeconds: 10
            periodSeconds: 20
            timeoutSeconds: 5
            failureThreshold: 3
          lifecycle:
            # Порт закрывается по SIGTERM; пауза даёт Service сначала
            # перестать слать сюда новые запросы.
            preStop:
              exec: {command: ["sleep", "5"]}
          resources:
            requests: {cpu: "1", memory: 1Gi}
            limits: {memory: 2Gi}
          securityContext:
            runAsNonRoot: true
            runAsUser: 10001
            runAsGroup: 10001
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            capabilities: {drop: ["ALL"]}
```

`args` дописывается к точке входа образа. Обе пробы могут смотреть на
`/healthz`: он отвечает и во время решений, так что занятый под не
перезапускается. Поду, который обслуживает запросы `exact`, нужно больше
одного ядра: CP-SAT работает в 8 потоков. Память задайте по таблице в
разделе [«Время и память»](#time-and-memory).
