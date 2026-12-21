from rest_framework.permissions import BasePermission

from accounts.models import User

from .models import Institution, InstitutionMember


class IsInstitutionAdmin(BasePermission):
    message = "An institution admin membership is required."

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.account_type == User.AccountType.INSTITUTION_ADMIN
            and InstitutionMember.objects.filter(
                user=user,
                role=InstitutionMember.Role.INSTITUTION_ADMIN,
            ).exists()
        )


class IsActiveInstitutionMember(BasePermission):
    message = "An active membership in an approved institution is required."

    def has_permission(self, request, view):
        user = request.user
        if (
            not user
            or not user.is_authenticated
            or not user.is_active
            or user.account_type != User.AccountType.INSTITUTION_ADMIN
        ):
            return False

        return InstitutionMember.objects.filter(
            user=user,
            role=InstitutionMember.Role.INSTITUTION_ADMIN,
            status=InstitutionMember.Status.ACTIVE,
            institution__status=Institution.Status.APPROVED,
        ).exists()


class IsActiveCoordinatorMember(BasePermission):
    message = "An active coordinator membership in an approved institution is required."

    def has_permission(self, request, view):
        user = request.user
        if (
            not user
            or not user.is_authenticated
            or not user.is_active
        ):
            return False

        return InstitutionMember.objects.filter(
            user=user,
            role=InstitutionMember.Role.COORDINATOR,
            status=InstitutionMember.Status.ACTIVE,
            institution__status=Institution.Status.APPROVED,
        ).exists()
