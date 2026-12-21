import hashlib
import secrets
from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    extend_schema,
)
from rest_framework import generics, status
from rest_framework.exceptions import (
    APIException,
    NotFound,
    PermissionDenied,
    ValidationError,
)
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.throttling import ScopedRateThrottle

from .models import CoordinatorInvitation, Institution, InstitutionMember
from .permissions import (
    IsActiveCoordinatorMember,
    IsActiveInstitutionMember,
    IsInstitutionAdmin,
)
from .serializers import (
    CoordinatorInvitationAcceptSerializer,
    CoordinatorInvitationSerializer,
    CoordinatorInviteSerializer,
    CoordinatorInvitationValidateSerializer,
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


def hash_invitation_token(raw_token):
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class CoordinatorInvitationConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "The coordinator invitation conflicts with an existing membership."
    default_code = "coordinator_invitation_conflict"


class CoordinatorInvitationInviteView(InstitutionAdminAccessMixin, APIView):
    serializer_class = CoordinatorInviteSerializer

    def get(self, request):
        institution = self.get_membership().institution
        invitations = CoordinatorInvitation.objects.filter(
            institution=institution,
            status=CoordinatorInvitation.Status.PENDING,
        ).order_by("-created_at")
        return Response(
            CoordinatorInvitationSerializer(invitations, many=True).data
        )

    @extend_schema(
        request=CoordinatorInviteSerializer,
        responses={201: CoordinatorInvitationSerializer},
    )
    def post(self, request):
        membership = self.get_membership()
        institution = membership.institution
        serializer = CoordinatorInviteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]

        if CoordinatorInvitation.objects.filter(
            institution=institution,
            email__iexact=email,
            status=CoordinatorInvitation.Status.PENDING,
        ).exists():
            raise CoordinatorInvitationConflict(
                "An active invitation already exists for this email."
            )

        existing_user = User.objects.filter(email__iexact=email).first()
        if existing_user is not None:
            existing_memberships = InstitutionMember.objects.filter(
                user=existing_user,
            )
            if existing_memberships.filter(
                institution=institution,
                role=InstitutionMember.Role.INSTITUTION_ADMIN,
            ).exists():
                raise CoordinatorInvitationConflict(
                    "This account is already an Institution Admin for this institution."
                )
            if existing_memberships.filter(institution=institution).exists():
                raise CoordinatorInvitationConflict(
                    "This account already has a membership in this institution."
                )
            if existing_memberships.filter(
                role=InstitutionMember.Role.COORDINATOR,
            ).exclude(institution=institution).exists():
                raise CoordinatorInvitationConflict(
                    "This account already has a coordinator membership at another institution."
                )
            if existing_user.account_type in (
                User.AccountType.PLATFORM_ADMIN,
                User.AccountType.INSTITUTION_ADMIN,
            ):
                raise CoordinatorInvitationConflict(
                    "This account type cannot accept a coordinator invitation."
                )

        raw_token = secrets.token_urlsafe(32)
        expires_at = timezone.now() + timedelta(
            hours=settings.COORDINATOR_INVITE_EXPIRY_HOURS
        )

        with transaction.atomic():
            invitation = CoordinatorInvitation.objects.create(
                institution=institution,
                email=email,
                token_hash=hash_invitation_token(raw_token),
                status=CoordinatorInvitation.Status.PENDING,
                created_by=request.user,
                expires_at=expires_at,
            )
            acceptance_url = (
                settings.COORDINATOR_INVITE_BASE_URL.rstrip("/")
                + "/accept-coordinator-invite/"
                + "?"
                + urlencode({"token": raw_token})
            )
            send_mail(
                subject=f"Coordinator invitation - {institution.name}",
                message=(
                    f"You have been invited to serve as a coordinator at "
                    f"{institution.name}.\n\n"
                    f"Accept the invitation here: {acceptance_url}\n"
                    f"This invitation expires at {expires_at.isoformat()}."
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[email],
                fail_silently=False,
            )

        return Response(
            CoordinatorInvitationSerializer(invitation).data,
            status=status.HTTP_201_CREATED,
        )


class CoordinatorInvitationListView(InstitutionAdminAccessMixin, generics.ListAPIView):
    serializer_class = CoordinatorInvitationSerializer

    def get_queryset(self):
        institution = self.get_membership().institution
        return CoordinatorInvitation.objects.filter(
            institution=institution,
            status=CoordinatorInvitation.Status.PENDING,
        ).order_by("-created_at")


class RevokeCoordinatorInvitationView(InstitutionAdminAccessMixin, APIView):
    serializer_class = CoordinatorInvitationSerializer

    @extend_schema(responses={200: CoordinatorInvitationSerializer})
    @transaction.atomic
    def patch(self, request, invitation_id):
        institution = self.get_membership().institution
        invitation = (
            CoordinatorInvitation.objects.select_for_update()
            .filter(
                id=invitation_id,
                institution=institution,
            )
            .first()
        )
        if invitation is None:
            raise PermissionDenied("Invitation not found for this institution.")
        if invitation.status != CoordinatorInvitation.Status.PENDING:
            raise CoordinatorInvitationConflict(
                "Only pending invitations can be revoked."
            )
        invitation.status = CoordinatorInvitation.Status.REVOKED
        invitation.save(update_fields=("status",))
        return Response(CoordinatorInvitationSerializer(invitation).data)


class ResendCoordinatorInvitationView(InstitutionAdminAccessMixin, APIView):
    serializer_class = CoordinatorInvitationSerializer

    @extend_schema(responses={201: CoordinatorInvitationSerializer})
    def post(self, request, invitation_id):
        institution = self.get_membership().institution
        with transaction.atomic():
            invitation = CoordinatorInvitation.objects.select_for_update().filter(
                id=invitation_id,
                institution=institution,
            ).first()
            if invitation is None:
                raise PermissionDenied("Invitation not found for this institution.")
            if invitation.status == CoordinatorInvitation.Status.ACCEPTED:
                raise CoordinatorInvitationConflict(
                    "Accepted invitations cannot be resent."
                )

            if invitation.status == CoordinatorInvitation.Status.PENDING:
                invitation.status = CoordinatorInvitation.Status.REVOKED
                invitation.save(update_fields=("status",))

            raw_token = secrets.token_urlsafe(32)
            expires_at = timezone.now() + timedelta(
                hours=settings.COORDINATOR_INVITE_EXPIRY_HOURS
            )
            resent = CoordinatorInvitation.objects.create(
                institution=institution,
                email=invitation.email,
                token_hash=hash_invitation_token(raw_token),
                status=CoordinatorInvitation.Status.PENDING,
                created_by=request.user,
                expires_at=expires_at,
            )
            acceptance_url = (
                settings.COORDINATOR_INVITE_BASE_URL.rstrip("/")
                + "/accept-coordinator-invite/"
                + "?"
                + urlencode({"token": raw_token})
            )
            send_mail(
                subject=f"Coordinator invitation - {institution.name}",
                message=(
                    f"You have been invited to serve as a coordinator at "
                    f"{institution.name}.\n\n"
                    f"Accept the invitation here: {acceptance_url}\n"
                    f"This invitation expires at {expires_at.isoformat()}."
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[resent.email],
                fail_silently=False,
            )
        return Response(
            CoordinatorInvitationSerializer(resent).data,
            status=status.HTTP_201_CREATED,
        )


class CoordinatorListView(InstitutionAdminAccessMixin, generics.ListAPIView):
    serializer_class = InstitutionMemberSerializer

    def get_queryset(self):
        institution = self.get_membership().institution
        return InstitutionMember.objects.filter(
            institution=institution,
            role=InstitutionMember.Role.COORDINATOR,
        ).select_related("user").order_by("created_at")


class ValidateCoordinatorInvitationView(APIView):
    permission_classes = (AllowAny,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "invitation_validation"

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="token",
                type=str,
                location=OpenApiParameter.QUERY,
                required=True,
            )
        ],
        responses={200: CoordinatorInvitationSerializer},
    )
    def get(self, request):
        raw_token = request.query_params.get("token")
        if not raw_token:
            raise ValidationError({"token": "This field is required."})
        invitation = CoordinatorInvitation.objects.select_related(
            "institution"
        ).filter(token_hash=hash_invitation_token(raw_token)).first()
        if invitation is None:
            raise NotFound("Invitation token is invalid.")

        if (
            invitation.status == CoordinatorInvitation.Status.PENDING
            and invitation.expires_at <= timezone.now()
        ):
            invitation.status = CoordinatorInvitation.Status.EXPIRED
            invitation.save(update_fields=("status",))

        if invitation.status != CoordinatorInvitation.Status.PENDING:
            raise CoordinatorInvitationConflict(
                "Invitation is not pending."
            )
        if invitation.institution.status != Institution.Status.APPROVED:
            raise CoordinatorInvitationConflict(
                "The institution is not approved."
            )
        return Response(
            {
                "institution_name": invitation.institution.name,
                "email": invitation.email,
                "expires_at": invitation.expires_at,
                "status": invitation.status,
            }
        )


