from django.conf import settings
from django.db import migrations


def deactivate_viewers(apps, schema_editor):
    """The viewer role is gone and every active account is a manager; keep former viewers out of write access."""
    database = schema_editor.connection.alias
    accounts = apps.get_model("accounts", "PlatformUser").objects.using(database)
    viewer_users = list(accounts.filter(role="viewer").values_list("auth_user_id", flat=True))
    User = apps.get_model(settings.AUTH_USER_MODEL)
    User.objects.using(database).filter(pk__in=viewer_users).update(is_active=False, is_staff=False)
    accounts.filter(role="viewer").update(is_active=False)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0003_replace_legacy_public_ids"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(deactivate_viewers, migrations.RunPython.noop),
        migrations.RemoveField(model_name="platformuser", name="role"),
    ]
