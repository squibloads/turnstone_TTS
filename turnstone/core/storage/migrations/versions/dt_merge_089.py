"""Join upstream's 087-089 migrations with this deployment's fork migrations.

Upstream adds 087 (drop_coordinator_cap), 088 (files_write_permission) and 089
(audit_resource_index) on top of 086, so with ``dt_merge_086`` the graph has
two heads again: upstream's 089 and the fork's merge.  ``alembic upgrade
head`` needs one, so this empty revision merges the two, as ``dt_merge_086``
did for 086.

The rule ``dt_merge_086`` states still holds.  A new fork migration revises the
single head of the branch it lands on (this revision, until something revises
it), and no ``down_revision`` a database may already be at is ever changed.
When upstream adds a migration on top of 089, add another empty ``dt_merge_*``
revision.

Revision ID: dt_merge_089
Revises: 089, dt_merge_086
Create Date: 2026-12-06
"""

from __future__ import annotations

revision = "dt_merge_089"
down_revision = ("089", "dt_merge_086")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
