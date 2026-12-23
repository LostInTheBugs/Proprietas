"""messages : pièces jointes (liste JSON nom/taille/document_id)

Revision ID: a135b7c2d9e4
Revises: d4e6f8a0b2c1
Create Date: 2026-12-23

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a135b7c2d9e4"
down_revision: Union[str, Sequence[str], None] = "d4e6f8a0b2c1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("messages", schema=None) as batch_op:
        batch_op.add_column(sa.Column("pieces_jointes", sa.Text(), nullable=False, server_default="[]"))


def downgrade() -> None:
    with op.batch_alter_table("messages", schema=None) as batch_op:
        batch_op.drop_column("pieces_jointes")
