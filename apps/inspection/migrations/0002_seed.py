from django.db import migrations


def forwards(apps, schema_editor):
    from apps.inspection.seed import seed
    seed(apps.get_model("inspection", "ChecklistTemplate"), apps.get_model("inspection", "ChecklistItem"),
         apps.get_model("compliance", "PenaltyRule"))


class Migration(migrations.Migration):
    dependencies = [("inspection", "0001_initial"), ("compliance", "0002_load_catalogue")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
