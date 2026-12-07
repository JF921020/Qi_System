from django.conf import settings

STATIC_DIRS = [settings.BASE_DIR / "apps" / app / "static" for app in ("main", "ICmanage")]


def asset_version(request):
    """Cache-busting value for CSS/JS: changes whenever any static file is edited or deployed."""
    files = (path for directory in STATIC_DIRS for path in directory.rglob("*") if path.suffix in (".css", ".js"))
    return {"asset_version": max((path.stat().st_mtime_ns for path in files), default=0)}
