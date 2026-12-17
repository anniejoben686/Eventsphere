from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from institutions.models import Institution, InstitutionMember

User = get_user_model()


class PlatformAdminAPITests(APITestCase):
    password = "StrongPassword!42"

    def setUp(self):
        self.platform_admin = User.objects.create_superuser(
            email="platform@example.edu",
            password=self.password,
        )
        self.student = User.objects.create_user(
            email="student@example.edu",
            password=self.password,
        )
        self.client.force_authenticate(user=self.platform_admin)

    def create_institution(self, suffix, status_value=Institution.Status.PENDING):
        admin = User.objects.create_user(
            email=f"admin-{suffix}@example.edu",
            password=self.password,
            account_type=User.AccountType.INSTITUTION_ADMIN,
        )
        institution = Institution.objects.create(
            name=f"Campus {suffix}",
            institution_type="University",
            email=f"office-{suffix}@example.edu",
            phone="+1-555-0100",
            address="10 College Road",
            city="Springfield",
            state="IL",
            registered_by=admin,
            status=status_value,
        )
        member_status = {
            Institution.Status.PENDING: InstitutionMember.Status.PENDING,
            Institution.Status.APPROVED: InstitutionMember.Status.ACTIVE,
            Institution.Status.REJECTED: InstitutionMember.Status.PENDING,
            Institution.Status.SUSPENDED: InstitutionMember.Status.SUSPENDED,
        }[status_value]
        member = InstitutionMember.objects.create(
            user=admin,
            institution=institution,
            role=InstitutionMember.Role.INSTITUTION_ADMIN,
            status=member_status,
            joined_at=(
                timezone.now()
                if member_status == InstitutionMember.Status.ACTIVE
                else None
            ),
        )
        return institution, member

    def test_platform_admin_can_access_dashboard_with_database_counts(self):
        self.create_institution("pending")
        self.create_institution("approved", Institution.Status.APPROVED)
        self.create_institution("rejected", Institution.Status.REJECTED)
        self.create_institution("suspended", Institution.Status.SUSPENDED)

        response = self.client.get("/api/v1/admin/dashboard/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["total_institutions"], 4)
        self.assertEqual(response.data["pending_institutions"], 1)
        self.assertEqual(response.data["approved_institutions"], 1)
        self.assertEqual(response.data["rejected_institutions"], 1)
        self.assertEqual(response.data["suspended_institutions"], 1)
        self.assertEqual(
            response.data["total_students"],
            User.objects.filter(account_type=User.AccountType.STUDENT).count(),
        )
        self.assertEqual(response.data["total_users"], User.objects.count())

    def test_platform_dashboard_uses_existing_jwt_authentication(self):
        self.client.force_authenticate(user=None)
        login = self.client.post(
            "/api/v1/auth/login/",
            {"email": self.platform_admin.email, "password": self.password},
            format="json",
        )
        self.assertEqual(login.status_code, status.HTTP_200_OK)
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {login.data['access']}"
        )

        response = self.client.get("/api/v1/admin/dashboard/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_student_cannot_access_platform_dashboard_or_institution_list(self):
        self.client.force_authenticate(user=self.student)

        dashboard = self.client.get("/api/v1/admin/dashboard/")
        institutions = self.client.get("/api/v1/admin/institutions/")

        self.assertEqual(dashboard.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(institutions.status_code, status.HTTP_403_FORBIDDEN)

    def test_platform_admin_permission_requires_secure_superuser_flags(self):
        role_admin = User.objects.create_user(
            email="role-admin@example.edu",
            password=self.password,
            account_type=User.AccountType.PLATFORM_ADMIN,
        )
        self.assertFalse(role_admin.is_staff)
        self.client.force_authenticate(user=role_admin)

        response = self.client.get("/api/v1/admin/dashboard/")

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.student)
        self.student.is_staff = True
        self.student.save(update_fields=("is_staff",))
        staff_student_response = self.client.get("/api/v1/admin/dashboard/")
        self.assertEqual(
            staff_student_response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_institution_list_supports_status_search_and_pagination(self):
        self.create_institution("north")
        self.create_institution("south")
        self.create_institution("approved", Institution.Status.APPROVED)

        response = self.client.get(
            "/api/v1/admin/institutions/?status=PENDING&search=north&page_size=1"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["name"], "Campus north")

    def test_invalid_institution_status_filter_is_rejected(self):
        response = self.client.get(
            "/api/v1/admin/institutions/?status=UNKNOWN"
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_platform_admin_can_view_institution_detail_and_initial_admin(self):
        institution, member = self.create_institution("detail")

        response = self.client.get(
            f"/api/v1/admin/institutions/{institution.pk}/"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data["initial_admin"]["user"]["email"],
            member.user.email,
        )
        self.assertEqual(
            response.data["initial_admin"]["membership_status"],
            InstitutionMember.Status.PENDING,
        )
        self.assertNotIn(
            "password",
            response.data["initial_admin"]["user"],
        )

    def test_approval_activates_initial_admin_membership_and_records_reviewer(self):
        institution, member = self.create_institution("approve")

        response = self.client.patch(
            f"/api/v1/admin/institutions/{institution.pk}/approve/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        institution.refresh_from_db()
        member.refresh_from_db()
        self.assertEqual(institution.status, Institution.Status.APPROVED)
        self.assertEqual(institution.verified_by, self.platform_admin)
        self.assertIsNotNone(institution.verified_at)
        self.assertEqual(member.status, InstitutionMember.Status.ACTIVE)
        self.assertIsNotNone(member.joined_at)

    def test_platform_admin_can_reject_pending_registration_with_reason(self):
        institution, _ = self.create_institution("reject")
        endpoint = f"/api/v1/admin/institutions/{institution.pk}/reject/"

        missing_reason = self.client.patch(endpoint, {}, format="json")
        response = self.client.patch(
            endpoint,
            {"reason": "The institution details could not be verified."},
            format="json",
        )

        self.assertEqual(missing_reason.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        institution.refresh_from_db()
        self.assertEqual(institution.status, Institution.Status.REJECTED)
        self.assertEqual(institution.verified_by, self.platform_admin)
        self.assertEqual(
            institution.rejection_reason,
            "The institution details could not be verified.",
        )

    def test_platform_admin_can_suspend_and_reactivate_with_audit_details(self):
        institution, member = self.create_institution(
            "lifecycle",
            Institution.Status.APPROVED,
        )
        suspend_endpoint = (
            f"/api/v1/admin/institutions/{institution.pk}/suspend/"
        )

        missing_reason = self.client.patch(
            suspend_endpoint,
            {"reason": "   "},
            format="json",
        )
        suspended = self.client.patch(
            suspend_endpoint,
            {"reason": "Verification documents expired."},
            format="json",
        )

        self.assertEqual(missing_reason.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(suspended.status_code, status.HTTP_200_OK)
        institution.refresh_from_db()
        member.refresh_from_db()
        self.assertEqual(institution.status, Institution.Status.SUSPENDED)
        self.assertEqual(institution.suspended_by, self.platform_admin)
        self.assertIsNotNone(institution.suspended_at)
        self.assertEqual(member.status, InstitutionMember.Status.SUSPENDED)

        reactivated = self.client.patch(
            f"/api/v1/admin/institutions/{institution.pk}/reactivate/",
            {},
            format="json",
        )

        self.assertEqual(reactivated.status_code, status.HTTP_200_OK)
        institution.refresh_from_db()
        member.refresh_from_db()
        self.assertEqual(institution.status, Institution.Status.APPROVED)
        self.assertEqual(institution.reactivated_by, self.platform_admin)
        self.assertIsNotNone(institution.reactivated_at)
        self.assertEqual(member.status, InstitutionMember.Status.ACTIVE)

    def test_invalid_status_transitions_return_conflict(self):
        pending, _ = self.create_institution("still-pending")
        approved, _ = self.create_institution(
            "already-approved",
            Institution.Status.APPROVED,
        )

        suspend_pending = self.client.patch(
            f"/api/v1/admin/institutions/{pending.pk}/suspend/",
            {"reason": "Not approved."},
            format="json",
        )
        approve_twice = self.client.patch(
            f"/api/v1/admin/institutions/{approved.pk}/approve/",
            {},
            format="json",
        )

        self.assertEqual(suspend_pending.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(approve_twice.status_code, status.HTTP_409_CONFLICT)

    def test_user_listing_omits_passwords(self):
        response = self.client.get("/api/v1/admin/users/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(response.data["count"], 2)
        self.assertNotIn("password", response.data["results"][0])

    def test_superuser_creation_enforces_platform_admin_flags(self):
        with self.assertRaisesMessage(ValueError, "must have a password"):
            User.objects.create_superuser(email="no-password@example.edu")
        with self.assertRaisesMessage(ValueError, "is_active=True"):
            User.objects.create_superuser(
                email="inactive-admin@example.edu",
                password=self.password,
                is_active=False,
            )
        with self.assertRaisesMessage(ValueError, "PLATFORM_ADMIN"):
            User.objects.create_superuser(
                email="student-superuser@example.edu",
                password=self.password,
                account_type=User.AccountType.STUDENT,
            )
