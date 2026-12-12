from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("controls", "0005_grant_dispatch")]
    operations = [
        migrations.AddField(model_name="permit", name="kind", field=models.CharField("نوع الطلب", max_length=10, choices=[("sale", "نقل بضاعة مباعة"), ("return", "رجوع بضاعة إلى الشركة")], default="sale")),
        migrations.AddField(model_name="permit", name="original_invoice", field=models.CharField("مرجع فاتورة البيع الأصلية", max_length=64, blank=True)),
        migrations.AddField(model_name="permit", name="return_reason", field=models.TextField("سبب رجوع البضاعة", blank=True)),
    ]
