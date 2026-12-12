from django.db import migrations


def forward(apps, schema_editor):
    from apps.docs.seed import seed
    seed(apps.get_model("docs", "DocType"))


class Migration(migrations.Migration):
    dependencies = [("docs", "0001_initial"), ("control", "0002_seed")]
    operations = [migrations.RunPython(forward, migrations.RunPython.noop)]
