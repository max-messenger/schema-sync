# Go: headless schema sync

Применяй общие headless-правила из common.md. Классифицируй дельту и сразу выполняй необходимые изменения без ожидания подтверждения. Движок обновит schema.yaml и запустит гейты; не скачивай схему и не делай git-операции. При неясности или необходимости новой зависимости запиши failed в файл статуса и объясни причину в отчёте.

## 5. Шаг 3. Классифицировать различия

Разделяем все найденные отличия на две кучи. Это ключевой шаг: в `schema.yaml`
очень много прозы, и наивный diff даёт сотни строк шума.

### НЕ контракт — игнорировать полностью

| Что | Почему |
|---|---|
| `info.version` | служебное поле |
| `info.description`, `info.title`, `info.license` | проза про API |
| `description:` у путей, операций, параметров, полей | текст для документации |
| `summary:` | текст |
| `x-displayName:` | расширение для генераторов доков |
| порядок ключей в маппингах, порядок полей, отступы, переносы строк | не влияет на контракт |
| правки ссылок `https://dev.max.ru/...` в текстах | проза |

### КОНТРАКТ — требует правки кода

| Что | Пример |
|---|---|
| новый/удалённый путь в `paths:` | появился `/chats/{chatId}/link` |
| новый/удалённый HTTP-метод у пути | добавился `patch` у `/messages/{messageId}` |
| новый/удалённый/переименованный параметр | новый query-параметр `notify` |
| изменение `in:` параметра | `query` → `body` |
| изменение `required:` у параметра | стал обязательным |
| изменение типа/формата параметра | `int32` → `int64` |
| новый/изменённый `requestBody` | добавлено поле в тело запроса |
| новый/изменённый `$ref` в `responses` | `SimpleQueryResult` → `ModifyMembersResult` |
| новый компонент в `components.schemas` | `FailedUserDetails` |
| удалённый компонент | — |
| новое/удалённое/переименованное поле схемы | в `Chat` появилось `messages_count` |
| изменение `type`/`format` поля | `string` → `integer` |
| изменение состава `enum` | добавлено значение `clipboard` |
| изменение списка `required` у схемы | поле стало обязательным |
| изменение `nullable` | поле может приходить как `null` |
| изменение `readOnly` | поле только в ответе / теперь и в запросе |
| изменение `allOf`/`oneOf`/`anyOf` | схема стала наследовать другую |
| изменение `discriminator.mapping` | новый `update_type` |
| изменение `items` у массива | сменился тип элемента |

### Если после классификации изменений контракта нет

Код не правим, опиши результат в отчёте и укажи success.

### Спорные случаи

Если отличие нельзя уверенно отнести ни к одной колонке (например, поменялась
структура `oneOf` так, что неясно, изменился ли wire-формат) — отнести к контракту,
но в плане пометить `ТРЕБУЕТ РЕШЕНИЯ ЧЕЛОВЕКА` и описать, в чём неопределённость.
Не додумывать за апстрим.

---

## Правки

### 8.1. Главное правило: библиотека НЕ зеркалит схему 1:1

В `schema.yaml` 133 компонента, в `model/` — в разы меньше типов. Это намеренно:
библиотека агрегирует родственные схемы в один идиоматичный Go-тип. **Прежде чем
создавать новый тип — искать существующий агрегат.**

