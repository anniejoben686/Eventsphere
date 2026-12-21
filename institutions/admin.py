from django.contrib import admin

from .models import CoordinatorInvitation, Institution, InstitutionMember


@admin.register(Institution)
class InstitutionAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("name", "email", "institution_code")


@admin.register(InstitutionMember)
class InstitutionMemberAdmin(admin.ModelAdmin):
    list_display = ("user", "institution", "role", "status", "joined_at")
    list_filter = ("role", "status")
    search_fields = ("user__email", "institution__name")


@admin.register(CoordinatorInvitation)
class CoordinatorInvitationAdmin(admin.ModelAdmin):
    list_display = ("institution", "email", "status", "created_at", "expires_at")
    list_filter = ("status",)
    search_fields = ("institution__name", "email")
