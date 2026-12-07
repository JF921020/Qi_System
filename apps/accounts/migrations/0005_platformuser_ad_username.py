from django.db import migrations, models


class Migration(migrations.Migration):
    """AD sign-in: accounts may have an AD account instead of a Google identity and email."""

    dependencies = [
        ("accounts", "0004_remove_platformuser_role"),
    ]

    operations = [
        migrations.AddField(
            model_name="platformuser",
            name="ad_username",
            field=models.CharField(blank=True, editable=False, max_length=150, null=True, unique=True,
                                   verbose_name="AD 帳號"),
        ),
        migrations.AlterField(
            model_name="platformuser",
            name="google_sub",
            field=models.CharField(blank=True, editable=False, max_length=255, null=True, unique=True,
                                   verbose_name="Google 帳號識別碼"),
        ),
        migrations.AlterField(
            model_name="platformuser",
            name="email",
            field=models.EmailField(blank=True, max_length=254, null=True, unique=True, verbose_name="信箱"),
        ),
    ]
