"""
factory-boy factories for test fixtures.

Using factories instead of raw Model.objects.create() calls:
- Less boilerplate in each test
- Easy to override only the fields you care about
- SubFactory handles FK relationships automatically
"""

import factory
from factory.django import DjangoModelFactory

from apps.accounts.models import User
from apps.core.models import Batch, Stage


class UserFactory(DjangoModelFactory):
    class Meta:
        model = User
        skip_postgeneration_save = True

    username = factory.Sequence(lambda n: f"user_{n}")
    email = factory.LazyAttribute(lambda obj: f"{obj.username}@example.com")
    password = factory.PostGenerationMethodCall("set_password", "testpass123")
    role = User.Role.OPERATOR
    is_active = True


class AdminUserFactory(UserFactory):
    role = User.Role.ADMIN
    is_staff = True
    is_superuser = True


class StageFactory(DjangoModelFactory):
    class Meta:
        model = Stage

    code = factory.Sequence(lambda n: f"STAGE_{n}")
    name = factory.LazyAttribute(lambda obj: obj.code.title())
    is_active = True


class BatchFactory(DjangoModelFactory):
    class Meta:
        model = Batch

    code = factory.Sequence(lambda n: f"BATCH-{n:04d}")
    customer = "ASHAN"
    color_code = "BC-0007"
    fabric_type = "30/1 KCM SUPREM"
    weight_kg = "17.00"
    status = Batch.Status.PENDING
    current_stage = None
    created_by = factory.SubFactory(AdminUserFactory)
