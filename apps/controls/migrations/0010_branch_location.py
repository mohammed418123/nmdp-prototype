from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("controls", "0009_network"),
    ]

    operations = [
        migrations.AddField(
            model_name="branch",
            name="lat",
            field=models.FloatField(blank=True, null=True, verbose_name="خط العرض"),
        ),
        migrations.AddField(
            model_name="branch",
            name="lng",
            field=models.FloatField(blank=True, null=True, verbose_name="خط الطول"),
        ),
    ]
