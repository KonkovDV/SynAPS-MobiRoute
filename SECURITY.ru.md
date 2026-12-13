# Безопасность

[English version](SECURITY.md)

## <a id="supported-versions"></a>Поддерживаемые версии

| Версия | Поддерживается |
| --- | --- |
| 0.7.x | да |
| 0.6.x | да |
| < 0.6 | нет |

## <a id="reporting-a-vulnerability"></a>Как сообщить об уязвимости

Сообщите через закрытый security advisory на GitHub:
https://github.com/KonkovDV/SynAPS-MobiRoute/security/advisories/new

Пожалуйста, не открывайте публичный issue об уязвимости.

## <a id="data"></a>Данные

В репозитории только открытые экземпляры бенчмарков и синтетические данные.
Не коммитьте, не прикладывайте и не вставляйте реальные адреса, номера
телефонов, персональные или медицинские данные и GPS-треки — ни в код, ни в
issues, ни в pull request.

## <a id="network"></a>Сеть

Библиотека не обращается к сети, пока её об этом не попросят. Таких
обращений два: `mobiroute.vrp.geo.osrm_source` (`vrp-solve --osrm URL`) и
`mobiroute.vrp.geo.valhalla_source` (`vrp-solve --valhalla URL`). Каждое
отправляет по этому URL координаты всех депо и остановок, чтобы получить
дорожные матрицы. Если координаты не публичные, направляйте запросы на
сервер, который держите сами. Ответы разбираются как JSON и проверяются
(ошибки `GEO_OSRM_*` и `GEO_VALHALLA_*`); больше ничего не загружается.

Зависимости проверяются при каждом push и раз в неделю: `pip-audit` —
пакеты Python, `cargo audit` — крейт на Rust
(`.github/workflows/security.yml`).
