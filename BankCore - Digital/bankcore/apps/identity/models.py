"""Identity models mapped to docs/schema.sql. JWT/RBAC live here (Phase 4)."""
from __future__ import annotations

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.utils import timezone

from apps.common.fields import UUID36Field, new_uuid


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email: str, password: str | None, **extra):
        if not email:
            raise ValueError("email is required")
        email = self.normalize_email(email).lower()
        extra.setdefault("is_active", True)
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email: str, password: str | None = None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra)

    def create_superuser(self, email: str, password: str | None = None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        if extra.get("is_staff") is not True or extra.get("is_superuser") is not True:
            raise ValueError("superuser must have is_staff=is_superuser=True")
        return self._create_user(email, password, **extra)


class User(AbstractBaseUser):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    email = models.EmailField(max_length=254, unique=True)
    phone = models.CharField(max_length=16, unique=True, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    is_superuser = models.BooleanField(default=False)
    locked_until = models.DateTimeField(null=True, blank=True)
    deactivated_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    class Meta:
        db_table = "users"

    def __str__(self) -> str:
        return self.email

    def save(self, *args, **kwargs):
        if self.email:
            self.email = self.email.lower()
        if self.phone == "":
            self.phone = None
        super().save(*args, **kwargs)

    def has_perm(self, perm: str, obj=None) -> bool:
        return bool(self.is_active and self.is_superuser)

    def has_module_perms(self, app_label: str) -> bool:
        return bool(self.is_active and self.is_superuser)

    def is_locked(self) -> bool:
        return bool(self.locked_until and self.locked_until > timezone.now())

    def is_deactivated(self) -> bool:
        return bool(self.deactivated_at) or not self.is_active


class Role(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "roles"

    def __str__(self) -> str:
        return self.code


class Permission(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    code = models.CharField(max_length=64, unique=True)
    description = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "permissions"

    def __str__(self) -> str:
        return self.code


class RolePermission(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    role = models.ForeignKey(
        Role, on_delete=models.RESTRICT, related_name="role_permissions", db_column="role_id"
    )
    permission = models.ForeignKey(
        Permission,
        on_delete=models.RESTRICT,
        related_name="role_permissions",
        db_column="permission_id",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "role_permissions"
        constraints = [
            models.UniqueConstraint(fields=["role", "permission"], name="uq_role_permission")
        ]


class UserRole(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    user = models.ForeignKey(
        User, on_delete=models.RESTRICT, related_name="user_roles", db_column="user_id"
    )
    role = models.ForeignKey(
        Role, on_delete=models.RESTRICT, related_name="user_roles", db_column="role_id"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "user_roles"
        constraints = [
            models.UniqueConstraint(fields=["user", "role"], name="uq_user_role")
        ]


class RefreshToken(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    user = models.ForeignKey(
        User, on_delete=models.RESTRICT, related_name="refresh_tokens", db_column="user_id"
    )
    jti_hash = models.CharField(max_length=64, unique=True)
    family_id = models.CharField(max_length=36, db_index=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    user_agent = models.CharField(max_length=255, null=True, blank=True)
    ip = models.CharField(max_length=45, null=True, blank=True)

    class Meta:
        db_table = "refresh_tokens"
        indexes = [models.Index(fields=["user", "expires_at"], name="idx_refresh_user_exp")]


class LoginAttempt(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="login_attempts",
        db_column="user_id",
    )
    email_attempted = models.CharField(max_length=254)
    ip = models.CharField(max_length=45, null=True, blank=True)
    success = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "login_attempts"
        indexes = [
            models.Index(fields=["user", "created_at"], name="idx_login_attempts_user"),
            models.Index(fields=["email_attempted", "created_at"], name="idx_login_attempts_email"),
            models.Index(fields=["ip", "created_at"], name="idx_login_attempts_ip"),
        ]


class PasswordResetToken(models.Model):
    id = UUID36Field(primary_key=True, default=new_uuid, editable=False)
    user = models.ForeignKey(
        User, on_delete=models.RESTRICT, related_name="password_reset_tokens", db_column="user_id"
    )
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "password_reset_tokens"
