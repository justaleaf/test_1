import asyncio
import random
from datetime import datetime, timezone

from faststream import FastStream

from app.db import SessionLocal, dispose_engine
from app.messaging import (
    create_broker,
    declare_topology,
    deliver_webhook,
    payments_exchange,
    payments_queue,
    publish_to_dlq,
)
from app.models import Payment, PaymentStatus
from app.schemas import DeadLetterMessage, PaymentTask

broker = create_broker()


@broker.subscriber(payments_queue, payments_exchange)
async def process_payment(task: PaymentTask) -> None:
    dead_letter: DeadLetterMessage | None = None

    async with SessionLocal() as session:
        payment = await session.get(Payment, task.payment_id)
        if payment is None:
            dead_letter = DeadLetterMessage(
                payment_id=task.payment_id,
                attempt=0,
                reason="Payment not found",
            )
        else:
            if payment.status == PaymentStatus.PENDING:
                await asyncio.sleep(random.randint(2, 5))
                payment.status = (
                    PaymentStatus.SUCCEEDED
                    if random.random() < 0.9
                    else PaymentStatus.FAILED
                )
                payment.processed_at = datetime.now(timezone.utc)
                await session.commit()

            if payment.webhook_delivered_at is not None:
                return

            for attempt in range(payment.webhook_attempts + 1, 4):
                error = await deliver_webhook(payment)
                payment.webhook_attempts = attempt
                payment.last_webhook_error = error

                if error is None:
                    payment.last_webhook_error = None
                    payment.webhook_delivered_at = datetime.now(timezone.utc)
                    await session.commit()
                    return

                await session.commit()

                if attempt < 3:
                    await asyncio.sleep(2 ** (attempt - 1))

            dead_letter = DeadLetterMessage(
                payment_id=payment.id,
                attempt=payment.webhook_attempts,
                reason=payment.last_webhook_error or "Webhook delivery failed",
            )

    if dead_letter is not None:
        await publish_to_dlq(broker, dead_letter)


async def after_startup() -> None:
    await declare_topology(broker)


app = FastStream(
    broker,
    after_startup=[after_startup],
    after_shutdown=[dispose_engine],
)


if __name__ == "__main__":
    asyncio.run(app.run())
