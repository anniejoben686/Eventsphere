from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiExample, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.filters import SearchFilter
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from institutions.models import Institution, InstitutionMember
from institutions.serializers import (
    InstitutionDetailSerializer,
    InstitutionListSerializer,
)

from .permissions import IsPlatformAdmin
from .serializers import (
    EmptyActionSerializer,
    InstitutionStatusReasonSerializer,
    PlatformDashboardSerializer,
    UserSummarySerializer,
)

User = get_user_model()


class InstitutionPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


class UserPagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 100


class InvalidInstitutionTransition(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "This institution cannot transition from its current status."
    default_code = "invalid_institution_transition"


class PlatformDashboardView(APIView):
    permission_classes = (IsAuthenticated, IsPlatformAdmin)

    @extend_schema(
        responses=PlatformDashboardSerializer,
        description="Return live institution and user counts; no event metrics exist yet.",
    )
    def get(self, request):
        counts = Institution.objects.aggregate(
            total=Count("id"),
            pending=Count(
                "id",
                filter=Q(status=Institution.Status.PENDING),
            ),
            approved=Count(
                "id",
                filter=Q(status=Institution.Status.APPROVED),
            ),
            rejected=Count(
                "id",
                filter=Q(status=Institution.Status.REJECTED),
            ),
            suspended=Count(
                "id",
                filter=Q(status=Institution.Status.SUSPENDED),
            ),
        )
        return Response(
            {
                "total_institutions": counts["total"],
                "pending_institutions": counts["pending"],
                "approved_institutions": counts["approved"],
                "rejected_institutions": counts["rejected"],
                "suspended_institutions": counts["suspended"],
                "total_students": User.objects.filter(
                    account_type=User.AccountType.STUDENT
                ).count(),
                "total_users": User.objects.count(),
            }
        )


class InstitutionListView(generics.ListAPIView):
    permission_classes = (IsAuthenticated, IsPlatformAdmin)
    serializer_class = InstitutionListSerializer
    pagination_class = InstitutionPagination
    filter_backends = (SearchFilter,)
    search_fields = ("name", "email")

    def get_queryset(self):
        queryset = Institution.objects.all()
        requested_status = self.request.query_params.get("status")
        if requested_status:
            valid_statuses = Institution.Status.values
            if requested_status not in valid_statuses:
                raise ValidationError(
                    {
                        "status": (
                            "Choose one of: "
                            + ", ".join(valid_statuses)
                            + "."
                        )
                    }
                )
            queryset = queryset.filter(status=requested_status)
        return queryset


class InstitutionDetailView(generics.RetrieveAPIView):
    permission_classes = (IsAuthenticated, IsPlatformAdmin)
    queryset = Institution.objects.all()
    serializer_class = InstitutionDetailSerializer
    lookup_url_kwarg = "institution_id"


class InstitutionActionView(APIView):
    permission_classes = (IsAuthenticated, IsPlatformAdmin)
    expected_status = None
    serializer_class = EmptyActionSerializer

    @extend_schema(
        request=EmptyActionSerializer,
        responses={200: InstitutionDetailSerializer},
        examples=[
            OpenApiExample(
                "Approve pending institution",
                request_only=True,
                value={},
            )
        ],
    )
    def patch(self, request, institution_id):
        serializer = self.serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            institution = get_object_or_404(
                Institution.objects.select_for_update(),
                pk=institution_id,
            )
            if institution.status != self.expected_status:
                raise InvalidInstitutionTransition(
                    f"Expected status {self.expected_status}; "
                    f"found {institution.status}."
                )

            self.apply_transition(institution, request.user, serializer.validated_data)
            institution.save()

        return Response(InstitutionDetailSerializer(institution).data)

    def apply_transition(self, institution, admin, validated_data):
        raise NotImplementedError


class ApproveInstitutionView(InstitutionActionView):
    expected_status = Institution.Status.PENDING

    def apply_transition(self, institution, admin, validated_data):
        pending_admin_memberships = institution.members.filter(
            role=InstitutionMember.Role.INSTITUTION_ADMIN,
            status=InstitutionMember.Status.PENDING,
        )
        if not pending_admin_memberships.exists():
            raise InvalidInstitutionTransition(
                "A pending institution admin membership is required for approval."
            )

        pending_admin_memberships.update(
            status=InstitutionMember.Status.ACTIVE,
            joined_at=timezone.now(),
        )
        institution.status = Institution.Status.APPROVED
        institution.verified_by = admin
        institution.verified_at = timezone.now()
        institution.rejection_reason = ""


class RejectInstitutionView(InstitutionActionView):
    expected_status = Institution.Status.PENDING
    serializer_class = InstitutionStatusReasonSerializer

    @extend_schema(
        request=InstitutionStatusReasonSerializer,
        responses={200: InstitutionDetailSerializer},
        description="Reject a pending registration; a non-empty reason is required.",
        examples=[
            OpenApiExample(
                "Reject institution",
                request_only=True,
                value={"reason": "The institution details could not be verified."},
            )
        ],
    )
    def patch(self, request, institution_id):
        return super().patch(request, institution_id)

    def apply_transition(self, institution, admin, validated_data):
        institution.status = Institution.Status.REJECTED
        institution.verified_by = admin
        institution.verified_at = timezone.now()
        institution.rejection_reason = validated_data["reason"]


class SuspendInstitutionView(InstitutionActionView):
    expected_status = Institution.Status.APPROVED
    serializer_class = InstitutionStatusReasonSerializer

    @extend_schema(
        request=InstitutionStatusReasonSerializer,
        responses={200: InstitutionDetailSerializer},
        description="Suspend an approved institution; a non-empty reason is required.",
        examples=[
            OpenApiExample(
                "Suspend institution",
                request_only=True,
                value={"reason": "Verification documents expired."},
            )
        ],
    )
    def patch(self, request, institution_id):
        return super().patch(request, institution_id)

    def apply_transition(self, institution, admin, validated_data):
        institution.status = Institution.Status.SUSPENDED
        institution.suspended_by = admin
        institution.suspended_at = timezone.now()
        institution.suspension_reason = validated_data["reason"]
        institution.members.filter(
            role=InstitutionMember.Role.INSTITUTION_ADMIN,
            status=InstitutionMember.Status.ACTIVE,
        ).update(status=InstitutionMember.Status.SUSPENDED)


class ReactivateInstitutionView(InstitutionActionView):
    expected_status = Institution.Status.SUSPENDED

    def apply_transition(self, institution, admin, validated_data):
        institution.status = Institution.Status.APPROVED
        institution.reactivated_by = admin
        institution.reactivated_at = timezone.now()
        institution.members.filter(
            role=InstitutionMember.Role.INSTITUTION_ADMIN,
            status=InstitutionMember.Status.SUSPENDED,
        ).update(status=InstitutionMember.Status.ACTIVE)


class UserListView(generics.ListAPIView):
    permission_classes = (IsAuthenticated, IsPlatformAdmin)
    serializer_class = UserSummarySerializer
    pagination_class = UserPagination
    queryset = User.objects.all().order_by("id")
