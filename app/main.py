import asyncio
from contextlib import asynccontextmanager, suppress
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import dispose_engine, get_session
from app.messaging import PAYMENTS_ROUTING_KEY, create_broker, declare_topology, run_outbox_publisher
from app.models import OutboxEvent, Payment
from app.schemas import (
    PaymentAcceptedResponse,
    PaymentCreateRequest,
    PaymentResponse,
    build_payment_accepted_response,
    build_payment_response,
)
from app.security import require_api_key


@asynccontextmanager
async def lifespan(_: FastAPI):
    broker = create_broker()
    await broker.start()
    await declare_topology(broker)

    stop_event = asyncio.Event()
    outbox_task = asyncio.create_task(run_outbox_publisher(broker, stop_event))

    try:
        yield
    finally:
        stop_event.set()
        outbox_task.cancel()
        with suppress(asyncio.CancelledError):
            await outbox_task
        await broker.close()
        await dispose_engine()


app = FastAPI(
    title="Async Payments Service",
    version="1.0.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=lifespan,
)


@app.post(
    "/api/v1/payments",
    response_model=PaymentAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_api_key)],
)
async def create_payment(
    payload: PaymentCreateRequest,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
    session: AsyncSession = Depends(get_session),
) -> PaymentAcceptedResponse:
    existing_payment = await session.scalar(
        select(Payment).where(Payment.idempotency_key == idempotency_key)
    )
    if existing_payment is not None:
        return build_payment_accepted_response(existing_payment)

    payment = Payment(
        id=uuid4(),
        amount=payload.amount,
        currency=payload.currency,
        description=payload.description,
        payment_metadata=payload.metadata,
        idempotency_key=idempotency_key,
        webhook_url=str(payload.webhook_url),
    )
    outbox_event = OutboxEvent(
        id=uuid4(),
        aggregate_id=payment.id,
        event_name="payment.created",
        routing_key=PAYMENTS_ROUTING_KEY,
        payload={"payment_id": str(payment.id)},
    )

    session.add(payment)
    session.add(outbox_event)

    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing_payment = await session.scalar(
            select(Payment).where(Payment.idempotency_key == idempotency_key)
        )
        if existing_payment is None:
            raise
        return build_payment_accepted_response(existing_payment)

    return build_payment_accepted_response(payment)


@app.get(
    "/api/v1/payments/{payment_id}",
    response_model=PaymentResponse,
    dependencies=[Depends(require_api_key)],
)
async def get_payment(
    payment_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> PaymentResponse:
    payment = await session.get(Payment, payment_id)
    if payment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Payment not found",
        )

    return build_payment_response(payment)
