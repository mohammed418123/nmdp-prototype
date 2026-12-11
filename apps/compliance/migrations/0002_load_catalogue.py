"""تحميل جدول المخالفات والجزاءات من نص اللائحتين، فيصل للنسخ المثبتة دون إعادة تحميل البيانات."""

from django.db import migrations


def load(apps, schema_editor):
    from apps.compliance.catalogue import load_catalogue

    load_catalogue(apps.get_model("compliance", "PenaltyRule"))


class Migration(migrations.Migration):
    dependencies = [("compliance", "0001_initial")]
    operations = [migrations.RunPython(load, migrations.RunPython.noop)]
