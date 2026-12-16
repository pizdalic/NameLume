# Как вычисляется цвет

**Это прогноз, не официальный ответ Telegram.** Модель `java32-floor19-v1`, индексы с нуля.
Палитра соответствует фонам подарков по названию, но не зависит от того, какими подарками
владеет пользователь. Цвет не сообщает о регистрации, цене или цвете профиля.
Условная карточка появится и для имени, которого нет на Fragment.

## Что удалось проверить

1. [Telegram Android 13.4.6, FragmentUsernameBottomSheet.java, строки 55–74](https://github.com/TelegramMessenger/Telegram-Android/blob/4a0740dc2a41e53bbb563eee9dafdcf3999bb8d7/TMessagesProj/src/main/java/org/telegram/ui/FragmentUsernameBottomSheet.java#L55-L74)
   использует для значка цвет темы `key_featuredStickers_addButton`, а не хеш имени.
2. [Telegram iOS, CollectibleItemInfoScreenContentComponent.swift, строки 111–116](https://github.com/TelegramMessenger/Telegram-iOS/blob/4334a025cfdfcbf10ed5d98d5f07914797e7c19f/submodules/TelegramUI/Components/Settings/CollectibleItemInfoScreen/Sources/CollectibleItemInfoScreenContentComponent.swift#L111-L116)
   строит круговой градиент из цветов темы `pinnedArchiveAvatarColor`.
3. [Telegram Desktop, collectible_info_box.cpp, строки 131–159](https://github.com/telegramdesktop/tdesktop/blob/86262333a457f62709726ee4ab9c48fa58824da4/Telegram/SourceFiles/ui/boxes/collectible_info_box.cpp#L131-L159)
   задаёт фон значка через `st::defaultActiveButton.textBg`.
4. В схеме [fragment.collectibleInfo](https://core.telegram.org/constructor/fragment.collectibleInfo)
   есть данные покупки и URL, но нет индекса или градиента. При поиске в опубликованных ресурсах
   [auction.js](https://fragment.com/js/auction.js?117), [main-aj.js](https://fragment.com/js/main-aj.js?77)
   и [auction.css](https://fragment.com/css/auction.css?114) не найдено совпадений по именам Light Olive и
   Malachite, характерным HEX-кодам и выражению `% 19`. Это не исключает других версий, экранов и серверных алгоритмов.

Приведённые версии не подтверждают особую палитру. Поэтому `COLOR_VERIFIED = False`.
Порядок, все 19 наборов из четырёх цветов (центр, край, орнамент, текст) и вычисление индекса
сверены с [калькулятором Gram News](https://gramnews.org/username-color), не с официальной спецификацией.
[Проверенный JS-ресурс](https://gramnews.org/assets/UsernameColor-BfRzwZmV.js), SHA-256:
`125d1b60c1a9f430281cfd3ad656993d363398dc2067b44fafe40faa22584f8a`.
При обновлении сайта имя ресурса может измениться. Встроенный рендерер рисует собственный макет.

## Фоны подарков и оформление карточки

У подарков Telegram действительно есть фоны [Chocolate](https://t.me/nft/BDayCandle-248030)
и [Black](https://t.me/nft/PlushPepe-2010). [Bot API](https://core.telegram.org/bots/api#uniquegiftbackdropcolors)
описывает четыре RGB-значения: центр, края, символ и текст. В [MTProto](https://core.telegram.org/constructor/starGiftAttributeBackdrop)
цвет символа называется `pattern_color`. Схема не задаёт таблицу цветов юзернеймов.

Для проверки сопоставили **по имени** каждую запись `COLORS` со сторонним
[каталогом фонов подарков Changes](https://cdn.changes.tg/gifts/backdrops.json)
(SHA-256 снимка: `1d0b0df09917b1a18a3ef7ca91016db6bf9d2ffdfba65a5cd3b6a3f90a6f3891`).
Все 76 значений совпали: для 19 имён преобразовали `centerColor`, `edgeColor`,
`patternColor`, `textColor` в HEX RGB и сравнили с исходной таблицей. Индексы различаются:
Chocolate в NameLume имеет индекс 14 и в каталоге ID 59, Black — индекс 15 и ID 0.
Эта проверка не доказывает, что Telegram выбирает цвет по хешу юзернейма.

В двух предоставленных образцах сама картинка отличается от градиента в данных подарков.
Поэтому `card_color(index)` применяет визуальную коррекцию только при отрисовке:

| Фон | Исходный центр → край | Карточка: центр → край |
|---|---|---|
| Chocolate | `#A46E58` → `#74443B` | `#A07A62` → `#87583A` |
| Black | `#363738` → `#0E0F0F` | `#1E1E20` → `#080808` |

Тона подобраны по пикселям JPEG с исключением текста и узоров: для центра использована
линейная оценка RGB по радиусу эллипса, для углов — медиана площадок 9×9.
Это приближение к образцам, не объявленные Telegram значения. Для остальных 17 фонов
сохранены исходные пары. Выбор индекса, поиск и исходная таблица не изменены.

## Арифметика

Убираем внешние пробелы, один начальный @, приводим латинские буквы к нижнему регистру.
[Java String.hashCode](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/lang/String.html#hashCode())
эквивалентен полиному с основанием 31 на кодовых единицах UTF-16 с переполнением int32.
Сначала восстанавливаем знак, затем берём математический остаток `h % 19` в Python
(в Java это `Math.floorMod(h, 19)`). Не заменять на `abs(h) % 19` и не сокращать
полином по модулю 19 до переполнения. Пример: @ysnowyv → −883839591 → 15, Black;
@snowyxx → −2055876394 → 5, Navy Blue; @absnowy → −1191206955 → 2, Malachite.

## Проверки офлайн

`python -m pytest -q tests/test_colors.py`: 27 тестов. Контрольные имена для каждого индекса,
границы, включая −2147483648, суррогатные пары и 580 сравнений с длинной арифметикой.
Дополнительно при разработке сравнили Python и независимый расчёт через JavaScript
`Math.imul` и знаковое int32-приведение на 10 005 строках (4 730 отрицательных хешей).
Расхождений нет. Это проверка вычислений, а не наблюдение за интерфейсом Telegram.
