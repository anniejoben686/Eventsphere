from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.db import models
from django.utils import timezone


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("An email address is required.")

        email = self.normalize_email(email).strip().lower()
        extra_fields.setdefault("account_type", User.AccountType.STUDENT)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        if not password:
            raise ValueError("A Platform Admin must have a password.")

        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)
        extra_fields.setdefault(
            "account_type",
            User.AccountType.PLATFORM_ADMIN,
        )

        if extra_fields["is_staff"] is not True:
            raise ValueError("A platform admin must have is_staff=True.")
        if extra_fields["is_superuser"] is not True:
            raise ValueError("A platform admin must have is_superuser=True.")
        if extra_fields["is_active"] is not True:
            raise ValueError("A platform admin must have is_active=True.")
        if extra_fields["account_type"] != User.AccountType.PLATFORM_ADMIN:
            raise ValueError(
                "A superuser must have account_type=PLATFORM_ADMIN."
            )

        return self.create_user(email, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    class AccountType(models.TextChoices):
        STUDENT = "STUDENT", "Student"
        PLATFORM_ADMIN = "PLATFORM_ADMIN", "Platform Admin"
        INSTITUTION_ADMIN = "INSTITUTION_ADMIN", "Institution Admin"
        COORDINATOR = "COORDINATOR", "Coordinator"

    email = models.EmailField(unique=True)
    first_name = models.CharField(max_length=150, blank=True)
    last_name = models.CharField(max_length=150, blank=True)
    account_type = models.CharField(
        max_length=20,
        choices=AccountType.choices,
        default=AccountType.STUDENT,
    )
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    def __str__(self):
        return self.email
