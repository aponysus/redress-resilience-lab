import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Destination(Base):
    __tablename__ = "destinations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(sa.Text(), nullable=False, unique=True)
    url: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.text("now()"),
        nullable=False,
    )


class Event(Base):
    __tablename__ = "events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    destination_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("destinations.id"),
        nullable=False,
    )
    source: Mapped[str] = mapped_column(sa.Text(), nullable=False)
    payload: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=sa.text("'{}'::jsonb"),
    )
    headers: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=sa.text("'{}'::jsonb"),
    )
    status: Mapped[str] = mapped_column(
        sa.Text(),
        nullable=False,
        default="PENDING",
        server_default=sa.text("'PENDING'"),
    )
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.text("now()"),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.text("now()"),
        onupdate=sa.func.now(),
        nullable=False,
    )
    available_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True),
        server_default=sa.text("now()"),
        nullable=False,
    )
    next_attempt_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=True,
    )
    attempt_count: Mapped[int] = mapped_column(
        sa.Integer(),
        nullable=False,
        default=0,
        server_default=sa.text("0"),
    )
    last_attempt_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=True,
    )
    last_error_class: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    last_error_summary: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    terminal_stop_reason: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    lease_owner: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        sa.DateTime(timezone=True),
        nullable=True,
    )


class Attempt(Base):
    __tablename__ = "attempts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        sa.ForeignKey("events.id"),
        nullable=False,
    )
    attempt: Mapped[int] = mapped_column(sa.Integer(), nullable=False)
    started_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(sa.Integer(), nullable=True)
    redress_event: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    error_class: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    stop_reason: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    cause: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    sleep_s: Mapped[float | None] = mapped_column(sa.Float(), nullable=True)
    http_status: Mapped[int | None] = mapped_column(sa.Integer(), nullable=True)
    exception_type: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
    summary: Mapped[str | None] = mapped_column(sa.Text(), nullable=True)