| В схеме | В коде | Где |
|---|---|---|
| 19+ схем `*Update` (`MessageCreatedUpdate`, `BotStartedUpdate`, …) + `discriminator.mapping` | один `model.Update` + константы `UpdateType` + `updateRaw` + `switch` в `FromRaw()` | `model/update.go`, `model/types.go`, `update.go` |
| ~15 схем `*Attachment` и `*AttachmentRequest` (`PhotoAttachment`, `VideoAttachmentRequest`, …) | один `model.Attachment` + один `model.Payload` + `AttachmentType` | `model/attachment.go`, `model/types.go` |
| 10 схем `*Markup` (`StrongMarkup`, `HeadingMarkup`, `QuoteMarkup`, …) | один `model.Markup` + `MarkupType` | `model/message.go`, `model/types.go` |
| схемы кнопок (`CallbackButton`, `LinkButton`, `OpenAppButton`, `ClipboardButton`, …) | один `model.Button` + `ButtonType` | `model/keyboard.go`, `model/types.go` |
| `bigint`, `UserId`, `ChatId` | `int64` | — |
| `MessageId`, `Url`, `SubscriptionUrl`, `PhotoToken` | `string` | — |
| объект-ответ вида `*Result`, `*List` | отдельный struct в `model/` | `model/response.go`, `model/chat.go`, … |
| `paths.<path>.<method>` с `operationId` | метод на группе (`Bots`, `Chats`, `Messages`, `Comments`, `Subscriptions`, `Upload`) **и** объявление в соответствующем интерфейсе `*API` | `bots.go`/`chats.go`/…, интерфейсы в `bot.go` |
| шаблон пути `/chats/{chatId}/pin` | константа `formatPathChatPin = "/chats/%d/pin"` | `const.go` |
| имя query- или body-параметра | константа `param*` | `const.go` |
| `enum` | `type X string` + блок констант | `model/types.go` |

Создавать отдельный struct на каждую схему — ошибка. Отдельный struct создаётся,
только если агрегата действительно нет (новый ответ эндпоинта, новая сущность).

### 8.2. Соглашения по Go-коду

- Имена полей: CamelCase, аббревиатуры как в существующем коде — `ChatID`, `UserID`,
  `URL`, `Mid`, `Seq`, `VCFInfo`.
- JSON-теги: ровно те имена, что в схеме, в `snake_case`. Тег обязателен для всех
  полей, участвующих в (де)сериализации.
- `,omitempty` — для необязательных полей в request-struct'ах.
- Указатель (`*bool`, `*string`, `*Payload`) — когда нужно отличить «не задано» от
  «нулевое значение», либо когда в схеме `nullable: true`. Смотреть на существующие
  примеры: `ChatPatch.Notify *bool`, `ChatPatch.Icon *Payload`.
- `readOnly: true` → поле только в response-struct'е, в request-struct не добавлять.
- `allOf` → в Go вложить поля обеих частей в один struct (наследования нет). Пример
  в схеме: `ModifyMembersResult = allOf[SimpleQueryResult, {failed_user_ids, ...}]`.
- Формат поля `type: integer, format: int64` → `int64`; `format: int32` → `int32`;
  без `format` → смотреть на соседние поля той же схемы и на смысл (в проекте
  подавляющее большинство целочисленных полей — `int64`).
- `type: number` → `float64` (пример: `Attachment.Latitude`).
- Методы групп имеют signature-стиль: `func (c *Chats) X(ctx context.Context, ...) (res model.Y, err error)`
  с именованными возвращаемыми значениями и вызовом `c.client.raw(ctx, http.MethodX, path, query, body, &res)`.
  Для отправки сообщений/комментариев используется `rawWithRetry` (ретрай на
  `attachment.not.ready`) — смотреть `comments.go`, `messages.go`.
- Оборачивание ошибки: в `Bots` — `fmt.Errorf("GetMyInfo: %w", err)`. Сохранять
  стиль того файла, в который добавляется метод.
- Новые enum-значения добавляются в существующий блок констант, имя константы —
  по образцу (`AttachImage`, `ButtonClipboard`, `MarkupHeading`, `UpdateBotStarted`).

### 8.3. Обновления (updates) — отдельный порядок

Новый `update_type` в `discriminator.mapping` требует **четырёх** правок:

1. `model/types.go` — константа `UpdateXxx UpdateType = "<snake_case из mapping>"`.
2. `update.go` — поле в `updateRaw`, если приходят новые данные (например `BotID`).
3. `update.go` — ветка `case model.UpdateXxx:` в `FromRaw()`, заполняющая
   `model.Update` (и `model.ChatProp` / `model.MessageUpdate`, если применимо).
4. Если у бота должен появиться обработчик — `bot.go` / `bot_handler_test.go`:
   проверить, есть ли в проекте механизм регистрации хендлеров по типу апдейта,
   и добавить по образцу. Если механизм не покрывает новый тип — отметить в отчёте.

Пропуск любого из четырёх пунктов = апдейт приходит, но молча теряет данные.

### 8.4. Что правим — полный объём

