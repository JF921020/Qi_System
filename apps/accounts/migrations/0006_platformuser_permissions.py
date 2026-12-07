from django.db import migrations, models


def keep_existing_managers(apps, schema_editor):
    """Before this change every active account was a manager: keep their abilities as explicit permissions.

    Afterwards only the top administrator (superuser) is staff; everyone else's rights come from the flags.
    """
    database = schema_editor.connection.alias
    Account = apps.get_model("accounts", "PlatformUser")
    User = apps.get_model("auth", "User")
    Account.objects.using(database).filter(is_active=True, auth_user__is_superuser=False).update(
        can_manage_ic=True, can_manage_history=True)
    accounts = Account.objects.using(database).values("auth_user_id")
    User.objects.using(database).filter(pk__in=accounts, is_superuser=False).update(is_staff=False)


class Migration(migrations.Migration):
    """AD-only sign-in: feature permissions granted per user by the top administrator."""

    dependencies = [
        ("accounts", "0005_platformuser_ad_username"),
    ]

    operations = [
        migrations.AddField(
            model_name="platformuser",
            name="can_manage_ic",
            field=models.BooleanField(default=False, verbose_name="IC 資料管理"),
        ),
        migrations.AddField(
            model_name="platformuser",
            name="can_manage_history",
            field=models.BooleanField(default=False, verbose_name="歷史數據管理"),
        ),
        migrations.RunPython(keep_existing_managers, migrations.RunPython.noop),
    ]
