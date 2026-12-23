"""Join upstream's 090 migration with this deployment's fork migrations.

Upstream adds 090 (widen_seeded_persona_tools) on top of 089, so with
``dt_merge_089`` the graph has two heads again: upstream's 090 and the fork's
merge.  ``alembic upgrade head`` needs one, so this empty revision merges the
two, as ``dt_merge_089`` did for 089.

090 rewrites the tool sets of the researcher and executive personas only.  The
seeded ``voice`` persona has no set (``tool_allowlist`` is NULL, unrestricted),
so it needs no widening of its own.

The rule ``dt_merge_086`` states still holds.  A new fork migration revises the
single head of the branch it lands on (this revision, until something revises
it), and no ``down_revision`` a database may already be at is ever changed.
When upstream adds a migration on top of 090, add another empty ``dt_merge_*``
revision.

Revision ID: dt_merge_090
Revises: 090, dt_merge_089
Create Date: 2026-12-22
"""

from __future__ import annotations

revision = "dt_merge_090"
down_revision = ("090", "dt_merge_089")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
