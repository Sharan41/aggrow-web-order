"""add outbound_messages (WhatsApp / SMS delivery log)

Revision ID: 0009_add_outbound_messages
Revises: 0008_add_admin_reviewer
Create Date: 2026-12-28

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009_add_outbound_messages"
down_revision: Union[str, None] = "0008_add_admin_reviewer"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "outbound_messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("channel", sa.String(length=20), nullable=False),
        sa.Column("provider", sa.String(length=20), nullable=False),
        sa.Column("event", sa.String(length=50), nullable=False),
        sa.Column("template", sa.String(length=100), nullable=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="SET NULL"), nullable=True),
        sa.Column("to_number", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("provider_message_id", sa.String(length=128), nullable=True),
        sa.Column("error_code", sa.String(length=32), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_outbound_messages_user_id", "outbound_messages", ["user_id"])
    op.create_index("ix_outbound_messages_order_id", "outbound_messages", ["order_id"])
    op.create_index("ix_outbound_messages_provider_message_id", "outbound_messages", ["provider_message_id"])


def downgrade() -> None:
    op.drop_index("ix_outbound_messages_provider_message_id", table_name="outbound_messages")
    op.drop_index("ix_outbound_messages_order_id", table_name="outbound_messages")
    op.drop_index("ix_outbound_messages_user_id", table_name="outbound_messages")
    op.drop_table("outbound_messages")
