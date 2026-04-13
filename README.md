# Async Payments Service

Решение тестового задания на асинхронный микросервис процессинга платежей.

## Что реализовано

- `POST /api/v1/payments` для создания платежа
- `GET /api/v1/payments/{payment_id}` для получения статуса и деталей
- статический API-ключ через заголовок `X-API-Key`
- идемпотентность через обязательный заголовок `Idempotency-Key`
- `payments` и `outbox` таблицы + Alembic миграция
- outbox publisher внутри API-сервиса
- один consumer на RabbitMQ/FastStream
- эмуляция внешнего шлюза: задержка `2-5` секунд, успех `90%`, ошибка `10%`
- webhook уведомления с `3` попытками и экспоненциальной задержкой
- `payments.dlq` для сообщений, которые не удалось доставить после всех попыток
- Docker-окружение с `postgres`, `rabbitmq`, `api`, `consumer`

## Архитектурные решения под критерии оценки

- **Outbox pattern**: API в одной транзакции сохраняет платеж и outbox-событие. Публикация в RabbitMQ происходит асинхронно отдельным циклом, поэтому потеря события между commit и publish не происходит.
- **Идемпотентность**: на `idempotency_key` стоит уникальное ограничение, повторный запрос возвращает уже существующий платеж.
- **Один consumer**: обработчик читает событие из `payments.new`, выполняет процессинг, обновляет БД и отправляет webhook.
- **Retry + DLQ**: ошибки webhook отправки повторяются с backoff `1s`, `2s`, `4s`; после этого сообщение публикуется в `payments.dlq`.
- **Чистота кода**: решение намеренно компактное, без лишних абстракций, но с разделением на API, БД, схемы, messaging и consumer.

## Запуск

```bash
docker compose up --build
```

После запуска:

- API: `http://localhost:8000`
- RabbitMQ UI: `http://localhost:15672`
- RabbitMQ login/password: `guest / guest`

## Пример создания платежа

```bash
curl -X POST "http://localhost:8000/api/v1/payments" \
  -H "Content-Type: application/json" \
  -H "X-API-Key: super-secret-api-key" \
  -H "Idempotency-Key: payment-001" \
  -d '{
    "amount": "1499.99",
    "currency": "RUB",
    "description": "Оплата подписки",
    "metadata": {
      "user_id": "42",
      "plan": "pro"
    },
    "webhook_url": "https://webhook.site/your-id"
  }'
```

Пример ответа:

```json
{
  "payment_id": "6f38de14-33da-4ff4-9bd5-518cb76863b8",
  "status": "pending",
  "created_at": "2026-04-09T12:00:00.000000Z"
}
```

## Пример получения платежа

```bash
curl "http://localhost:8000/api/v1/payments/6f38de14-33da-4ff4-9bd5-518cb76863b8" \
  -H "X-API-Key: super-secret-api-key"
```

## Что отправляется в webhook

```json
{
  "payment_id": "6f38de14-33da-4ff4-9bd5-518cb76863b8",
  "amount": "1499.99",
  "currency": "RUB",
  "description": "Оплата подписки",
  "metadata": {
    "user_id": "42",
    "plan": "pro"
  },
  "status": "succeeded",
  "webhook_url": "https://webhook.site/your-id",
  "created_at": "2026-04-09T12:00:00.000000Z",
  "processed_at": "2026-04-09T12:00:04.000000Z"
}
```

## Структура

```text
app/
  config.py
  consumer.py
  db.py
  main.py
  messaging.py
  models.py
  schemas.py
  security.py
  migrate.py
alembic/
  env.py
  versions/
```
