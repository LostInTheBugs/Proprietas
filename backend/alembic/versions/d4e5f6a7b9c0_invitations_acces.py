"""Invitation d'accès à la plateforme : table `invitations_acces` (lien d'activation d'un compte).

Revision ID: d4e5f6a7b9c0
Revises: c3d4e5f6a7b9
"""
import sqlalchemy as sa
from alembic import op

revision = "d4e5f6a7b9c0"
down_revision = "c3d4e5f6a7b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "invitations_acces",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("jeton_hash", sa.String(64), nullable=False),
        sa.Column("canal", sa.String(), nullable=False),
        sa.Column("cree_le", sa.DateTime(), nullable=False),
        sa.Column("expire_le", sa.DateTime(), nullable=False),
        sa.Column("utilise_le", sa.DateTime(), nullable=True),
        sa.Column("cree_par_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    )
    op.create_index("ix_invitations_acces_user_id", "invitations_acces", ["user_id"])
    op.create_index("ix_invitations_acces_jeton_hash", "invitations_acces", ["jeton_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_invitations_acces_jeton_hash", table_name="invitations_acces")
    op.drop_index("ix_invitations_acces_user_id", table_name="invitations_acces")
    op.drop_table("invitations_acces")
