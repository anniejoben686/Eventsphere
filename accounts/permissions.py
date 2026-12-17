from rest_framework.permissions import BasePermission


class IsSelf(BasePermission):
    message = "You can only access your own account."

    def has_object_permission(self, request, view, obj):
        return obj.pk == request.user.pk
