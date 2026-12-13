from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("registry", "0002_manufacturer_registered_on_and_more")]
    operations = [
        migrations.CreateModel(
            name="ReferenceEntry",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("category", models.CharField(max_length=24)),
                ("source_code", models.CharField(max_length=160)),
                ("label", models.CharField(max_length=500)),
                ("values", models.JSONField(default=list)),
                ("search_text", models.TextField(blank=True)),
            ],
            options={
                "ordering": ["label", "source_code"],
                "constraints": [models.UniqueConstraint(fields=["category", "source_code"], name="registry_ref_category_code")],
                "indexes": [models.Index(fields=["category", "label"], name="registry_ref_cat_label")],
            },
        )
    ]
