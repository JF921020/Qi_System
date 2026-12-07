from django.conf import settings
from django.db import IntegrityError, models, router, transaction
from django.utils import timezone

from .identifiers import generate_public_id


class PlatformUser(models.Model):
    """Platform identity created on the first AD sign-in; every active account can use all features."""

    # NULL keeps the unique constraint usable for rows without an email.
    email = models.EmailField("信箱", unique=True, null=True, blank=True)
    username = models.CharField("使用者名稱", max_length=150, unique=True)
    public_id = models.CharField("平台使用者 ID", max_length=187, unique=True, editable=False)
    # Left over from the retired Google sign-in; kept so old rows and their history links survive.
    google_sub = models.CharField("Google 帳號識別碼", max_length=255, unique=True, null=True, blank=True,
                                  editable=False)
    # Unused (left over from a trial of AD sign-in); kept so the column and old rows survive.
    ad_username = models.CharField("AD 帳號", max_length=150, unique=True, null=True, blank=True, editable=False)
    is_active = models.BooleanField("啟用", default=True)
    # Reserved for finer permissions later; not checked now (see permissions.py).
    can_manage_ic = models.BooleanField("IC 資料管理", default=False)
    can_manage_history = models.BooleanField("歷史數據管理", default=False)
    # Django sessions still require auth.User; it is an internal mapping only, never logged in by password.
    auth_user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                    related_name="platform_user", editable=False)
    created_at = models.DateTimeField("建立時間", auto_now_add=True)
    last_login_at = models.DateTimeField("最後登入", null=True, blank=True, editable=False)

    class Meta:
        db_table = "accounts_platform_user"
        ordering = ("id",)
        verbose_name = verbose_name_plural = "平台使用者"

    def __str__(self):
        return f"{self.username} <{self.email}>" if self.email else self.username

    @property
    def login_method(self):
        return "AD" if self.ad_username else "Google（已停用）" if self.google_sub else "—"

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower() or None
        if self._state.adding and not self.public_id:
            verified_at = self.last_login_at or timezone.now()
            database = kwargs.get("using") or router.db_for_write(type(self), instance=self)
            accounts = type(self).objects.using(database)
            for _ in range(10):
                self.public_id = generate_public_id(verified_at)
                if accounts.filter(public_id__iexact=self.public_id).exists():
                    continue
                try:
                    # A savepoint keeps the login transaction usable after a collision.
                    with transaction.atomic(using=database):
                        super().save(*args, **kwargs)
                    break
                except IntegrityError:
                    if not accounts.filter(public_id__iexact=self.public_id).exists():
                        raise
            else:
                raise IntegrityError("Unable to allocate a unique platform user ID after 10 attempts.")
        else:
            super().save(*args, **kwargs)
        self.sync_auth_user()

    def sync_auth_user(self):
        """Mirror the active flag and email onto the internal Django account (never staff)."""
        is_staff = False
        type(self.auth_user).objects.filter(pk=self.auth_user_id).update(
            is_active=self.is_active, is_staff=is_staff, email=self.email or "",
        )
        self.auth_user.is_active, self.auth_user.is_staff, self.auth_user.email = (
            self.is_active, is_staff, self.email or "")


def platform_user_of(user):
    """Return the PlatformUser for request.user, or None for guests and legacy accounts."""
    return getattr(user, "platform_user", None) if getattr(user, "is_authenticated", False) else None
