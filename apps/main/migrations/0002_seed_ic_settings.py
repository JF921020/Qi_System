from django.db import migrations


class Migration(migrations.Migration):
    """Formerly inserted 12 hard-coded IC settings; IC data now comes only from IC management.

    Kept as a no-op so existing databases and later migrations keep their dependency chain.
    ICmanage 0012 removes the rows this migration used to create.
    """

    dependencies = [("main", "0001_initial")]
    operations = []
