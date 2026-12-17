from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

User = get_user_model()


class AuthenticationAPITests(APITestCase):
    password = "StrongPassword!42"

    def register(self, **overrides):
        data = {
            "email": "student@example.edu",
            "first_name": "Casey",
            "last_name": "Student",
            "password": self.password,
            "password_confirm": self.password,
        }
        data.update(overrides)
        return self.client.post("/api/v1/auth/register/", data, format="json")

    def create_user(self, **overrides):
        values = {
            "email": "student@example.edu",
            "password": self.password,
            "first_name": "Casey",
            "last_name": "Student",
        }
        values.update(overrides)
        return User.objects.create_user(**values)

    def login(self, email="student@example.edu", password=None):
        return self.client.post(
            "/api/v1/auth/login/",
            {"email": email, "password": password or self.password},
            format="json",
        )

    def test_student_registration_succeeds_and_does_not_expose_password(self):
        response = self.register()

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["account_type"], User.AccountType.STUDENT)
        self.assertNotIn("password", response.data)
        self.assertNotIn("password_confirm", response.data)

    def test_duplicate_email_registration_fails_case_insensitively(self):
        self.create_user()

        response = self.register(email="STUDENT@example.edu")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(User.objects.count(), 1)

    def test_invalid_email_registration_fails(self):
        response = self.register(email="not-an-email")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(User.objects.exists())

    def test_password_is_hashed(self):
        self.register()
        user = User.objects.get(email="student@example.edu")

        self.assertNotEqual(user.password, self.password)
        self.assertTrue(user.check_password(self.password))

    def test_student_can_log_in_with_email_and_password(self):
        self.create_user()

        response = self.login()

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)

    def test_incorrect_password_is_rejected(self):
        self.create_user()

        response = self.login(password="incorrect-password")

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_inactive_user_cannot_log_in(self):
        self.create_user(is_active=False)

        response = self.login()

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_authenticated_user_can_retrieve_own_profile(self):
        user = self.create_user()
        self.client.force_authenticate(user=user)

        response = self.client.get("/api/v1/auth/me/")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["email"], user.email)
        self.assertNotIn("password", response.data)

    def test_unauthenticated_user_cannot_retrieve_profile(self):
        response = self.client.get("/api/v1/auth/me/")

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_public_registration_cannot_create_platform_admin(self):
        response = self.register(account_type=User.AccountType.PLATFORM_ADMIN)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(User.objects.exists())

    def test_create_superuser_assigns_platform_admin_type(self):
        user = User.objects.create_superuser(
            email="admin@example.edu",
            password=self.password,
        )

        self.assertEqual(user.account_type, User.AccountType.PLATFORM_ADMIN)
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.is_active)

    def test_profile_endpoint_does_not_allow_account_modification(self):
        user = self.create_user()
        self.client.force_authenticate(user=user)

        response = self.client.patch(
            "/api/v1/auth/me/",
            {"email": "changed@example.edu"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
        user.refresh_from_db()
        self.assertEqual(user.email, "student@example.edu")

    def test_jwt_refresh_returns_a_new_access_token(self):
        self.create_user()
        login_response = self.login()

        response = self.client.post(
            "/api/v1/auth/refresh/",
            {"refresh": login_response.data["refresh"]},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("access", response.data)

    def test_logout_blacklists_the_refresh_token(self):
        user = self.create_user()
        refresh = str(RefreshToken.for_user(user))
        self.client.force_authenticate(user=user)

        logout_response = self.client.post(
            "/api/v1/auth/logout/",
            {"refresh": refresh},
            format="json",
        )
        refresh_response = self.client.post(
            "/api/v1/auth/refresh/",
            {"refresh": refresh},
            format="json",
        )

        self.assertEqual(
            logout_response.status_code,
            status.HTTP_205_RESET_CONTENT,
        )
        self.assertEqual(
            refresh_response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
