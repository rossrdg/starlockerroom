from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("content", "0008_rule_points"),
    ]

    operations = [
        migrations.CreateModel(
            name="Game",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("content_id", models.CharField(max_length=40, unique=True)),
                ("name", models.CharField(max_length=60)),
                ("description", models.CharField(max_length=200)),
                ("day", models.PositiveSmallIntegerField(unique=True)),
                ("rule", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("position", models.PositiveSmallIntegerField()),
                ("checked_by", models.CharField(blank=True, max_length=100)),
                ("checked_on", models.DateField(blank=True, null=True)),
                ("checked_hash", models.CharField(blank=True, max_length=64)),
            ],
            options={
                "verbose_name": "футболна игра",
                "verbose_name_plural": "футболни игри",
                "ordering": ["day"],
            },
        ),
    ]
