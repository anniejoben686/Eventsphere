# EventSphere — Phase 1 and Phase 2

Phase 1 and Phase 2 provide a PostgreSQL-backed Django REST API, custom
four-category user model, JWT authentication, institution registration and
verification, and separate platform/institution administration APIs.

## Requirements

- Python 3.13 (or a compatible Python 3 release)
- PostgreSQL

## Local setup (Windows PowerShell)

1. Create and activate a virtual environment, then install dependencies:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env`. Set a private random value for
   `DJANGO_SECRET_KEY` and enter the PostgreSQL database name, user, password,
   host, and port. `.env` is excluded from Git.

3. Create an empty PostgreSQL database using your PostgreSQL administrator or
   your preferred database tool. Set the database owner/role in `.env` to a
   role that can create tables in that database.

4. Apply migrations and check the project:

   ```powershell
   python manage.py migrate
   python manage.py check
   ```

5. To create a platform administrator, run:

   ```powershell
   python manage.py createsuperuser
   ```

   The command prompts for an email and password and creates a
   `PLATFORM_ADMIN` with staff, superuser, and active flags. Public student
   registration always creates a `STUDENT`; institution registration creates
   an `INSTITUTION_ADMIN` through its protected workflow.

6. Start the development server:

   ```powershell
   python manage.py runserver
   ```

The database configured in `.env` is used for both the application and tests.
The test runner creates a temporary database named `test_<DB_NAME>`, runs the
tests against PostgreSQL, and removes that temporary database when finished.
The PostgreSQL role therefore needs permission to create databases. Do not use
an existing database named `test_<DB_NAME>` for unrelated data; Django manages
that database during tests.

## Phase 1 authentication endpoints

All endpoints are prefixed with `/api/v1/auth/`.

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| POST | `register/` | Public | Register a student |
| POST | `login/` | Public | Obtain access and refresh tokens |
| POST | `refresh/` | Public | Rotate/refresh JWT tokens |
| POST | `logout/` | Bearer token | Blacklist this user's refresh token |
| GET | `me/` | Bearer token | Get the authenticated user's profile |

Interactive API documentation is available at `/api/docs/`; the OpenAPI schema
is at `/api/schema/`.

## Postman quick start

Set the Postman base URL to `http://127.0.0.1:8000`.
For JSON requests, select **Body → raw → JSON** and set
`Content-Type: application/json`.

### Register — `POST /api/v1/auth/register/`

```json
{
  "email": "student@example.edu",
  "first_name": "Casey",
  "last_name": "Student",
  "password": "Use-A-Strong-Unique-Password-42!",
  "password_confirm": "Use-A-Strong-Unique-Password-42!"
}
```

Successful response (`201 Created`):

```json
{
  "id": 1,
  "email": "student@example.edu",
  "first_name": "Casey",
  "last_name": "Student",
  "account_type": "STUDENT",
  "date_joined": "2026-01-01T12:00:00Z"
}
```

The password is hashed in the database and is never returned by the API.
Duplicate addresses, invalid email addresses, and password validation errors
return `400 Bad Request`.

### Login — `POST /api/v1/auth/login/`

```json
{
  "email": "student@example.edu",
  "password": "Use-A-Strong-Unique-Password-42!"
}
```

Successful response (`200 OK`) contains `access` and `refresh` JWTs. Copy the
access token into Postman's **Authorization → Bearer Token** field before
calling protected endpoints.

### Get profile — `GET /api/v1/auth/me/`

Send the access token as a Bearer token. The response includes the account's
public profile fields and never includes password data. Without a valid token,
the response is `401 Unauthorized`.

### Refresh tokens — `POST /api/v1/auth/refresh/`

```json
{
  "refresh": "<refresh token from login>"
}
```

The response contains a new access token and rotated refresh token; use the
new refresh token for subsequent refreshes.

### Logout — `POST /api/v1/auth/logout/`

