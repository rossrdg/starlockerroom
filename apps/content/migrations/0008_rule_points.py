from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):
    """Slice 8d: where each point of a rule sits on its picture, in per cent.

    The points are rebuilt by every load_content, so the 0 given to rows already
    there lives only until the next load; the model itself has no default.
    """

    dependencies = [
        ("content", "0007_weekly_rule"),
    ]

    operations = [
        migrations.AddField(
            model_name="rulepoint",
            name="x",
            field=models.DecimalField(decimal_places=2, default=Decimal(0), max_digits=5),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="rulepoint",
            name="y",
            field=models.DecimalField(decimal_places=2, default=Decimal(0), max_digits=5),
            preserve_default=False,
        ),
    ]
