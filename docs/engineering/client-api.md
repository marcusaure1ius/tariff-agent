# Как подключить своё приложение к Тарифному радару

Версия контракта `/v1`. На стенде нужен личный вход по приглашению. Откройте «Профиль и доступ → Ключи для интеграций». Перейдите по ссылке «Схема API в Swagger». Спецификация доступна на том же узле по `/v1/openapi.json`. В ней только клиентские операции. Из браузера с личной сессией можно открыть описание, для вызова методов нужен ключ. В Swagger нажмите Authorize и вставьте ключ без префикса. После перезагрузки страницы его придётся ввести заново.

| Задача | Ключ | Методы |
| --- | --- | --- |
| Построить свою панель | Data API | `GET /v1/directory`, `/tariffs`, `/changes`, `/news` и `POST /v1/indices`, `/placements` |
| Задать вопрос или запустить исследование | Agent API | Чтение данных, `POST /v1/responses` и `GET /v1/responses/{response_id}` |
| Подключить ассистента | MCP | Streamable HTTP по `/v1/mcp`. Инструменты только для чтения |

Скопируйте ключ один раз в хранилище секретов приложения. Для каждой интеграции создайте свой ключ. Заголовок `Authorization: Bearer <ключ>` передавайте по HTTPS с сервера своего приложения. Не помещайте его в код фронтенда, адрес, параметры запроса или журнал. Протокол передачи описан в [RFC 6750](https://www.rfc-editor.org/rfc/rfc6750.html). В Радаре это собственные отзывные ключи, выдача OAuth не реализована.

Действие ключа можно ограничить часом, сутками, неделей или 30 днями. У сотрудника может быть до 12 активных ключей. При смене пароля, исключении из команды или отключении учётной записи система отзывает ключи. При остановке исследования после отзыва доступа уже выполненная работа остаётся в личном пространстве владельца. Код ответа 401 означает, что ключ отсутствует или недействителен. Код 403 означает отсутствие прав. Для повтора после 429 соблюдайте `Retry-After`. Один экземпляр API допускает до 60 запросов за минутное окно по каждому ключу. Для нескольких реплик потребуется общий счётчик.

## Как построить строку матрицы

В примерах переменная `RADAR_API_URL` содержит адрес тестового узла с окончанием `/v1`. Параметры берутся из окружения, адрес узла определяет администратор. Пример на Python находит путь по идентификатору операции в OpenAPI.

```python
import os
import httpx

base = os.environ["RADAR_API_URL"].rstrip("/")
query = dict(bank="bspb", plan="Деловой.Мобильный", service="person",
             region="Москва", segment="ЮЛ", as_of="2027-01-01")
with httpx.Client(headers={"Authorization": "Bearer " + os.environ["RADAR_DATA_KEY"]},
                  timeout=45, follow_redirects=False) as api:
    spec = api.get(base + "/openapi.json").raise_for_status().json()
    url = next(path for path, verbs in spec["paths"].items()
               if verbs.get("get", {}).get("operationId") == "tariffs")
    page = api.get(base + url, params=query).raise_for_status().json()
    for row in page["items"]:
        proof = row["evidence"]
        print(row["plan"], row["amount"], row["unit"], row["valid_from"],
              row["valid_to"], row["freshness"], proof["source"], proof["locator"])
    print("Пробелы", page["gap_count"])
```

`directory` содержит коды 20 банков, услуг, направлений и 12 портретов. Параметр `plan` задаёт полное название пакета. Все даты проверяем по Москве. При конфликте первенство у применимой редакции официального сборника. Если конфликт не разрешён, данные о спорном условии попадают в `gaps` без суммы. Список причин содержит первые `limit` примеров. Для подтверждённых строк возвращается `status=verified`, об устаревании отдельно сообщает `freshness=stale`. Если нет сведений о наблюдении, возвращается `unknown`. `null` не означает нулевую цену. Строковые денежные значения читайте как Decimal. Единицы указаны отдельно. Не складывайте проценты с рублями. При постраничном чтении передавайте `next_offset` в `offset`, пока он не станет `null`. На одну страницу приходится до 100 строк. Во время обновления состав может измениться, для приёмки сверяйте отпечатки документов.

Для истории изменений задайте `start` и `end`. Для новостей можно указать `topic` и `product`. Новость сохраняет статус сигнала. Для индексов задайте портрет, регион, банки и период до 366 дней. Выбранная точка снабжена документами. Отсутствующие дни не заполняются прошлой ценой. Параметры накоплений совпадают со сценарием на панели. Сопоставимый доход возвращается только при `comparable=true`. Непроверенные и учебные примеры не участвуют в ранжировании.

## Как получить ответ через OpenAI SDK

Проверена часть интерфейса [Responses](https://developers.openai.com/api/reference/resources/responses/methods/create) в Python SDK `openai==3.68.0`. В `base_url` укажите адрес Радара. Секрет интеграции не даёт доступа к поставщику моделей.

```python
from openai import OpenAI
from pydantic import BaseModel
import time

class Price(BaseModel):
    amount: str | None
    unit: str
    status: str

class Answer(BaseModel):
    total: int
    items: list[Price]

with OpenAI(base_url=base, api_key=os.environ["RADAR_AGENT_KEY"]) as sdk:
    params = dict(input="Покажи подтверждённые условия", metadata=query, model="radar-local")
    print(sdk.responses.create(**params, store=False).output_text)
    print(sdk.responses.parse(**params, text_format=Answer, store=False).output_parsed)
    job = sdk.responses.create(**params, background=True, text={"format": {"type": "json_object"}})
    for _ in range(60):
        if job.status not in {"queued", "in_progress"}:
            break
        time.sleep(2)
        job = sdk.responses.retrieve(job.id)
    if job.status == "completed":
        print(job.output_text)
    else:
        print(job.id, job.status, job.error)
```

`input` принимает строку или одно сообщение пользователя с текстовыми частями. Для точной строки используйте фильтры Data API в `metadata`. Значения передаются строками. `resource` выбирает `tariffs`, `news` или `changes`. В отсутствие фильтров локальный анализ вопроса выбирает инструменты по темам и упоминанию банка. Для нескольких банков используйте запрос по рынку либо отдельные запросы с фильтрами. Уточнение даты и пакета свободным текстом не гарантирует точное совпадение.

- `radar-local` работает без внешней модели. Синхронно читает один ресурс, в фоне может проверить несколько.
- `radar-agent` доступен с `background=true`. При включённой проверенной модели агент выбирает порядок чтения инструментов. При её отказе переходит к локальной очереди. Текст вопроса может уйти настроенному поставщику. Отправляйте только разрешённые для внешней обработки сведения.
- Форматы `text`, `json_object` и ограниченный [строгий JSON Schema](https://developers.openai.com/api/docs/guides/structured-outputs) проецируют опубликованные поля. `items` и `total` относятся к первому инструменту, его имя хранится в `resource`. Весь набор возвращается под ключами `tariffs`, `changes`, `news` в зависимости от запроса. `summary`, `local`, `partial` и `notice` объясняют результат. Схема задаёт объект со всеми обязательными полями и `additionalProperties=false`. Допустимы простые типы, массивы, вложенные объекты, локальные определения и `anyOf` для nullable. Удалённые ссылки, шаблоны, рекурсия, произвольные новые факты, обработка изображений, передача инструментов клиентом и стриминг не поддерживаются.
- Для [фонового режима](https://developers.openai.com/api/docs/guides/background) требуется сохранение. Результат доступен исходному ключу до 24 часов, пока ключ действителен. Сами исследования остаются в личной истории. При `store=false` синхронный запрос не оставляет сохранённого ответа. Лимит составляет 500 сохранённых ответов на сотрудника за сутки, до пяти одновременных исследований, 64 КиБ на вход и 512 КиБ текста на выход. Укажите `Idempotency-Key` при повторе сохранённого запроса. При смене параметров тот же ключ вернёт 409.
- Используйте `queued`, `in_progress`, `completed`, `failed` и `cancelled` для отображения статуса. При ошибке проверьте `error.message`. Запрос с неподдерживаемым параметром завершается ошибкой 400. Неверные фильтры в Data API дают 422.

## Как подключить внешний ассистент

Сервер использует `mcp==2.3.0`. Проверены [современное подключение](https://modelcontextprotocol.io/specification/2026-07-28/basic/lifecycle) и [предыдущая версия Streamable HTTP](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports). Не передавайте ключ при переходе на другой узел. Добавляйте заголовок авторизации к каждому запросу.

```python
import asyncio
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

async def main():
    headers = {"Authorization": "Bearer " + os.environ["RADAR_MCP_KEY"]}
    async with httpx2.AsyncClient(headers=headers, follow_redirects=False) as http:
        async with Client(streamable_http_client(base + "/mcp", http_client=http)) as agent:
            print([t.name for t in (await agent.list_tools()).tools])
            result = await agent.call_tool("tariffs", {"query": query})
            if not result.is_error:
                print(result.structured_content)

asyncio.run(main())
```

`tariffs`, `changes`, `news`, `cost_indices` и `placements` принимают один аргумент `query`. Содержимое цитат и новостей нужно трактовать как данные внешней стороны. Настройка входящих источников MCP в самом Радаре остаётся отдельной операцией администратора.

## Приёмка и вход через банк

`tests/test_exchange.py` проверяет конфликт сборников, ключи, OpenAPI, SDK, фоновую работу, права и повторный запуск. `tests/access.mjs` создаёт и отзывает ключ и вызывает метод справочника в Swagger. `uv run python -m qa.check_api <commit>` допускает только изолированную тестовую сборку. Создаёт три краткосрочных ключа, сверяет ячейку F31 со строкой матрицы, проверяет SDK, расчёты и MCP и отзывает ключи. При принудительном прерывании проверьте активные ключи в профиле.

Для перехода на вход через банк подготовлено внутреннее сопоставление уже проверенной пары [issuer и subject](https://openid.net/specs/openid-connect-core-1_0.html#ClaimStability) с существующим пользователем. Открытого метода привязки и доверия к заголовкам прокси нет. `RADAR_SSO_ISSUER` задаёт разрешённый issuer после выбора поставщика. Адаптер банка должен проверить подпись, issuer, аудиторию, срок действия и параметры сеанса по протоколу банка. Привязка требует подтверждения владельца профиля и действия администратора. Внешняя личность не создаёт второго аккаунта и не назначает роли. Привязку и разрешения проверяем отдельно. Сопоставление по одному адресу почты не допускается.
