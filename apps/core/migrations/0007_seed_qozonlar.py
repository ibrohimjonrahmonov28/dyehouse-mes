from django.db import migrations


def seed_qozonlar(apps, schema_editor):
    Qozon = apps.get_model("core", "Qozon")
    defaults = [
        ("Qozon-50", 50),
        ("Qozon-200", 200),
        ("Qozon-400", 400),
        ("Qozon-500", 500),
        ("Qozon-1000", 1000),
    ]
    for name, capacity in defaults:
        Qozon.objects.get_or_create(name=name, defaults={"capacity_kg": capacity})


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0006_qozon_session"),
    ]

    operations = [
        migrations.RunPython(seed_qozonlar, migrations.RunPython.noop),
    ]
