"""add the Console's chat log: sessions, events and turn usage

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa

from openspec_ui.db.models import UTCDateTime


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def _common():
    return [sa.Column('id', sa.Uuid(), primary_key=True),
            sa.Column('user_id', sa.String(), nullable=False),
            sa.Column('workspace_id', sa.String(), nullable=False)]


def upgrade() -> None:
    op.create_table('chat_session', *_common(),
                    sa.Column('repo', sa.String(), nullable=False),
                    sa.Column('agent_session_id', sa.String(), nullable=True),
                    sa.Column('closed', sa.Boolean(), nullable=False),
                    sa.Column('created_at', UTCDateTime(), nullable=False),
                    sa.Column('updated_at', UTCDateTime(), nullable=False))
    op.create_index('ix_chat_session_workspace_id', 'chat_session', ['workspace_id'])
    op.create_index('ix_chat_session_repo', 'chat_session', ['repo'])
    op.create_table('chat_event', *_common(),
                    sa.Column('session_id', sa.Uuid(), sa.ForeignKey('chat_session.id'), nullable=False),
                    sa.Column('repo', sa.String(), nullable=False),
                    sa.Column('seq', sa.Integer(), nullable=False),
                    sa.Column('kind', sa.String(), nullable=False),
                    sa.Column('payload', sa.JSON(), nullable=False),
                    sa.Column('created_at', UTCDateTime(), nullable=False))
    op.create_index('ix_chat_event_session_id', 'chat_event', ['session_id'])
    op.create_table('chat_turn', *_common(),
                    sa.Column('session_id', sa.Uuid(), sa.ForeignKey('chat_session.id'), nullable=False),
                    sa.Column('repo', sa.String(), nullable=False),
                    sa.Column('change_name', sa.String(), nullable=True),
                    sa.Column('phase', sa.String(), nullable=False),
                    sa.Column('runner', sa.String(), nullable=False),
                    sa.Column('status', sa.String(), nullable=False),
                    sa.Column('duration_ms', sa.Integer(), nullable=False),
                    sa.Column('input_tokens', sa.Integer(), nullable=True),
                    sa.Column('output_tokens', sa.Integer(), nullable=True),
                    sa.Column('cache_read_tokens', sa.Integer(), nullable=True),
                    sa.Column('cache_write_tokens', sa.Integer(), nullable=True),
                    sa.Column('created_at', UTCDateTime(), nullable=False))
    op.create_index('ix_chat_turn_session_id', 'chat_turn', ['session_id'])
    op.create_index('ix_chat_turn_repo', 'chat_turn', ['repo'])


def downgrade() -> None:
    for table in ('chat_turn', 'chat_event', 'chat_session'):
        op.drop_table(table)
