from django.urls import path

from .views import (
    AcceptCoordinatorInvitationView,
    CoordinatorDashboardView,
    CoordinatorInvitationInviteView,
    CoordinatorInvitationListView,
    CoordinatorListView,
    InstitutionMembersView,
    InstitutionMeView,
    InstitutionRegistrationView,
    ResendCoordinatorInvitationView,
    RevokeCoordinatorInvitationView,
    ValidateCoordinatorInvitationView,
)

urlpatterns = [
    path("register/", InstitutionRegistrationView.as_view(), name="institution-register"),
    path("me/", InstitutionMeView.as_view(), name="institution-me"),
    path(
        "me/members/",
        InstitutionMembersView.as_view(),
        name="institution-members",
    ),
    path(
        "me/coordinator-invitations/",
        CoordinatorInvitationInviteView.as_view(),
        name="coordinator-invitations",
    ),
    path(
        "me/coordinator-invitations/<int:invitation_id>/revoke/",
        RevokeCoordinatorInvitationView.as_view(),
        name="coordinator-invitation-revoke",
    ),
    path(
        "me/coordinator-invitations/<int:invitation_id>/resend/",
        ResendCoordinatorInvitationView.as_view(),
        name="coordinator-invitation-resend",
    ),
    path(
        "me/coordinators/",
        CoordinatorListView.as_view(),
        name="institution-coordinators",
    ),
    path(
        "coordinator-invitations/validate/",
        ValidateCoordinatorInvitationView.as_view(),
        name="coordinator-invitation-validate",
    ),
    path(
        "coordinator-invitations/accept/",
        AcceptCoordinatorInvitationView.as_view(),
        name="coordinator-invitation-accept",
    ),
    path(
        "coordinator/dashboard/",
        CoordinatorDashboardView.as_view(),
        name="coordinator-dashboard",
    ),
]
