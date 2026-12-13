import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("controls", "0008_correspondence"),
        ("core", "0002_fine_waived_at_violation_assessed_amount_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="branch",
            name="level",
            field=models.CharField(
                choices=[("center", "المركز الرئيسي"), ("branch", "فرع محافظة"), ("office", "مكتب أو منفذ")],
                default="branch",
                max_length=10,
                verbose_name="مستوى الوحدة",
            ),
        ),
        migrations.AddField(
            model_name="branch",
            name="parent",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="children",
                to="controls.branch",
                verbose_name="يتبع",
            ),
        ),
        migrations.CreateModel(
            name="Posting",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "scope",
                    models.CharField(
                        choices=[("unit", "وحدته وما يتبعها"), ("area", "كل وحدات محافظته"), ("national", "كل الجمهورية")],
                        default="unit",
                        max_length=10,
                        verbose_name="نطاق البيانات",
                    ),
                ),
                ("title", models.CharField(blank=True, max_length=120, verbose_name="المسمى الوظيفي")),
                ("reference", models.CharField(max_length=150, verbose_name="مرجع قرار التعيين")),
                (
                    "unit",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="staff",
                        to="controls.branch",
                        verbose_name="جهة العمل",
                    ),
                ),
                (
                    "user",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="posting",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="الموظف",
                    ),
                ),
            ],
            options={"verbose_name_plural": "تعيين الموظفين في الوحدات"},
        ),
        migrations.CreateModel(
            name="Escalation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("number", models.CharField(editable=False, max_length=30, unique=True, verbose_name="الرقم")),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("closure", "إغلاق منشأة"),
                            ("destruction", "إتلاف أدوية"),
                            ("seizure", "ضبط ومصادرة"),
                            ("license", "ترخيص أو استثناء"),
                            ("other", "موضوع آخر"),
                        ],
                        max_length=15,
                        verbose_name="القرار المطلوب",
                    ),
                ),
                ("subject", models.CharField(max_length=150, verbose_name="الموضوع")),
                ("body", models.TextField(max_length=5000, verbose_name="المبررات والتفاصيل")),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("pending", "بانتظار قرار المركز"),
                            ("approved", "معتمد"),
                            ("rejected", "مرفوض"),
                            ("returned", "معاد للاستكمال"),
                        ],
                        default="pending",
                        max_length=10,
                        verbose_name="الحالة",
                    ),
                ),
                ("decided_at", models.DateTimeField(blank=True, null=True, verbose_name="تاريخ القرار")),
                ("decision", models.TextField(blank=True, verbose_name="قرار المركز")),
                ("created", models.DateTimeField(auto_now_add=True)),
                (
                    "author",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="مقدم الطلب",
                    ),
                ),
                (
                    "branch",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="escalations",
                        to="controls.branch",
                        verbose_name="الوحدة الرافعة",
                    ),
                ),
                (
                    "decided_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="صاحب القرار",
                    ),
                ),
                (
                    "site",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="core.establishment",
                        verbose_name="المنشأة المعنية",
                    ),
                ),
            ],
            options={"ordering": ["-created", "-id"], "verbose_name_plural": "طلبات التصعيد للمركز"},
        ),
        migrations.CreateModel(
            name="Circular",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("number", models.CharField(editable=False, max_length=30, unique=True, verbose_name="الرقم")),
                (
                    "kind",
                    models.CharField(
                        choices=[("notice", "تعميم"), ("recall", "قرار سحب"), ("urgent", "تنبيه عاجل")],
                        default="notice",
                        max_length=10,
                        verbose_name="النوع",
                    ),
                ),
                ("title", models.CharField(max_length=150, verbose_name="العنوان")),
                ("body", models.TextField(max_length=5000, verbose_name="النص")),
                ("everyone", models.BooleanField(default=True, verbose_name="لكل الفروع والمكاتب")),
                ("source", models.CharField(blank=True, max_length=60, verbose_name="المرجع")),
                ("created", models.DateTimeField(auto_now_add=True)),
                (
                    "author",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="المصدر",
                    ),
                ),
                (
                    "targets",
                    models.ManyToManyField(
                        blank=True, related_name="circulars", to="controls.branch", verbose_name="الوحدات المستهدفة"
                    ),
                ),
            ],
            options={"ordering": ["-created", "-id"], "verbose_name_plural": "التعاميم والقرارات للفروع"},
        ),
        migrations.CreateModel(
            name="Receipt",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("at", models.DateTimeField(auto_now_add=True)),
                (
                    "circular",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="receipts", to="controls.circular"
                    ),
                ),
                (
                    "unit",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to="controls.branch"
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("circular", "unit"), name="one_receipt_per_unit")
                ],
            },
        ),
    ]
