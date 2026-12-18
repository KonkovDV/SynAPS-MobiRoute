# Презентация

Русская и английская версии собираются одним скриптом из одних и тех же
чисел. Готовые файлы лежат в `site/deck/`: их показывают README, сайт и
GitHub Pages.

| Файл | Что делает |
|---|---|
| [facts.json](facts.json) | Все числа слайдов; у каждого указан документ, откуда оно взято |
| [build.mjs](build.mjs) | Собирает `site/deck/SynAPS-MobiRoute.{ru,en}.pptx` на pptxgenjs: тема, макеты, разделы, заметки докладчика, подписи к картинкам |
| [render.py](render.py) | Делает из PPTX файл PDF с разметкой для экранных читалок (PDF/UA) и закладками по слайдам, а также превью слайдов WebP для сайта |
| [capture.cjs](capture.cjs) | Готовит картинки в `assets/` из рисунков репозитория и снимка сайта |

## Как пересобрать

```bash
cd deck && npm ci && npm run build && cd ..
```

```bash
python3 deck/render.py
```

`render.py` вызывает `soffice`, другую команду можно передать в переменной
`SOFFICE`; ещё ему нужны Poppler (`pdftoppm`), Pillow и pypdf. Картинки в `assets/` нужно обновлять, только если изменились
рисунки в `docs/img/` или сайт. Порядок запуска описан в начале
[capture.cjs](capture.cjs).

## Правила

- Число меняется в документе-источнике и в `facts.json`, а не на слайде.
  Заголовок слайда — это вывод, а не тема. Внизу слайда указан источник;
  каждый путь в нём становится ссылкой на файл в GitHub, и сборка
  останавливается, если такого файла нет.
- На слайде ровно то, что доказано. Те же запреты, что для README и сайта,
  проверяет `tests/test_claims.py`.
- После сборки каждый слайд проверяется на глаз в PDF. Неразрывные пробелы
  ставит сам `build.mjs`: тире не переносится в начало строки, короткие
  предлоги и частицы («в», «на», «не») и английский артикль не остаются в
  конце строки, число не отрывается от единицы измерения, «12 из 18» и
  «15 + 30» не разрываются. Пары слов, где перенос оставил бы одно короткое
  слово на последней строке, перечислены в списке `GLUE`.

---

**English.** One script builds the Russian and English decks from
`facts.json`, where every figure names its source document. Run
`npm ci && npm run build` in `deck/`, then `python3 deck/render.py` for the
tagged PDFs with a bookmark per slide and the WebP previews the site shows.
A figure is changed in its source document and in `facts.json`, never on a
slide; every path in a slide's source line links to the file on GitHub.
`build.mjs` sets the non-breaking spaces itself: a dash never starts a line,
short Russian prepositions and particles and the English article stay with
the next word, a number stays with its unit, and «12 of 18» or «15 + 30»
never splits; word pairs that would leave one short word alone on a last line
are listed in `GLUE`.
