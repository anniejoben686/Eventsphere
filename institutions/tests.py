from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

from .models import Institution, InstitutionMember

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
