from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("registry", "0003_referenceentry")]
    operations = [
        migrations.CreateModel(
            name="ReferenceSyncState",
            fields=[
                ("id", models.PositiveSmallIntegerField(default=1, editable=False, primary_key=True, serialize=False)),
                ("remote_digest", models.CharField(blank=True, default="", max_length=64)),
                ("dirty", models.BooleanField(default=False)),
                ("last_synced", models.DateTimeField(blank=True, null=True)),
                ("last_checked", models.DateTimeField(blank=True, null=True)),
                ("last_error", models.CharField(blank=True, default="", max_length=200)),
            ],
        )
    ]
