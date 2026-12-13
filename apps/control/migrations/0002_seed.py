from django.db import migrations


def forward(apps, schema_editor):
    from apps.control.seed import ensure_employees, seed
    get = lambda n: apps.get_model("control", n)  # noqa: E731
    seed(get)
    ensure_employees(get, apps.get_model("auth", "User"), apps.get_model("core", "Profile"))


class Migration(migrations.Migration):
    dependencies = [("control", "0001_initial"), ("core", "0002_fine_waived_at_violation_assessed_amount_and_more"), ("auth", "0012_alter_user_first_name_max_length")]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
