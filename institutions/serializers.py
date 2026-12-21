from django.contrib.auth import get_user_model, password_validation
from django.db import transaction
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import (
    CoordinatorInvitation,
    Institution,
    InstitutionMember,
)

User = get_user_model()


class InstitutionRegistrationSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    institution_type = serializers.CharField(max_length=80)
    email = serializers.EmailField()
    phone = serializers.CharField(max_length=30)
    website = serializers.URLField(required=False, allow_blank=True)
    address = serializers.CharField(max_length=300)
    city = serializers.CharField(max_length=100)
    state = serializers.CharField(max_length=100)
    description = serializers.CharField(required=False, allow_blank=True)
    admin_first_name = serializers.CharField(max_length=150)
    admin_last_name = serializers.CharField(max_length=150)
    admin_email = serializers.EmailField()
    admin_password = serializers.CharField(
        write_only=True,
        required=False,
        trim_whitespace=False,
    )

    def validate_email(self, value):
        email = value.strip().lower()
        if Institution.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError(
                "An institution with this email is already registered."
            )
        return email

    def validate_admin_email(self, value):
        return value.strip().lower()

    def validate(self, attrs):
        forbidden_fields = ("account_type", "role", "membership_role")
        supplied_fields = [
            field for field in forbidden_fields if field in self.initial_data
        ]
        if supplied_fields:
            raise serializers.ValidationError(
                {
                    field: "This field is assigned by the registration workflow."
                    for field in supplied_fields
                }
            )

        existing_user = User.objects.filter(
            email__iexact=attrs["admin_email"]
        ).first()
        if existing_user is None:
            password = attrs.get("admin_password")
            if not password:
                raise serializers.ValidationError(
                    {"admin_password": "This field is required for a new account."}
                )
            candidate = User(
                email=attrs["admin_email"],
                first_name=attrs["admin_first_name"],
                last_name=attrs["admin_last_name"],
            )
            password_validation.validate_password(password, candidate)
            attrs["existing_admin"] = None
            return attrs

        request = self.context["request"]
        if (
            not request.user.is_authenticated
            or request.user.pk != existing_user.pk
        ):
            raise serializers.ValidationError(
                {
                    "admin_email": (
                        "This email already belongs to an account. Sign in as "
                        "that account to associate it without changing its details."
                    )
                }
            )
        if not existing_user.is_active:
            raise serializers.ValidationError(
                {"admin_email": "This account is inactive."}
            )
        if existing_user.account_type == User.AccountType.PLATFORM_ADMIN:
            raise serializers.ValidationError(
                {"admin_email": "A Platform Admin cannot be an institution admin."}
            )
        if existing_user.account_type not in (
            User.AccountType.STUDENT,
            User.AccountType.INSTITUTION_ADMIN,
        ):
            raise serializers.ValidationError(
                {
                    "admin_email": (
                        "This account type cannot be assigned an institution "
                        "admin membership."
                    )
                }
            )
        if "admin_password" in attrs:
            raise serializers.ValidationError(
                {
                    "admin_password": (
                        "Do not send a password for an existing signed-in account."
                    )
                }
            )
        if existing_user.institution_memberships.filter(
            role=InstitutionMember.Role.INSTITUTION_ADMIN
        ).exists():
            raise serializers.ValidationError(
                {
                    "admin_email": (
                        "This account already has an institution admin membership."
                    )
                }
            )

        attrs["existing_admin"] = existing_user
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        existing_admin = validated_data.pop("existing_admin")
        admin_first_name = validated_data.pop("admin_first_name")
        admin_last_name = validated_data.pop("admin_last_name")
        admin_email = validated_data.pop("admin_email")
        admin_password = validated_data.pop("admin_password", None)

        if existing_admin is None:
            admin = User.objects.create_user(
                email=admin_email,
                password=admin_password,
                first_name=admin_first_name,
                last_name=admin_last_name,
                account_type=User.AccountType.INSTITUTION_ADMIN,
            )
        else:
            admin = existing_admin
            if admin.account_type == User.AccountType.STUDENT:
                admin.account_type = User.AccountType.INSTITUTION_ADMIN
                admin.save(update_fields=("account_type",))

        institution = Institution.objects.create(
            registered_by=admin,
            **validated_data,
        )
        InstitutionMember.objects.create(
            user=admin,
            institution=institution,
            role=InstitutionMember.Role.INSTITUTION_ADMIN,
            status=InstitutionMember.Status.PENDING,
        )
        return institution


class InstitutionAdminSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("id", "email", "first_name", "last_name")


class InitialInstitutionAdminSerializer(serializers.Serializer):
    user = InstitutionAdminSummarySerializer()
    membership_status = serializers.ChoiceField(
        choices=InstitutionMember.Status.choices
    )
    joined_at = serializers.DateTimeField(allow_null=True)