class AcceptCoordinatorInvitationView(APIView):
    permission_classes = (AllowAny,)
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "invitation_acceptance"

    @extend_schema(
        request=CoordinatorInvitationAcceptSerializer,
        responses={200: InstitutionMemberSerializer},
    )
    @transaction.atomic
    def post(self, request):
        serializer = CoordinatorInvitationAcceptSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)

        raw_token = serializer.validated_data["token"]
        token_hash = hash_invitation_token(raw_token)
        invitation = CoordinatorInvitation.objects.select_for_update().select_related(
            "institution"
        ).filter(token_hash=token_hash).first()
        if invitation is None:
            raise NotFound("Invitation token is invalid.")

        if invitation.status == CoordinatorInvitation.Status.PENDING and (
            invitation.expires_at <= timezone.now()
        ):
            invitation.status = CoordinatorInvitation.Status.EXPIRED
            invitation.save(update_fields=("status",))

        if invitation.status != CoordinatorInvitation.Status.PENDING:
            raise CoordinatorInvitationConflict(
                "Only pending invitations can be accepted."
            )
        institution = Institution.objects.select_for_update().get(
            pk=invitation.institution_id
        )
        if institution.status != Institution.Status.APPROVED:
            raise CoordinatorInvitationConflict(
                "The institution is not approved."
            )

        email = serializer.validated_data["email"]
        if email != invitation.email:
            raise ValidationError(
                {"email": "The account email does not match the invitation."}
            )

        existing_user = User.objects.select_for_update().filter(
            email__iexact=email
        ).first()
        if existing_user is not None:
            if not request.user.is_authenticated:
                raise ValidationError(
                    {"email": "Sign in before accepting an invitation for an existing account."}
                )
            if request.user.pk != existing_user.pk:
                raise ValidationError(
                    {"email": "This invitation is not for the signed-in account."}
                )
            if not existing_user.is_active:
                raise ValidationError({"email": "This account is inactive."})
            if existing_user.account_type in (
                User.AccountType.PLATFORM_ADMIN,
                User.AccountType.INSTITUTION_ADMIN,
            ):
                raise CoordinatorInvitationConflict(
                    "This account type cannot accept a coordinator invitation."
                )

            cross_membership = InstitutionMember.objects.filter(
                user=existing_user,
                role=InstitutionMember.Role.COORDINATOR,
            ).exclude(institution=institution).exists()
            if cross_membership:
                raise CoordinatorInvitationConflict(
                    "This account already has a coordinator membership at another institution."
                )

            target_membership = InstitutionMember.objects.select_for_update().filter(
                user=existing_user,
                institution=institution,
            ).first()
            if target_membership is not None:
                if target_membership.role == InstitutionMember.Role.INSTITUTION_ADMIN:
                    raise CoordinatorInvitationConflict(
                        "An existing Institution Admin membership cannot be overwritten."
                    )
                if target_membership.status == InstitutionMember.Status.ACTIVE:
                    raise CoordinatorInvitationConflict(
                        "This account already has an active coordinator membership."
                    )
                target_membership.status = InstitutionMember.Status.ACTIVE
                target_membership.joined_at = timezone.now()
                target_membership.save(update_fields=("status", "joined_at"))
                membership = target_membership
            else:
                membership = InstitutionMember.objects.create(
                    user=existing_user,
                    institution=institution,
                    role=InstitutionMember.Role.COORDINATOR,
                    status=InstitutionMember.Status.ACTIVE,
                    joined_at=timezone.now(),
                )
        else:
            membership = InstitutionMember.objects.create(
                user=User.objects.create_user(
                    email=email,
                    password=serializer.validated_data["password"],
                    first_name=serializer.validated_data["first_name"],
                    last_name=serializer.validated_data["last_name"],
                    account_type=User.AccountType.STUDENT,
                ),
                institution=institution,
                role=InstitutionMember.Role.COORDINATOR,
                status=InstitutionMember.Status.ACTIVE,
                joined_at=timezone.now(),
            )

        invitation.status = CoordinatorInvitation.Status.ACCEPTED
        invitation.accepted_at = timezone.now()
        invitation.save(update_fields=("status", "accepted_at"))
        return Response(
            InstitutionMemberSerializer(membership).data,
            status=status.HTTP_200_OK,
        )


class CoordinatorDashboardView(APIView):
    permission_classes = (IsAuthenticated, IsActiveCoordinatorMember)

    @extend_schema(
        responses={200: InstitutionProfileSerializer},
    )
    def get(self, request):
        memberships = list(
            InstitutionMember.objects.select_related("institution")
            .filter(
                user=request.user,
                role=InstitutionMember.Role.COORDINATOR,
                status=InstitutionMember.Status.ACTIVE,
                institution__status=Institution.Status.APPROVED,
            )
            .order_by("created_at")[:2]
        )
        if not memberships:
            raise PermissionDenied(
                "An active coordinator membership in an approved institution is required."
            )
        if len(memberships) > 1:
            raise CoordinatorInvitationConflict(
                "This account has coordinator memberships at multiple institutions."
            )
        return Response(
            InstitutionProfileSerializer(memberships[0].institution).data
        )
