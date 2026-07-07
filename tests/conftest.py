"""
Shared pytest fixtures.

Fixtures here are auto-discovered by pytest across the entire tests/ directory.
Heavy fixtures (db) are session-scoped where safe; object-level fixtures are
function-scoped (default) so tests don't bleed state into each other.
"""

import pytest

from tests.factories import AdminUserFactory, BatchFactory, StageFactory, UserFactory


@pytest.fixture
def admin_user(db):
    return AdminUserFactory()


@pytest.fixture
def operator_user(db):
    return UserFactory(role="operator")


# ---------------------------------------------------------------------------
# Stages matching the real factory floor
# ---------------------------------------------------------------------------

@pytest.fixture
def stage_boyash(db):
    return StageFactory(code="BOYASH", name="Boyash")


@pytest.fixture
def stage_yuvish(db):
    return StageFactory(code="YUVISH", name="Yuvish")


@pytest.fixture
def stage_ram(db):
    return StageFactory(code="RAM", name="RAM (stenter)")


# ---------------------------------------------------------------------------
# Batches in various states — saves boilerplate in each test
# ---------------------------------------------------------------------------

@pytest.fixture
def pending_batch(db, admin_user):
    """Fresh batch, not yet sent anywhere."""
    return BatchFactory(created_by=admin_user)


@pytest.fixture
def in_transit_batch(db, admin_user, stage_boyash):
    """Batch sent to BOYASH, not yet accepted."""
    return BatchFactory(
        created_by=admin_user,
        status="in_transit",
        current_stage=stage_boyash,
    )


@pytest.fixture
def in_stage_batch(db, admin_user, stage_boyash):
    """Batch accepted at BOYASH, currently being processed."""
    return BatchFactory(
        created_by=admin_user,
        status="in_stage",
        current_stage=stage_boyash,
    )