| Слой | Файлы | Когда |
|---|---|---|
| Модели | `model/*.go` | любое изменение `components.schemas` |
| Типы и enum | `model/types.go` | новые enum-значения, новые типы-строки |
| Методы клиента | `bots.go`, `chats.go`, `messages.go`, `comments.go`, `subscriptions.go`, `upload.go` | новые/изменённые пути и операции |
| Интерфейсы | `bot.go` (`BotsAPI`, `ChatsAPI`, `MessagesAPI`, `CommentsAPI`, `SubscriptionsAPI`, `UploadAPI`) | **всегда** при добавлении/изменении метода группы |
| Пути и параметры | `const.go` | новые пути, новые имена параметров |
| Маппинг апдейтов | `update.go` | новые/изменённые `*Update` |
| Фикстуры | `stabs/*.json`, `stabs/chats/*.json` | каждый новый/изменённый ответ |
| Тесты | `*_test.go` в корне, `model/*_test.go` | каждый новый/изменённый метод или модель |
| Документация | `docs/*.md` | если изменение затрагивает описанное там поведение (вложения, клавиатуры, команды, апдейты) |
| HTTP-примеры | `http/*.http` | новый эндпоинт → новый запрос в соответствующий файл |
| Эталон | `schema.yaml` | всегда движок копирует эталон после работы агента |

`example/` не правим, если изменение не сломало его сборку (проверяется `go build ./...`).

### 8.5. Тесты и фикстуры

Стиль существующих тестов — воспроизводить его, не изобретать новый:

- `testify/suite`: `func TestChats(t *testing.T) { suite.Run(t, new(chatsTest)) }`,
  тип `chatsTest struct { suite.Suite }`, методы `func (t *chatsTest) TestGetChat()`.
- HTTP поднимается через `httptest.NewServer`, клиент создаётся
  `NewApi(testToken, WithBaseURL(srv.URL))`.
- В хендлере проверять `t.Equal(r.Header.Get(AuthorizationHeader), testToken)`.
- Тело ответа читается из фикстуры: `stabs.ReadFile("stabs/chats/get-chat-by-id.json")`.
- Фикстуры встроены через `//go:embed all:stabs` в `main_test.go` — **регистрировать
  новые файлы не нужно**, достаточно положить их в `stabs/`.
- Константы `testToken`, `testSecret` — в `main_test.go`, не выдумывать свои.
- Для апдейтов существует парный набор фикстур: `stabs/update_<type>.json` и
  `stabs/webhook_<type>.json`. Новый тип апдейта → обе фикстуры, по образцу.
- Имена фикстур — kebab-case по назначению (`get-chat-by-id.json`, `chat-path-result.json`).

Минимальный набор на одно изменение контракта: фикстура ответа + тест, который
декодирует её в новую/изменённую модель и сравнивает с ожидаемым значением через
`t.Equal`. Если добавлен метод клиента — тест вызывает его через `httptest` и
проверяет и путь/метод запроса, и декодирование ответа.

### 8.6. Политика ломающих изменений

Правило: **следуем намерению апстрима, а не догадке.**

- В схеме у поля/операции стоит `deprecated: true` → в Go помечаем
  `// Deprecated: <причина и замена>`, но **не удаляем**.
- Апстрим удалил поле/эндпоинт/значение enum, и `deprecated: true` в истории схемы
  не было → **не удалять из Go**. Оставить как есть, добавить комментарий
  `// Deprecated: удалено из схемы API <версия>` и обязательно вынести в раздел
  плана/отчёта «Требует решения человека» — удаление ломает пользователей `v2`.
- Апстрим переименовал поле → добавить новое поле, старое оставить с
  `// Deprecated:`. Оба с корректными json-тегами.
- Изменение типа существующего поля (`int32` → `int64`, `string` → `object`) →
  править по схеме, но обязательно отметить в отчёте как ломающее.
- В проекте уже есть образцы: `// Deprecated: use PatchCommands` (`Bots.EditMyInfo`),
  `// Deprecated: не поддерживается, всегда используется default` (`model.Intent`),
  `// Deprecated: not allowed` (`DefaultHost`), `// Deprecated: use AddCallBack`.

Никогда не удалять публичный идентификатор молча.

---

