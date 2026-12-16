# Как NameLume взаимодействует с Telegram

## Версии и интерфейс

Проверено по [официальному журналу Bot API](https://core.telegram.org/bots/api-changelog).
Поддержка цветов кнопок и иконок появилась в 9.4 (9 февраля 2026 г.), а не в 10.0.
Изменения версий 10.x, которые важны для выбора интерфейса:

| API | Дата (2026) | Изменение и применимость |
|---|---|---|
| 10.0 | 8 мая | Guest Mode не нужен: работа с персональными настройками в личке. |
| 10.1 | 11 июня | Rich Messages. Для компактного меню достаточно фото, HTML-подписи и inline-клавиатуры. |
| 10.2 | 14 июля | Расширено управление медиа в Rich Messages. Карточка остаётся обычным фото. |
| 10.3 | 24 августа | Кнопки внутри Rich Messages не заменяют inline-клавиатуру с callback_data. |
| 10.4 | 9 ноября | HTML-виджеты необязательны, отдельный сайт не нужен. |
| 10.5 | 22 ноября | Настройки callback_query_mode допускают inline_message_id вместо message. Для этого бота оставь обычные callback с message. |

[InlineKeyboardButton](https://core.telegram.org/bots/api#inlinekeyboardbutton)
и [его представление в aiogram](https://docs.aiogram.dev/en/latest/api/types/inline_keyboard_button.html)
поддерживают style, icon_custom_emoji_id и callback_data. Для переключателей нейтральное
состояние означает отсутствие поля style; danger и success сопровождаются «−» и «+».
primary используется для акцентов. Цвет конкретной кнопки определяется клиентом, RGB
передать нельзя. Размер callback_data — от 1 до 64 **байт**. Иконки custom emoji
требуют приобретённых ботом дополнительных имён на Fragment либо Premium у владельца
при прямой отправке в личные чаты, группы и супергруппы. Поэтому они не обязательны.
Для изменения уже показанного фото используется
[editMessageMedia](https://core.telegram.org/bots/api#editmessagemedia).

## Синтаксис — не доступность

* [Обычное имя](https://core.telegram.org/method/account.checkUsername): 5–32 знака,
  латиница без учёта регистра, цифры и подчёркивания. Метод account.checkUsername
  доступен пользовательским сессиям MTProto, не токену Bot API.
* [Проверка в Android](https://github.com/DrKLO/Telegram/blob/master/TMessagesProj/src/main/java/org/telegram/ui/ChangeUsernameActivity.java#L1141-L1292)
  отвергает цифру или подчёркивание в начале и подчёркивание в конце, допускает ввод от
  4 до 32 знаков и обрабатывает предложения покупки для четырёхсимвольных имён.
  В NameLume длина 4 — только поиск коллекционных вариантов, без обещания регистрации.
  Дополнительно генератор консервативно исключает двойные подчёркивания.
* [Коллекционное имя](https://core.telegram.org/api/fragment) может быть куплено,
  но не назначено или не активировано. Поэтому отсутствие публичного профиля не
  доказывает, что имя свободно. Ссылка вида https://fragment.com/username/example
  соответствует [переходу из клиента Android](https://github.com/DrKLO/Telegram/blob/master/TMessagesProj/src/main/java/org/telegram/ui/ChangeUsernameActivity.java#L649);
  это **не** подтверждение наличия лота, аукциона или цены.

## Что обращается к сети

Генератор, хеширование, подсчёт баллов и пакетная обработка TXT работают локально.
Только при явной проверке конкретного имени загружается
[getChat](https://core.telegram.org/bots/api#getchat) по @username. Подтверждением
служат тип channel либо supergroup и точное совпадение username или active_usernames
в [ChatFullInfo](https://core.telegram.org/bots/api#chatfullinfo) без учёта регистра.
Ответ не говорит, обычное это имя или коллекционное. В остальных случаях статус
неизвестен. Проверка не сканирует профили людей и не парсит HTML.

Один процесс: одновременно не более одной проверки, не чаще раза в секунду суммарно,
раза в пять секунд на пользователя, положительный кеш на 30 секунд.
Тайм-аут 5 секунд. При [retry_after](https://core.telegram.org/bots/api#responseparameters)
проверки приостанавливаются на срок, указанный Telegram. Автоповтора нет.

