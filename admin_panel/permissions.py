from rest_framework.permissions import BasePermission

from accounts.models import User


class IsPlatformAdmin(BasePermission):
    message = "A Platform Admin account is required."

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.is_active
            and user.account_type == User.AccountType.PLATFORM_ADMIN
            and user.is_staff
            and user.is_superuser
        )
