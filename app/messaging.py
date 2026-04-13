import asyncio
from datetime import datetime, timezone

import httpx
from faststream.rabbit import RabbitBroker, RabbitExchange, RabbitQueue
from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal
from app.models import OutboxEvent, Payment
from app.schemas import DeadLetterMessage, build_payment_response

PAYMENTS_EXCHANGE_NAME = "payments"
PAYMENTS_ROUTING_KEY = "payments.new"
PAYMENTS_QUEUE_NAME = "payments.new"
DLQ_EXCHANGE_NAME = "payments.dlx"
DLQ_ROUTING_KEY = "payments.failed"
DLQ_QUEUE_NAME = "payments.dlq"

payments_exchange = RabbitExchange(PAYMENTS_EXCHANGE_NAME, durable=True)
payments_queue = RabbitQueue(PAYMENTS_QUEUE_NAME, durable=True)
dlq_exchange = RabbitExchange(DLQ_EXCHANGE_NAME, durable=True)
dlq_queue = RabbitQueue(DLQ_QUEUE_NAME, durable=True)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def create_broker() -> RabbitBroker:
    return RabbitBroker(
        settings.rabbitmq_url,
        fail_fast=False,
        reconnect_interval=5.0,
    )


async def declare_topology(broker: RabbitBroker) -> None:
    payments_exchange_ref = await broker.declare_exchange(payments_exchange)
    payments_queue_ref = await broker.declare_queue(payments_queue)
    await payments_queue_ref.bind(payments_exchange_ref, routing_key=PAYMENTS_ROUTING_KEY)

    dlq_exchange_ref = await broker.declare_exchange(dlq_exchange)
    dlq_queue_ref = await broker.declare_queue(dlq_queue)
    await dlq_queue_ref.bind(dlq_exchange_ref, routing_key=DLQ_ROUTING_KEY)


async def run_outbox_publisher(broker: RabbitBroker, stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        async with SessionLocal() as session:
            result = await session.execute(
                select(OutboxEvent)
                .where(OutboxEvent.published_at.is_(None))
                .order_by(OutboxEvent.created_at)
                .limit(50)
            )
            events = result.scalars().all()

            for event in events:
                try:
                    await broker.publish(
                        event.payload,
                        exchange=payments_exchange,
                        routing_key=event.routing_key,
                        persist=True,
                        message_id=str(event.id),
                    )
                except Exception as exc:
                    event.attempts += 1
                    event.last_error = str(exc)
                else:
                    event.published_at = utc_now()
                    event.last_error = None

                await session.commit()

        try:
            await asyncio.wait_for(
                stop_event.wait(),
                timeout=settings.outbox_poll_interval_seconds,
            )
        except asyncio.TimeoutError:
            continue


async def deliver_webhook(payment: Payment) -> str | None:
    payload = build_payment_response(payment).model_dump(mode="json")

    try:
        async with httpx.AsyncClient(timeout=settings.webhook_timeout_seconds) as client:
            response = await client.post(payment.webhook_url, json=payload)
            response.raise_for_status()
    except httpx.HTTPError as exc:
        return str(exc)

    return None


async def publish_to_dlq(broker: RabbitBroker, message: DeadLetterMessage) -> None:
    await broker.publish(
        message.model_dump(mode="json"),
        exchange=dlq_exchange,
        routing_key=DLQ_ROUTING_KEY,
        persist=True,
    )
