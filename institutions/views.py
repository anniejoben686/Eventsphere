from django.contrib.auth import get_user_model
from drf_spectacular.utils import OpenApiExample, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Institution, InstitutionMember
from .permissions import IsActiveInstitutionMember, IsInstitutionAdmin
from .serializers import (
    InstitutionDetailSerializer,
    InstitutionMemberSerializer,
    InstitutionProfileSerializer,
    InstitutionRegistrationSerializer,
)

User = get_user_model()


class AmbiguousInstitutionMembership(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = (
        "This account has multiple institution admin memberships. "
        "Contact support to select the correct institution."
    )
    default_code = "ambiguous_institution_membership"


class InstitutionRegistrationView(generics.GenericAPIView):
    permission_classes = (AllowAny,)
    serializer_class = InstitutionRegistrationSerializer

    @extend_schema(
        request=InstitutionRegistrationSerializer,
        responses={201: InstitutionDetailSerializer},
        description=(
            "Public registration creates a pending institution and a pending "
            "institution-admin membership. An existing account must submit "
            "this request while authenticated as that account, without a password."
        ),
        examples=[
            OpenApiExample(
                "Institution registration",
                request_only=True,
                value={
                    "name": "North Campus University",
                    "institution_type": "University",
                    "email": "office@north-campus.edu",
                    "phone": "+1-555-0100",
                    "website": "https://north-campus.edu",
                    "address": "10 College Road",
                    "city": "Springfield",
                    "state": "IL",
                    "description": "A campus institution.",
                    "admin_first_name": "Taylor",
                    "admin_last_name": "Admin",
                    "admin_email": "taylor@north-campus.edu",
                    "admin_password": "Choose-A-Strong-Unique-Password-42!",
                },
            )
        ],
    )
    def post(self, request):
        serializer = self.get_serializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        institution = serializer.save()
        return Response(
            InstitutionDetailSerializer(institution).data,
            status=status.HTTP_201_CREATED,
        )


class InstitutionAdminAccessMixin:
    permission_classes = (
        IsAuthenticated,
        IsInstitutionAdmin,
        IsActiveInstitutionMember,
    )

    def get_membership(self):
        memberships = list(
            InstitutionMember.objects.select_related("institution")
            .filter(
                user=self.request.user,
                user__account_type=User.AccountType.INSTITUTION_ADMIN,
                role=InstitutionMember.Role.INSTITUTION_ADMIN,
                status=InstitutionMember.Status.ACTIVE,
                institution__status=Institution.Status.APPROVED,
            )
            .order_by("created_at")[:2]
        )
        if not memberships:
            raise PermissionDenied(
                "An active membership in an approved institution is required."
            )
        if len(memberships) > 1:
            raise AmbiguousInstitutionMembership()
        return memberships[0]


class InstitutionMeView(InstitutionAdminAccessMixin, APIView):
    @extend_schema(
        responses={200: InstitutionProfileSerializer},
        description="Return the authenticated institution admin's own institution.",
    )
    def get(self, request):
        institution = self.get_membership().institution
        return Response(InstitutionProfileSerializer(institution).data)

    @extend_schema(
        request=InstitutionProfileSerializer,
        responses={200: InstitutionProfileSerializer},
        description=(
            "Update permitted profile fields for the authenticated admin's own "
            "approved institution. Verification fields are read-only."
        ),
        examples=[
            OpenApiExample(
                "Update institution profile",
                request_only=True,
                value={"phone": "+1-555-0142", "website": "https://campus.edu"},
            )
        ],
    )
    def patch(self, request):
        institution = self.get_membership().institution
        serializer = InstitutionProfileSerializer(
            institution,
            data=request.data,
            partial=True,
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class InstitutionMembersView(
    InstitutionAdminAccessMixin,
    generics.ListAPIView,
):
    serializer_class = InstitutionMemberSerializer

    def get_queryset(self):
        return (
            InstitutionMember.objects.filter(
                institution=self.get_membership().institution
            )
            .select_related("user")
            .order_by("created_at")
        )
