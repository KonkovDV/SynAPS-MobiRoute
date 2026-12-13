# Участие в разработке

[English version](CONTRIBUTING.md)

## <a id="setup"></a>Установка

```bash
python -m pip install -e ".[dev]"
python -m pip install maturin
python -m maturin develop --release --manifest-path native/mobiroute_native/Cargo.toml
```

## <a id="before-a-pull-request"></a>Перед отправкой pull request

```bash
ruff check . && ruff format --check .
mypy && mypy --strict benchmark/*.py examples/*.py
pytest                       # fast suite; exact MIP proofs: pytest -m slow
cargo fmt --manifest-path native/mobiroute_native/Cargo.toml -- --check
cargo clippy --manifest-path native/mobiroute_native/Cargo.toml --release -- -D warnings
```

## <a id="conventions"></a>Соглашения

* Каждый план проходит через верификатор. Новый решатель или оператор
  тестируют, проверяя его результат через `mobiroute.vrp.verify.verify`
  (или `check_plan` в ядре для перевозок маломобильных пассажиров), а не
  разглядывая его собственный внутренний учёт.
* Эталон на Python и ядро на Rust меняются вместе. `VrpKernel` повторяет
  `vrp/insertion.py` операция в операцию. Изменение в одном требует такого
  же изменения в другом в том же коммите, а `tests/test_vrp_native.py`
  должен оставаться зелёным: одинаковые планы, одинаковые траектории ALNS.
* Числа берутся из скриптов. Таблицы в `docs/benchmarks/` пишут скрипты из
  `benchmark/`; вместо правки таблицы перезапустите скрипт. Эвристики
  никогда не публикуют `OPTIMAL`.
* Никаких персональных данных. В репозитории только открытые экземпляры
  бенчмарков и синтетические дни. Входные файлы примеров пишет скрипт в
  `examples/`; меняйте скрипт и перезапускайте его, а не правьте JSON (тест
  сравнивает одно с другим).
* Ошибки — это коды. Поднимайте `ValueError` со стабильным кодом в начале
  сообщения (`GEO_UNKNOWN_DEPOT:van`, `VRP_CAPACITY_INVALID:van`) и
  проверяйте в тесте именно код; CLI превращает его в одну строку в stderr
  и код выхода 2.
* Решатель говорит, чего он не моделирует. Решатель, который не учитывает
  какое-то правило экземпляра (перерывы, рейсы, пробки), отказывается от
  такого экземпляра с кодом ошибки, а не возвращает план, молча нарушающий
  правило.
* Коммиты начинаются с короткого префикса: `feat`, `fix`, `perf`, `test`,
  `docs`, `bench`, `data`, `build`, `chore`. Держите диффы сфокусированными и
  обновляйте `CHANGELOG.md` при изменениях, заметных пользователю.
