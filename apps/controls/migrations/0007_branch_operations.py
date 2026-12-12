from django.db import migrations, models
import django.db.models.deletion
from django.conf import settings


class Migration(migrations.Migration):
    dependencies = [("controls", "0006_permit_kind"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.AddField(model_name="branch", name="is_closed", field=models.BooleanField("مغلق إداريًا", default=False)),
        migrations.AddField(model_name="branch", name="closure_reason", field=models.TextField("سبب الإغلاق", blank=True)),
        migrations.AddField(model_name="branch", name="closed_at", field=models.DateTimeField("تاريخ الإغلاق", null=True, blank=True)),
        migrations.AddField(model_name="branch", name="closed_by", field=models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=django.db.models.deletion.PROTECT, null=True, blank=True, related_name="+", verbose_name="المسؤول عن الإغلاق")),
        migrations.CreateModel(
            name="BranchMessage",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("subject", models.CharField("الموضوع", max_length=150)),
                ("body", models.TextField("المحتوى", max_length=5000)),
                ("created", models.DateTimeField(auto_now_add=True)),
                ("author", models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=django.db.models.deletion.PROTECT, verbose_name="المستخدم")),
                ("sender", models.ForeignKey("controls.branch", on_delete=django.db.models.deletion.PROTECT, related_name="outgoing_messages", verbose_name="الفرع المرسل")),
                ("recipient", models.ForeignKey("controls.branch", on_delete=django.db.models.deletion.PROTECT, null=True, blank=True, related_name="incoming_messages", verbose_name="الفرع المستلم")),
            ],
            options={"ordering": ["-created", "-id"]},
        ),
        migrations.AddConstraint(model_name="branchmessage", constraint=models.CheckConstraint(condition=models.Q(recipient__isnull=True) | ~models.Q(sender=models.F("recipient")), name="different_message_branches")),
    ]