class InstitutionListSerializer(serializers.ModelSerializer):
    class Meta:
        model = Institution
        fields = (
            "id",
            "institution_code",
            "name",
            "institution_type",
            "email",
            "city",
            "state",
            "status",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class InstitutionDetailSerializer(serializers.ModelSerializer):
    initial_admin = serializers.SerializerMethodField()

    class Meta:
        model = Institution
        fields = (
            "id",
            "institution_code",
            "name",
            "institution_type",
            "email",
            "phone",
            "website",
            "address",
            "city",
            "state",
            "description",
            "logo",
            "status",
            "registered_by",
            "verified_by",
            "verified_at",
            "rejection_reason",
            "suspended_by",
            "suspended_at",
            "suspension_reason",
            "reactivated_by",
            "reactivated_at",
            "initial_admin",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    @extend_schema_field(InitialInstitutionAdminSerializer(allow_null=True))
    def get_initial_admin(self, institution) -> dict | None:
        membership = (
            institution.members.filter(
                role=InstitutionMember.Role.INSTITUTION_ADMIN
            )
            .select_related("user")
            .order_by("created_at")
            .first()
        )
        if membership is None:
            return None
        return {
            "user": InstitutionAdminSummarySerializer(membership.user).data,
            "membership_status": membership.status,
            "joined_at": membership.joined_at,
        }


class InstitutionProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = Institution
        fields = (
            "id",
            "institution_code",
            "name",
            "institution_type",
            "email",
            "phone",
            "website",
            "address",
            "city",
            "state",
            "description",
            "logo",
            "status",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "institution_code",
            "status",
            "created_at",
            "updated_at",
        )

    def validate(self, attrs):
        protected_fields = (
            "status",
            "institution_code",
            "registered_by",
            "verified_by",
            "verified_at",
            "rejection_reason",
            "suspended_by",
            "suspended_at",
            "suspension_reason",
            "reactivated_by",
            "reactivated_at",
        )
        supplied = [
            field for field in protected_fields if field in self.initial_data
        ]
        if supplied:
            raise serializers.ValidationError(
                {
                    field: "Only a Platform Admin can change this field."
                    for field in supplied
                }
            )

        email = attrs.get("email")
        if email:
            email = email.strip().lower()
            if Institution.objects.filter(email__iexact=email).exclude(
                pk=self.instance.pk
            ).exists():
                raise serializers.ValidationError(
                    {"email": "An institution with this email already exists."}
                )
            attrs["email"] = email
        return attrs


class InstitutionMemberSerializer(serializers.ModelSerializer):
    user = InstitutionAdminSummarySerializer(read_only=True)

    class Meta:
        model = InstitutionMember
        fields = ("id", "user", "role", "status", "joined_at", "created_at")
        read_only_fields = fields


class CoordinatorInviteSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value):
        return value.strip().lower()


class CoordinatorInvitationSerializer(serializers.ModelSerializer):
    institution_name = serializers.CharField(
        source="institution.name",
        read_only=True,
    )

    class Meta:
        model = CoordinatorInvitation
        fields = (
            "id",
            "institution_name",
            "email",
            "status",
            "created_at",
            "expires_at",
            "accepted_at",
        )
        read_only_fields = fields


class CoordinatorInvitationValidateSerializer(serializers.Serializer):
    token = serializers.CharField(write_only=True, trim_whitespace=True)


class CoordinatorInvitationAcceptSerializer(serializers.Serializer):
    token = serializers.CharField(write_only=True, trim_whitespace=True)
    email = serializers.EmailField()
    first_name = serializers.CharField(
        max_length=150,
        required=False,
        allow_blank=True,
        write_only=True,
    )
    last_name = serializers.CharField(
        max_length=150,
        required=False,
        allow_blank=True,
        write_only=True,
    )
    password = serializers.CharField(
        required=False,
        write_only=True,
        trim_whitespace=False,
    )
    password_confirm = serializers.CharField(
        required=False,
        write_only=True,
        trim_whitespace=False,
    )
    account_type = serializers.CharField(required=False, write_only=True)
    role = serializers.CharField(required=False, write_only=True)

    def validate_email(self, value):
        return value.strip().lower()

    def validate(self, attrs):
        forbidden_fields = ("account_type", "role")
        supplied_fields = [
            field for field in forbidden_fields if field in self.initial_data
        ]
        if supplied_fields:
            raise serializers.ValidationError(
                {
                    field: "This field is assigned by the invitation workflow."
                    for field in supplied_fields
                }
            )

        request = self.context["request"]
        existing_user = (
            User.objects.filter(email__iexact=attrs["email"]).first()
            if attrs["email"]
            else None
        )
        if existing_user is not None:
            if not request.user.is_authenticated:
                raise serializers.ValidationError(
                    {
                        "email": (
                            "Sign in with this existing account before accepting "
                            "the invitation."
                        )
                    }
                )
            if request.user.pk != existing_user.pk:
                raise serializers.ValidationError(
                    {"email": "This invitation is not for the signed-in account."}
                )
            if "password" in attrs or "password_confirm" in attrs:
                raise serializers.ValidationError(
                    {
                        "password": (
                            "Existing account passwords cannot be changed."
                        )
                    }
                )
            if "first_name" in attrs or "last_name" in attrs:
                raise serializers.ValidationError(
                    {
                        "first_name": (
                            "Existing account profile information cannot be changed."
                        )
                    }
                )
        else:
            missing = [
                field
                for field in ("first_name", "last_name", "password", "password_confirm")
                if not attrs.get(field)
            ]
            if missing:
                raise serializers.ValidationError(
                    {field: "This field is required for a new account." for field in missing}
                )
            if attrs["password"] != attrs["password_confirm"]:
                raise serializers.ValidationError(
                    {"password_confirm": "The passwords do not match."}
                )
            candidate = User(
                email=attrs["email"],
                first_name=attrs["first_name"],
                last_name=attrs["last_name"],
            )
            password_validation.validate_password(attrs["password"], candidate)
        return attrs
