from django.urls import path

from .views import (
    ApproveInstitutionView,
    InstitutionDetailView,
    InstitutionListView,
    PlatformDashboardView,
    ReactivateInstitutionView,
    RejectInstitutionView,
    SuspendInstitutionView,
    UserListView,
)

urlpatterns = [
    path("dashboard/", PlatformDashboardView.as_view(), name="admin-dashboard"),
    path(
        "institutions/",
        InstitutionListView.as_view(),
        name="admin-institution-list",
    ),
    path(
        "institutions/<int:institution_id>/",
        InstitutionDetailView.as_view(),
        name="admin-institution-detail",
    ),
    path(
        "institutions/<int:institution_id>/approve/",
        ApproveInstitutionView.as_view(),
        name="admin-institution-approve",
    ),
    path(
        "institutions/<int:institution_id>/reject/",
        RejectInstitutionView.as_view(),
        name="admin-institution-reject",
    ),
    path(
        "institutions/<int:institution_id>/suspend/",
        SuspendInstitutionView.as_view(),
        name="admin-institution-suspend",
    ),
    path(
        "institutions/<int:institution_id>/reactivate/",
        ReactivateInstitutionView.as_view(),
        name="admin-institution-reactivate",
    ),
    path("users/", UserListView.as_view(), name="admin-user-list"),
]
