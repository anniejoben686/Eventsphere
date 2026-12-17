from django.urls import path

from .views import (
    InstitutionMembersView,
    InstitutionMeView,
    InstitutionRegistrationView,
)

urlpatterns = [
    path("register/", InstitutionRegistrationView.as_view(), name="institution-register"),
    path("me/", InstitutionMeView.as_view(), name="institution-me"),
    path(
        "me/members/",
        InstitutionMembersView.as_view(),
        name="institution-members",
    ),
]
