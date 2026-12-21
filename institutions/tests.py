import hashlib
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from threading import Barrier

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.db import close_old_connections
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from .models import CoordinatorInvitation, Institution, InstitutionMember

User = get_user_model()


class InstitutionRegistrationTests(APITestCase):
    password = "StrongPassword!42"

    def registration_data(self):
        return {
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
            "admin_password": self.password,
        }

    def register(self, **overrides):
        data = self.registration_data()
        data.update(overrides)
        return self.client.post(
            "/api/v1/institutions/register/",
            data,
            format="json",
        )

    def test_registration_creates_pending_institution_and_admin_membership(self):
        response = self.register()

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        institution = Institution.objects.get(email="office@north-campus.edu")
        member = InstitutionMember.objects.get(institution=institution)
        admin = User.objects.get(email="taylor@north-campus.edu")
        self.assertEqual(institution.status, Institution.Status.PENDING)
        self.assertEqual(member.role, InstitutionMember.Role.INSTITUTION_ADMIN)
        self.assertEqual(member.status, InstitutionMember.Status.PENDING)
        self.assertEqual(admin.account_type, User.AccountType.INSTITUTION_ADMIN)
        self.assertTrue(admin.check_password(self.password))
        self.assertNotEqual(admin.password, self.password)
        self.assertNotIn("admin_password", response.data)

    def test_duplicate_institution_email_is_rejected_case_insensitively(self):
        self.register()

        response = self.register(
            name="Different Institution",
            email="OFFICE@NORTH-CAMPUS.EDU",
            admin_email="another@north-campus.edu",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Institution.objects.count(), 1)
        self.assertFalse(User.objects.filter(email="another@north-campus.edu").exists())

    def test_invalid_institution_data_is_rejected(self):
        response = self.register(email="not-an-email")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(Institution.objects.exists())
        self.assertFalse(User.objects.exists())

    def test_public_registration_cannot_select_platform_admin_or_membership_role(self):
        response = self.register(
            account_type=User.AccountType.PLATFORM_ADMIN,
            role=InstitutionMember.Role.INSTITUTION_ADMIN,
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(Institution.objects.exists())
        self.assertFalse(User.objects.exists())

    def test_existing_user_must_authenticate_and_is_never_overwritten(self):
        user = User.objects.create_user(
            email="existing@north-campus.edu",
            password="OriginalPassword!82",
            first_name="Original",
            last_name="Name",
        )
        data = self.registration_data()
        data["admin_email"] = user.email
        data["admin_first_name"] = "Changed"
        data["admin_last_name"] = "Details"
        data.pop("admin_password")

        anonymous_response = self.client.post(
            "/api/v1/institutions/register/",
            data,
            format="json",
        )
        self.assertEqual(
            anonymous_response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertFalse(Institution.objects.exists())

        self.client.force_authenticate(user=user)
        response = self.client.post(
            "/api/v1/institutions/register/",
            data,
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        user.refresh_from_db()
        self.assertTrue(user.check_password("OriginalPassword!82"))
        self.assertEqual(user.first_name, "Original")
        self.assertEqual(user.last_name, "Name")
        self.assertEqual(user.account_type, User.AccountType.INSTITUTION_ADMIN)
        membership = InstitutionMember.objects.get(user=user)
        self.assertEqual(membership.status, InstitutionMember.Status.PENDING)

    def test_existing_account_password_cannot_be_submitted_or_changed(self):
        user = User.objects.create_user(
            email="existing@north-campus.edu",
            password="OriginalPassword!82",
        )
        self.client.force_authenticate(user=user)

        response = self.register(
            admin_email=user.email,
            admin_password="AttackerChosenPassword!7",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        user.refresh_from_db()
        self.assertTrue(user.check_password("OriginalPassword!82"))
        self.assertFalse(Institution.objects.exists())


class InstitutionAdminAPITests(APITestCase):
    password = "StrongPassword!42"

    def create_membership(
        self,
        suffix,
        institution_status=Institution.Status.APPROVED,
        member_status=InstitutionMember.Status.ACTIVE,
    ):
        user = User.objects.create_user(
            email=f"institution-admin-{suffix}@example.edu",
            password=self.password,
            account_type=User.AccountType.INSTITUTION_ADMIN,
        )
        institution = Institution.objects.create(
            name=f"Institution {suffix}",
            institution_type="College",
            email=f"office-{suffix}@example.edu",
            phone="+1-555-0101",
            address="20 College Road",
            city="Springfield",
            state="IL",
            registered_by=user,
            status=institution_status,
        )
        membership = InstitutionMember.objects.create(
            user=user,
            institution=institution,
            role=InstitutionMember.Role.INSTITUTION_ADMIN,
            status=member_status,
        )
        if member_status == InstitutionMember.Status.ACTIVE:
            membership.joined_at = membership.created_at
            membership.save(update_fields=("joined_at",))
        return user, institution, membership

    def test_pending_institution_admin_cannot_access_management_apis(self):
        user, _, _ = self.create_membership(
            "pending",
            Institution.Status.PENDING,
            InstitutionMember.Status.PENDING,
        )
        self.client.force_authenticate(user=user)

        profile = self.client.get("/api/v1/institutions/me/")
        members = self.client.get("/api/v1/institutions/me/members/")

        self.assertEqual(profile.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(members.status_code, status.HTTP_403_FORBIDDEN)

    def test_approved_institution_admin_can_view_and_update_own_profile(self):
        user, institution, _ = self.create_membership("approved")
        self.client.force_authenticate(user=user)

        profile = self.client.get("/api/v1/institutions/me/")
        update = self.client.patch(
            "/api/v1/institutions/me/",
            {"name": "Updated Campus Name"},
            format="json",
        )

        self.assertEqual(profile.status_code, status.HTTP_200_OK)
        self.assertEqual(profile.data["id"], institution.pk)
        self.assertEqual(profile.data["status"], Institution.Status.APPROVED)
        self.assertEqual(update.status_code, status.HTTP_200_OK)
        institution.refresh_from_db()
        self.assertEqual(institution.name, "Updated Campus Name")

    def test_institution_admin_cannot_change_verification_status(self):
        user, institution, _ = self.create_membership("protected")
        self.client.force_authenticate(user=user)

        response = self.client.patch(
            "/api/v1/institutions/me/",
            {"name": "Must Not Save", "status": Institution.Status.SUSPENDED},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        institution.refresh_from_db()
        self.assertEqual(institution.name, "Institution protected")
        self.assertEqual(institution.status, Institution.Status.APPROVED)

    def test_institution_admin_profile_is_always_scoped_to_own_membership(self):
        user, own_institution, _ = self.create_membership("own")
        _, other_institution, _ = self.create_membership("other")
        self.client.force_authenticate(user=user)

        response = self.client.get(
            f"/api/v1/institutions/me/?institution_id={other_institution.pk}"
        )
        unsupported_detail = self.client.get(
            f"/api/v1/institutions/{other_institution.pk}/"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["id"], own_institution.pk)
        self.assertEqual(unsupported_detail.status_code, status.HTTP_404_NOT_FOUND)

    def test_institution_member_list_is_scoped_and_roles_are_read_only(self):
        user, own_institution, membership = self.create_membership("members")
        _, other_institution, _ = self.create_membership("another-members")
        self.client.force_authenticate(user=user)

        response = self.client.get("/api/v1/institutions/me/members/")
        role_change = self.client.patch(
            "/api/v1/institutions/me/members/",
            {"role": InstitutionMember.Role.COORDINATOR},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["id"], membership.pk)
        self.assertNotEqual(membership.institution, other_institution)
        self.assertEqual(role_change.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
        membership.refresh_from_db()
        self.assertEqual(membership.role, InstitutionMember.Role.INSTITUTION_ADMIN)
        self.assertEqual(membership.institution, own_institution)

    def test_institution_admin_cannot_call_platform_approval_api(self):
        user, institution, _ = self.create_membership("no-platform-approval")
        self.client.force_authenticate(user=user)

        response = self.client.patch(
            f"/api/v1/admin/institutions/{institution.pk}/approve/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_suspended_institution_membership_cannot_access_management(self):
        user, _, _ = self.create_membership(
            "suspended",
            Institution.Status.SUSPENDED,
            InstitutionMember.Status.SUSPENDED,
        )
        self.client.force_authenticate(user=user)

        response = self.client.get("/api/v1/institutions/me/")

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_regular_student_cannot_access_institution_management(self):
        student = User.objects.create_user(
            email="ordinary-student@example.edu",
            password=self.password,
        )
        self.client.force_authenticate(user=student)

        response = self.client.get("/api/v1/institutions/me/")

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_institution_admin_cannot_access_another_membership(self):
        user, _, _ = self.create_membership("one")
        other_institution = Institution.objects.create(
            name="Institution two",
            institution_type="College",
            email="office-two@example.edu",
            phone="+1-555-0101",
            address="20 College Road",
            city="Springfield",
            state="IL",
            registered_by=user,
            status=Institution.Status.APPROVED,
        )
        InstitutionMember.objects.create(
            user=user,
            institution=other_institution,
            role=InstitutionMember.Role.INSTITUTION_ADMIN,
            status=InstitutionMember.Status.ACTIVE,
        )
        self.client.force_authenticate(user=user)

        response = self.client.get("/api/v1/institutions/me/")

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    COORDINATOR_INVITE_EXPIRY_HOURS=72,
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "coordinator-invitation-tests",
        }
    },
)
class CoordinatorInvitationAPITests(APITestCase):
    password = "StrongPassword!42"

    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user(
            email="coordinator-admin@example.edu",
            password=self.password,
            account_type=User.AccountType.INSTITUTION_ADMIN,
        )
        self.institution = Institution.objects.create(
            name="Invitation Campus",
            institution_type="University",
            email="invite-campus@example.edu",
            phone="+1-555-0199",
            address="99 Campus Road",
            city="Springfield",
            state="IL",
            registered_by=self.admin,
            status=Institution.Status.APPROVED,
        )
        InstitutionMember.objects.create(
            user=self.admin,
            institution=self.institution,
            role=InstitutionMember.Role.INSTITUTION_ADMIN,
            status=InstitutionMember.Status.ACTIVE,
            joined_at=timezone.now(),
        )
        mail.outbox.clear()

    def authenticate_admin(self):
        self.client.force_authenticate(user=self.admin)

    def create_invitation(
        self,
        email="coordinator@example.edu",
        status_value=CoordinatorInvitation.Status.PENDING,
        expires_at=None,
    ):
        raw_token = "test-token-" + email
        return (
            raw_token,
            CoordinatorInvitation.objects.create(
                institution=self.institution,
                email=email,
                token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
                status=status_value,
                created_by=self.admin,
                expires_at=expires_at or timezone.now() + timedelta(hours=72),
                accepted_at=(
                    timezone.now()
                    if status_value == CoordinatorInvitation.Status.ACCEPTED
                    else None
                ),
            ),
        )

    def test_successful_invitation_generates_email_and_hides_raw_token(self):
        self.authenticate_admin()

        response = self.client.post(
            "/api/v1/institutions/me/coordinator-invitations/",
            {"email": "coordinator@example.edu"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        invitation = CoordinatorInvitation.objects.get(
            email="coordinator@example.edu"
        )
        self.assertEqual(invitation.status, CoordinatorInvitation.Status.PENDING)
        self.assertNotIn("token", response.data)
        self.assertEqual(len(invitation.token_hash), 64)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Invitation Campus", mail.outbox[0].subject)
        self.assertIn("expires", mail.outbox[0].body.lower())

    def test_duplicate_pending_invitation_is_rejected(self):
        self.authenticate_admin()
        self.create_invitation()

        response = self.client.post(
            "/api/v1/institutions/me/coordinator-invitations/",
            {"email": "coordinator@example.edu"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)

    def test_resending_accepted_invitation_is_rejected(self):
        self.authenticate_admin()
        _, invitation = self.create_invitation(
            status_value=CoordinatorInvitation.Status.ACCEPTED
        )

        response = self.client.post(
            f"/api/v1/institutions/me/coordinator-invitations/{invitation.pk}/resend/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(
            CoordinatorInvitation.objects.filter(
                institution=self.institution,
                email=invitation.email,
            ).count(),
            1,
        )
        self.assertEqual(mail.outbox, [])

    def test_invalid_and_expired_invitation_validation_fail(self):
        invalid = self.client.get(
            "/api/v1/institutions/coordinator-invitations/validate/",
            {"token": "invalid-token"},
        )
        self.assertEqual(invalid.status_code, status.HTTP_404_NOT_FOUND)

        raw_token, invitation = self.create_invitation(
            expires_at=timezone.now() - timedelta(minutes=1)
        )
        response = self.client.get(
            "/api/v1/institutions/coordinator-invitations/validate/",
            {"token": raw_token},
        )
        invitation.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(invitation.status, CoordinatorInvitation.Status.EXPIRED)

    def test_expired_invitation_cannot_be_accepted(self):
        raw_token, invitation = self.create_invitation(
            expires_at=timezone.now() - timedelta(minutes=1)
        )

        response = self.client.post(
            "/api/v1/institutions/coordinator-invitations/accept/",
            {
                "token": raw_token,
                "email": invitation.email,
                "first_name": "Casey",
                "last_name": "Coordinator",
                "password": self.password,
                "password_confirm": self.password,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertFalse(User.objects.filter(email=invitation.email).exists())
        self.assertFalse(
            InstitutionMember.objects.filter(institution=self.institution)
            .exclude(user=self.admin)
            .exists()
        )

    def test_revoked_invitation_cannot_be_validated(self):
        raw_token, invitation = self.create_invitation()
        invitation.status = CoordinatorInvitation.Status.REVOKED
        invitation.save(update_fields=("status",))

        response = self.client.get(
            "/api/v1/institutions/coordinator-invitations/validate/",
            {"token": raw_token},
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)

    def test_new_coordinator_account_and_membership_are_created(self):
        raw_token, _ = self.create_invitation()
        response = self.client.post(
            "/api/v1/institutions/coordinator-invitations/accept/",
            {
                "token": raw_token,
                "email": "coordinator@example.edu",
                "first_name": "Casey",
                "last_name": "Coordinator",
                "password": self.password,
                "password_confirm": self.password,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        user = User.objects.get(email="coordinator@example.edu")
        membership = InstitutionMember.objects.get(
            user=user,
            institution=self.institution,
        )
        self.assertEqual(user.account_type, User.AccountType.STUDENT)
        self.assertEqual(membership.role, InstitutionMember.Role.COORDINATOR)
        self.assertEqual(membership.status, InstitutionMember.Status.ACTIVE)

    def test_wrong_email_cannot_accept_invitation(self):
        raw_token, invitation = self.create_invitation()

        response = self.client.post(
            "/api/v1/institutions/coordinator-invitations/accept/",
            {
                "token": raw_token,
                "email": "wrong-person@example.edu",
                "first_name": "Casey",
                "last_name": "Coordinator",
                "password": self.password,
                "password_confirm": self.password,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        invitation.refresh_from_db()
        self.assertEqual(invitation.status, CoordinatorInvitation.Status.PENDING)
        self.assertFalse(User.objects.filter(email="wrong-person@example.edu").exists())

    def test_existing_student_acceptance_preserves_profile_and_password(self):
        student = User.objects.create_user(
            email="existing-coordinator@example.edu",
            password="OriginalPassword!82",
            first_name="Original",
            last_name="Student",
        )
        raw_token, _ = self.create_invitation("existing-coordinator@example.edu")
        self.client.force_authenticate(user=student)

        response = self.client.post(
            "/api/v1/institutions/coordinator-invitations/accept/",
            {
                "token": raw_token,
                "email": student.email,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        student.refresh_from_db()
        self.assertTrue(student.check_password("OriginalPassword!82"))
        self.assertEqual(student.first_name, "Original")
        self.assertEqual(student.last_name, "Student")
        self.assertEqual(student.account_type, User.AccountType.STUDENT)
        membership = InstitutionMember.objects.get(
            user=student,
            institution=self.institution,
        )
        self.assertEqual(membership.role, InstitutionMember.Role.COORDINATOR)

    def test_successful_acceptance_cannot_be_replayed(self):
        raw_token, invitation = self.create_invitation()
        data = {
            "token": raw_token,
            "email": invitation.email,
            "first_name": "Casey",
            "last_name": "Coordinator",
            "password": self.password,
            "password_confirm": self.password,
        }

        first_response = self.client.post(
            "/api/v1/institutions/coordinator-invitations/accept/",
            data,
            format="json",
        )
        self.assertEqual(first_response.status_code, status.HTTP_200_OK)
        coordinator = User.objects.get(email=invitation.email)
        self.client.force_authenticate(user=coordinator)

        replay_response = self.client.post(
            "/api/v1/institutions/coordinator-invitations/accept/",
            {"token": raw_token, "email": invitation.email},
            format="json",
        )

        self.assertEqual(replay_response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(
            InstitutionMember.objects.filter(
                user=coordinator,
                institution=self.institution,
                role=InstitutionMember.Role.COORDINATOR,
            ).count(),
            1,
        )

    def test_accepted_invitation_cannot_be_reused(self):
        raw_token, invitation = self.create_invitation()
        invitation.status = CoordinatorInvitation.Status.ACCEPTED
        invitation.accepted_at = timezone.now()
        invitation.save(update_fields=("status", "accepted_at"))

        response = self.client.post(
            "/api/v1/institutions/coordinator-invitations/accept/",
            {
                "token": raw_token,
                "email": "coordinator@example.edu",
                "first_name": "Casey",
                "last_name": "Coordinator",
                "password": self.password,
                "password_confirm": self.password,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)

    def test_revoked_invitation_cannot_be_accepted(self):
        raw_token, invitation = self.create_invitation()
        invitation.status = CoordinatorInvitation.Status.REVOKED
        invitation.save(update_fields=("status",))

        response = self.client.post(
            "/api/v1/institutions/coordinator-invitations/accept/",
            {
                "token": raw_token,
                "email": "coordinator@example.edu",
                "first_name": "Casey",
                "last_name": "Coordinator",
                "password": self.password,
                "password_confirm": self.password,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)

    def test_existing_institution_admin_membership_is_not_overwritten(self):
        existing_admin = User.objects.create_user(
            email="existing-admin@example.edu",
            password=self.password,
            account_type=User.AccountType.INSTITUTION_ADMIN,
        )
        InstitutionMember.objects.create(
            user=existing_admin,
            institution=self.institution,
            role=InstitutionMember.Role.INSTITUTION_ADMIN,
            status=InstitutionMember.Status.ACTIVE,
            joined_at=timezone.now(),
        )
        raw_token, _ = self.create_invitation("existing-admin@example.edu")
        self.client.force_authenticate(user=existing_admin)

        response = self.client.post(
            "/api/v1/institutions/coordinator-invitations/accept/",
            {"token": raw_token, "email": existing_admin.email},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        existing_admin.refresh_from_db()
        membership = InstitutionMember.objects.get(
            user=existing_admin,
            institution=self.institution,
        )
        self.assertEqual(membership.role, InstitutionMember.Role.INSTITUTION_ADMIN)

    def test_institution_admin_membership_cannot_be_overwritten_for_student_account(self):
        existing_admin = User.objects.create_user(
            email="student-with-admin-membership@example.edu",
            password=self.password,
        )
        InstitutionMember.objects.create(
            user=existing_admin,
            institution=self.institution,
            role=InstitutionMember.Role.INSTITUTION_ADMIN,
            status=InstitutionMember.Status.ACTIVE,
            joined_at=timezone.now(),
        )
        raw_token, _ = self.create_invitation(existing_admin.email)
        self.client.force_authenticate(user=existing_admin)

        response = self.client.post(
            "/api/v1/institutions/coordinator-invitations/accept/",
            {"token": raw_token, "email": existing_admin.email},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        membership = InstitutionMember.objects.get(
            user=existing_admin,
            institution=self.institution,
        )
        self.assertEqual(membership.role, InstitutionMember.Role.INSTITUTION_ADMIN)
        self.assertEqual(existing_admin.account_type, User.AccountType.STUDENT)

    def test_existing_coordinator_cannot_join_multiple_institutions(self):
        coordinator = User.objects.create_user(
            email="multi-coordinator@example.edu",
            password=self.password,
            account_type=User.AccountType.STUDENT,
        )
        other = Institution.objects.create(
            name="Other Campus",
            institution_type="College",
            email="other-campus@example.edu",
            phone="+1-555-0100",
            address="1 Other Road",
            city="Springfield",
            state="IL",
            registered_by=self.admin,
            status=Institution.Status.APPROVED,
        )
        InstitutionMember.objects.create(
            user=coordinator,
            institution=other,
            role=InstitutionMember.Role.COORDINATOR,
            status=InstitutionMember.Status.ACTIVE,
            joined_at=timezone.now(),
        )
        raw_token, _ = self.create_invitation("multi-coordinator@example.edu")
        self.client.force_authenticate(user=coordinator)

        response = self.client.post(
            "/api/v1/institutions/coordinator-invitations/accept/",
            {"token": raw_token, "email": coordinator.email},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertFalse(
            InstitutionMember.objects.filter(
                user=coordinator,
                institution=self.institution,
            ).exists()
        )

    def test_suspending_institution_blocks_invitation_acceptance(self):
        raw_token, _ = self.create_invitation()
        self.institution.status = Institution.Status.SUSPENDED
        self.institution.save(update_fields=("status",))

        response = self.client.post(
            "/api/v1/institutions/coordinator-invitations/accept/",
            {
                "token": raw_token,
                "email": "coordinator@example.edu",
                "first_name": "Casey",
                "last_name": "Coordinator",
                "password": self.password,
                "password_confirm": self.password,
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertFalse(User.objects.filter(email="coordinator@example.edu").exists())

    def test_student_cannot_invite_or_revoke_invitations(self):
        student = User.objects.create_user(
            email="student@example.edu",
            password=self.password,
        )
        self.client.force_authenticate(user=student)

        invite = self.client.post(
            "/api/v1/institutions/me/coordinator-invitations/",
            {"email": "coordinator@example.edu"},
            format="json",
        )

        self.assertEqual(invite.status_code, status.HTTP_403_FORBIDDEN)

    def test_ordinary_student_and_anonymous_user_cannot_access_coordinator_dashboard(self):
        student = User.objects.create_user(
            email="ordinary-dashboard-student@example.edu",
            password=self.password,
        )
        self.client.force_authenticate(user=student)

        student_response = self.client.get(
            "/api/v1/institutions/coordinator/dashboard/"
        )
        self.client.force_authenticate(user=None)
        anonymous_response = self.client.get(
            "/api/v1/institutions/coordinator/dashboard/"
        )

        self.assertEqual(student_response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(anonymous_response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_coordinator_cannot_access_institution_admin_management_endpoints(self):
        coordinator = User.objects.create_user(
            email="restricted-coordinator@example.edu",
            password=self.password,
        )
        InstitutionMember.objects.create(
            user=coordinator,
            institution=self.institution,
            role=InstitutionMember.Role.COORDINATOR,
            status=InstitutionMember.Status.ACTIVE,
            joined_at=timezone.now(),
        )
        _, invitation = self.create_invitation("managed-invitation@example.edu")
        self.client.force_authenticate(user=coordinator)
        base = "/api/v1/institutions/me/coordinator-invitations/"

        responses = (
            self.client.get(base),
            self.client.post(
                base,
                {"email": "another-invite@example.edu"},
                format="json",
            ),
            self.client.patch(
                f"{base}{invitation.pk}/revoke/",
                {},
                format="json",
            ),
            self.client.post(
                f"{base}{invitation.pk}/resend/",
                {},
                format="json",
            ),
            self.client.get("/api/v1/institutions/me/coordinators/"),
        )

        self.assertEqual(
            [response.status_code for response in responses],
            [status.HTTP_403_FORBIDDEN] * 5,
        )

    def test_pending_invitation_can_be_revoked(self):
        self.authenticate_admin()
        raw_token, invitation = self.create_invitation()

        response = self.client.patch(
            f"/api/v1/institutions/me/coordinator-invitations/{invitation.pk}/revoke/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        invitation.refresh_from_db()
        self.assertEqual(invitation.status, CoordinatorInvitation.Status.REVOKED)

        accept = self.client.post(
            "/api/v1/institutions/coordinator-invitations/accept/",
            {
                "token": raw_token,
                "email": "coordinator@example.edu",
                "first_name": "Casey",
                "last_name": "Coordinator",
                "password": self.password,
                "password_confirm": self.password,
            },
            format="json",
        )
        self.assertEqual(accept.status_code, status.HTTP_409_CONFLICT)

    def test_coordinator_dashboard_uses_membership_scope(self):
        coordinator = User.objects.create_user(
            email="dashboard-coordinator@example.edu",
            password=self.password,
            account_type=User.AccountType.STUDENT,
        )
        InstitutionMember.objects.create(
            user=coordinator,
            institution=self.institution,
            role=InstitutionMember.Role.COORDINATOR,
            status=InstitutionMember.Status.ACTIVE,
            joined_at=timezone.now(),
        )
        self.client.force_authenticate(user=coordinator)

        response = self.client.get(
            "/api/v1/institutions/coordinator/dashboard/"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["id"], self.institution.pk)

        student_response = self.client.get(
            "/api/v1/institutions/me/"
        )
        self.assertEqual(student_response.status_code, status.HTTP_403_FORBIDDEN)


class CoordinatorInvitationConcurrencyTests(TransactionTestCase):
    password = "StrongPassword!42"

    def setUp(self):
        self.admin = User.objects.create_user(
            email="concurrent-admin@example.edu",
            password=self.password,
            account_type=User.AccountType.INSTITUTION_ADMIN,
        )
        self.institution = Institution.objects.create(
            name="Concurrent Campus",
            institution_type="University",
            email="concurrent-campus@example.edu",
            phone="+1-555-0188",
            address="88 Campus Road",
            city="Springfield",
            state="IL",
            registered_by=self.admin,
            status=Institution.Status.APPROVED,
        )
        InstitutionMember.objects.create(
            user=self.admin,
            institution=self.institution,
            role=InstitutionMember.Role.INSTITUTION_ADMIN,
            status=InstitutionMember.Status.ACTIVE,
            joined_at=timezone.now(),
        )
        self.raw_token = "concurrent-accept-revoke-token"
        self.invitation = CoordinatorInvitation.objects.create(
            institution=self.institution,
            email="concurrent-coordinator@example.edu",
            token_hash=hashlib.sha256(
                self.raw_token.encode("utf-8")
            ).hexdigest(),
            created_by=self.admin,
            expires_at=timezone.now() + timedelta(hours=72),
        )

    def test_acceptance_and_revocation_cannot_both_succeed(self):
        barrier = Barrier(2)
        revoke_url = (
            "/api/v1/institutions/me/coordinator-invitations/"
            f"{self.invitation.pk}/revoke/"
        )
        accept_url = "/api/v1/institutions/coordinator-invitations/accept/"
        accept_data = {
            "token": self.raw_token,
            "email": self.invitation.email,
            "first_name": "Casey",
            "last_name": "Coordinator",
            "password": self.password,
            "password_confirm": self.password,
        }

        def revoke_invitation():
            close_old_connections()
            try:
                client = APIClient()
                client.force_authenticate(user=self.admin)
                barrier.wait(timeout=10)
                response = client.patch(revoke_url, {}, format="json")
                return response.status_code
            finally:
                close_old_connections()

        def accept_invitation():
            close_old_connections()
            try:
                client = APIClient()
                barrier.wait(timeout=10)
                response = client.post(accept_url, accept_data, format="json")
                return response.status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            revoke_future = executor.submit(revoke_invitation)
            accept_future = executor.submit(accept_invitation)
            revoke_status = revoke_future.result(timeout=30)
            accept_status = accept_future.result(timeout=30)

        self.invitation.refresh_from_db()
        self.assertIn(revoke_status, (status.HTTP_200_OK, status.HTTP_409_CONFLICT))
        self.assertIn(accept_status, (status.HTTP_200_OK, status.HTTP_409_CONFLICT))
        self.assertEqual(
            sum(
                result == status.HTTP_200_OK
                for result in (revoke_status, accept_status)
            ),
            1,
        )

        membership_exists = InstitutionMember.objects.filter(
            user__email=self.invitation.email,
            institution=self.institution,
            role=InstitutionMember.Role.COORDINATOR,
            status=InstitutionMember.Status.ACTIVE,
        ).exists()
        if revoke_status == status.HTTP_200_OK:
            self.assertEqual(
                self.invitation.status,
                CoordinatorInvitation.Status.REVOKED,
            )
            self.assertEqual(accept_status, status.HTTP_409_CONFLICT)
            self.assertFalse(membership_exists)
        else:
            self.assertEqual(
                self.invitation.status,
                CoordinatorInvitation.Status.ACCEPTED,
            )
            self.assertEqual(revoke_status, status.HTTP_409_CONFLICT)
            self.assertTrue(membership_exists)


class ProductionEmailConfigurationTests(SimpleTestCase):
    settings_module_path = Path(__file__).resolve().parents[1]
    settings_import = (
        "import eventsphere.settings as settings; "
        "print(settings.EMAIL_BACKEND)"
    )

    def run_settings_import(self, email_environment):
        environment = os.environ.copy()
        for key in (
            "EMAIL_BACKEND",
            "EMAIL_HOST",
            "EMAIL_PORT",
            "EMAIL_HOST_USER",
            "EMAIL_HOST_PASSWORD",
            "EMAIL_USE_TLS",
            "EMAIL_USE_SSL",
            "DEFAULT_FROM_EMAIL",
        ):
            environment.pop(key, None)
        environment.update(
            {
                "DJANGO_SECRET_KEY": "test-settings-secret",
                "DJANGO_DEBUG": "False",
                **email_environment,
            }
        )
        return subprocess.run(
            [sys.executable, "-c", self.settings_import],
            cwd=self.settings_module_path,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_local_debug_configuration_keeps_console_email_default(self):
        environment = os.environ.copy()
        environment.update(
            {
                "DJANGO_SECRET_KEY": "test-settings-secret",
                "DJANGO_DEBUG": "True",
                "EMAIL_BACKEND": "",
            }
        )
        result = subprocess.run(
            [sys.executable, "-c", self.settings_import],
            cwd=self.settings_module_path,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.strip(),
            "django.core.mail.backends.console.EmailBackend",
        )

    def test_production_rejects_console_backend(self):
        result = self.run_settings_import(
            {
                "EMAIL_BACKEND": "django.core.mail.backends.console.EmailBackend",
                "DEFAULT_FROM_EMAIL": "noreply@example.edu",
            }
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("console email backend", result.stderr.lower())

    def test_production_requires_smtp_configuration_without_contacting_provider(self):
        missing_configuration = self.run_settings_import(
            {
                "EMAIL_BACKEND": "django.core.mail.backends.smtp.EmailBackend",
                "DEFAULT_FROM_EMAIL": "noreply@example.edu",
            }
        )
        configured_without_delivery = self.run_settings_import(
            {
                "EMAIL_BACKEND": "django.core.mail.backends.smtp.EmailBackend",
                "EMAIL_HOST": "smtp.example.test",
                "EMAIL_PORT": "587",
                "EMAIL_HOST_USER": "test-user",
                "EMAIL_HOST_PASSWORD": "test-password",
                "EMAIL_USE_TLS": "True",
                "EMAIL_USE_SSL": "False",
                "DEFAULT_FROM_EMAIL": "noreply@example.edu",
            }
        )

        self.assertNotEqual(missing_configuration.returncode, 0)
        self.assertIn("EMAIL_HOST", missing_configuration.stderr)
        self.assertEqual(configured_without_delivery.returncode, 0)