Send the access token as a Bearer token and the current refresh token in JSON:

```json
{
  "refresh": "<current refresh token>"
}
```

Successful logout returns `205 Reset Content` and blacklists that refresh
token. The endpoint requires authentication and rejects a refresh token that
belongs to another user.

## Tests

Run the authentication tests against PostgreSQL with:

```powershell
python manage.py test accounts
```

## Phase 2 institution registration and administration

The four `User.account_type` values are `STUDENT`, `PLATFORM_ADMIN`,
`INSTITUTION_ADMIN`, and `COORDINATOR`. `InstitutionMember` separately records
the user's role and status at an institution. A registering admin account is
created as `INSTITUTION_ADMIN`, but its membership is `PENDING` until a
Platform Admin approves the institution. A signed-in existing student can
register themselves as an institution admin; the request changes only their
account type and preserves their password and profile. An existing account
cannot be associated by someone else.

### Institution endpoints

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| POST | `/api/v1/institutions/register/` | Public, or signed in as the existing initial admin | Register an institution and pending initial admin |
| GET | `/api/v1/institutions/me/` | Active Institution Admin of an approved institution | View own institution |
| PATCH | `/api/v1/institutions/me/` | Active Institution Admin of an approved institution | Update permitted profile fields |
| GET | `/api/v1/institutions/me/members/` | Active Institution Admin of an approved institution | List own institution members |

Example institution registration:

```json
{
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
  "admin_password": "Use-A-Strong-Unique-Password-42!"
}
```

The response is `201 Created`; both the institution and membership start as
`PENDING`. If the initial admin email already belongs to an account, only that
authenticated account may register it. Omit `admin_password` in that case;
existing passwords and profile fields are never replaced. Do not send an
`account_type` or membership `role`; the workflow assigns them.

### Platform Admin endpoints

All routes below require a JWT Bearer token for an active account with
`account_type=PLATFORM_ADMIN`, `is_staff=True`, and `is_superuser=True`.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/v1/admin/dashboard/` | Live institution and user counts |
| GET | `/api/v1/admin/institutions/` | Paginated institution list |
| GET | `/api/v1/admin/institutions/{id}/` | Institution and initial-admin details |
| PATCH | `/api/v1/admin/institutions/{id}/approve/` | Approve a pending institution |
| PATCH | `/api/v1/admin/institutions/{id}/reject/` | Reject a pending institution |
| PATCH | `/api/v1/admin/institutions/{id}/suspend/` | Suspend an approved institution |
| PATCH | `/api/v1/admin/institutions/{id}/reactivate/` | Reactivate a suspended institution |
| GET | `/api/v1/admin/users/` | Paginated user list |

The institution list supports `?status=PENDING`, `?search=north`, `?page=2`,
and `?page_size=10`. Rejection and suspension requests require a reason:

```json
{
  "reason": "The institution details could not be verified."
}
```

Approval accepts an empty JSON object (`{}`). Successful transitions return
the updated institution; invalid transitions return `409 Conflict`.

### Postman approval flow

1. Register an institution using `POST /api/v1/institutions/register/`.
2. Log in as a Platform Admin at `POST /api/v1/auth/login/`; set the returned
   access token as the Bearer token for `/api/v1/admin/` requests.
3. Find the registration with `GET /api/v1/admin/institutions/?status=PENDING`.
4. Approve with `PATCH /api/v1/admin/institutions/{id}/approve/` and `{}`.
5. Log in as the institution admin and call
   `GET /api/v1/institutions/me/` or
   `GET /api/v1/institutions/me/members/`. Before approval these routes return
   `403 Forbidden`.

The built-in Django `/admin/` site is a server-rendered staff interface for
trusted Django administrators. The EventSphere `/api/v1/admin/` routes are
custom REST APIs protected by the existing JWT authentication and explicit
Platform Admin role/flag checks; they are intended for the platform dashboard.

## API documentation

Interactive documentation is available at `/api/docs/`; the OpenAPI schema is
at `/api/schema/`.

## Tests

Run the complete suite against PostgreSQL with:

```powershell
python manage.py test
```

Tests cover Phase 1 authentication and Phase 2 registration, role assignment,
verification transitions, dashboard statistics, access control, and
institution-admin scoping. Tests use a temporary PostgreSQL test database.

## Project layout

- `eventsphere/settings.py`: PostgreSQL, environment, REST framework, JWT,
  static/media, and API documentation settings.
- `accounts/models.py`: custom email-login user and account-type choices.
- `accounts/serializers.py`: input validation, safe profile output, and token
  handling.
- `accounts/views.py` / `accounts/urls.py`: authentication API views and routes.
- `accounts/permissions.py`: object-level self-access permission.
- `accounts/migrations/0001_initial.py`: initial custom-user schema.
- `accounts/tests.py`: automated PostgreSQL-backed API tests.
- `institutions/models.py`: institutions and institution-specific memberships.
- `institutions/serializers.py`, `views.py`, and `permissions.py`: registration
  and scoped institution-admin APIs.
- `admin_panel/`: JWT-protected platform dashboard, institution review, and
  user listing APIs.
- `institutions/migrations/` and `accounts/migrations/`: versioned schema
  changes; existing Phase 1 migrations remain unchanged.

No CORS package is enabled because Phase 1 has no browser frontend requiring
cross-origin API access. Configure an explicit allowed-origin policy when the
frontend is introduced.

## Phase 3 coordinator invitations

Coordinator permissions are institution-scoped. An accepted invitation creates
an active `COORDINATOR` `InstitutionMember`; it does not change
`User.account_type`. Existing student accounts keep their profile, password,
and student account type.

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| POST | `/api/v1/institutions/me/coordinator-invitations/` | Active Institution Admin, approved institution | Invite a coordinator |
| GET | `/api/v1/institutions/me/coordinator-invitations/` | Active Institution Admin, approved institution | List pending invitations |
| PATCH | `/api/v1/institutions/me/coordinator-invitations/{id}/revoke/` | Active Institution Admin, approved institution | Revoke an invitation |
| POST | `/api/v1/institutions/me/coordinator-invitations/{id}/resend/` | Active Institution Admin, approved institution | Replace an invitation and resend |
| GET | `/api/v1/institutions/me/coordinators/` | Active Institution Admin, approved institution | List coordinators |
| GET | `/api/v1/institutions/coordinator-invitations/validate/?token=...` | Public, rate limited | Validate an invitation |
| POST | `/api/v1/institutions/coordinator-invitations/accept/` | Public, rate limited | Accept and create/activate a membership |
| GET | `/api/v1/institutions/coordinator/dashboard/` | Active coordinator | View assigned institution |

Invitation tokens are generated with `secrets.token_urlsafe()`, stored only as
SHA-256 hashes, and expire after `COORDINATOR_INVITE_EXPIRY_HOURS`. Invitations
are single-use and cannot be reused after acceptance or revocation.

Existing accounts must sign in with the invited email to accept. Existing
Institution Admin memberships and existing memberships in another institution
cannot be overwritten or duplicated.

Configure the following environment variables when needed:

```text
EMAIL_BACKEND
EMAIL_HOST
EMAIL_PORT
EMAIL_HOST_USER
EMAIL_HOST_PASSWORD
EMAIL_USE_TLS
EMAIL_USE_SSL
DEFAULT_FROM_EMAIL
COORDINATOR_INVITE_EXPIRY_HOURS
COORDINATOR_INVITE_BASE_URL
INVITATION_VALIDATION_RATE
INVITATION_ACCEPTANCE_RATE
```

The default email backend is the Django console backend, so invitations are
printed to the development server console when no SMTP backend is configured.

## Deferred to Phase 3 and later

Event management, student profiles, event registration and attendance,
recommendations, and Telegram notifications.
