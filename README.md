# Backend setup

1. Install and start PostgreSQL, then create the database:

   ```sql
   CREATE DATABASE db_lendora;
   ```

2. Set `DB_PASSWORD` in the local, git-ignored `.env` file.
3. Install dependencies, apply migrations (including the resource tables), and start Django:

   ```powershell
   .\env\Scripts\python.exe -m pip install -r requirements.txt
   .\env\Scripts\python.exe manage.py migrate
   .\env\Scripts\python.exe manage.py runserver
   ```

The local `.env` file must set `DJANGO_ENV=development` explicitly. Development defaults to `DEBUG=True`, localhost hosts, and a process-generated signing key when `DJANGO_SECRET_KEY` is blank. Django refuses to start if `DJANGO_ENV` is missing; use stable local keys if you need sessions or tokens to survive a restart.

## Production settings

Set `DJANGO_ENV=production` and `DJANGO_DEBUG=false`. Production startup requires separate, randomly generated `DJANGO_SECRET_KEY` and `JWT_SIGNING_KEY` values (at least 50 characters each), explicit `DJANGO_ALLOWED_HOSTS`, PostgreSQL connection settings, S3-compatible media storage, and encrypted SMTP settings. CORS and CSRF trusted origins must use explicit HTTPS origins. Production redirects to HTTPS, enables secure cookies/HSTS, requires PostgreSQL TLS, and serves collected static assets with WhiteNoise.

For managed PostgreSQL, set `DATABASE_URL` to a PostgreSQL connection URL; otherwise provide `DB_NAME`, `DB_USER`, `DB_PASSWORD`, and `DB_HOST`. Set `DB_CONN_MAX_AGE` to tune persistent connections. Production sets `MEDIA_STORAGE=s3` plus bucket, HTTPS endpoint, region, and access credentials; uploads use private objects and one-hour signed URLs. The old hardcoded Django/JWT signing key has been removed; tokens signed with it are no longer valid. Users must sign in again after deployment with the new secrets.

See the root [deployment guide](../docs/deployment.md) for provider setup, key generation, static/media storage, release migrations, and the production checklist. Do not use local ephemeral storage for uploaded resource images.

Accounts use the custom `accounts.User` model with unique email addresses and a borrower or lender role. Create an administrator with `.\env\Scripts\python.exe manage.py createsuperuser`. Administrators cannot register through public signup. They sign in through `/api/auth/login/` and open the admin dashboard. Django's `/admin/` site remains available to superusers.

The authentication API is available at `/api/auth/signup/` and `/api/auth/login/`. Email verification is not required: signup does not send a verification email, and users can log in immediately. The verification endpoints remain available for compatibility with existing links and integrations. Configure SMTP using the backend environment variables `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS` or `EMAIL_USE_SSL`, and `DEFAULT_FROM_EMAIL` to enable password reset emails. Set `FRONTEND_URL` to the frontend origin so emailed reset links return to the correct app. Password reset links expire after `PASSWORD_RESET_TIMEOUT_SECONDS` (default 1 hour).

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/auth/verify-email/` | Optional legacy endpoint to verify an email using a signed `token` |
| `POST` | `/api/auth/resend-verification/` | Optional legacy endpoint to request a verification email using `email` |
| `POST` | `/api/auth/password-reset/request/` | Request reset instructions using `email` |
| `POST` | `/api/auth/password-reset/confirm/` | Set a new password with `uid`, `token`, `new_password`, and `confirm_password` |

Verification and reset links are single-use and are never returned by the API. Resend and reset-request endpoints return the same message whether the address is registered or not. Public mail requests are throttled and per-address cooldowns limit repeat sends. Successful password resets revoke outstanding refresh tokens.

Signed-in users can read or update their own saved discovery location at `GET`, `PUT`, or `PATCH /api/auth/location/`. The private response contains `latitude`, `longitude`, `city`, and `state`; no other account can read it. Location is optional and is never needed to browse resources.

## User profiles

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/profile/` | Read the authenticated user's private profile and activity summary |
| `PATCH` | `/api/profile/update/` | Update the authenticated user's profile |
| `GET` | `/api/users/{id}/` | Read a public member profile |

Profile updates accept JSON or multipart form data. Fields include `full_name`, `email`, `phone_number`, `bio` (500 characters maximum), `city`, `location`, `profile_picture`, and `remove_profile_picture`. Profile pictures must be valid JPEG, PNG, or WebP images no larger than 5 MB. Updating email also updates the login name. Role and administrator fields are never writable through this API.

The private profile contains contact/location fields, a listing count and up to six of the user's listings, plus aggregate lending/borrowing request counts. The public profile includes only display name, profile picture, bio, city, joined date, and up to six available listings. Public responses do not include email, phone, private location, role, or borrowing activity. Member ratings and recent reviews are available through `/api/profiles/{user_id}/reviews/`.

## Resource management API

Resource endpoints use the existing JWT authentication (`Authorization: Bearer <access-token>`). Browsing resources and listing categories are public; creating a resource requires authentication. Members can update or delete their own resources, while staff administrators can manage all resources and categories. Regular members see available resources and their own listings; `/api/resources/my-resources/` always returns only the authenticated member's listings.

The canonical wishlist API is `GET /api/favourites/`, `POST` or `DELETE /api/favourites/{resource_id}/`, and authenticated `GET /api/favourites/check/{resource_id}/`. The earlier `/api/resources/favorites/` and `/api/resources/{resource_id}/favorite/` paths remain supported for compatibility. Favorites belong to the authenticated user, duplicate saves are idempotent, and users cannot save their own resources. New favorites are accepted only while a resource is available; previously saved resources remain visible with their current availability so they can be removed later. Resource list/detail payloads include `is_favorite` for the current user.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET`, `POST` | `/api/resources/` | Browse resources or create one |
| `GET` | `/api/resources/my-resources/` | List the signed-in member's resources |
| `GET` | `/api/favourites/` | List the signed-in member's saved resources |
| `POST`, `DELETE` | `/api/favourites/{resource_id}/` | Save or remove a resource from the signed-in member's favourites |
| `GET` | `/api/favourites/check/{resource_id}/` | Check whether the signed-in member has saved a resource |
| `GET` | `/api/resources/favorites/` | Legacy alias for the saved-resource list |
| `POST`, `DELETE` | `/api/resources/{resource_id}/favorite/` | Legacy aliases for save/remove |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/resources/{id}/` | Read or manage a resource |
| `GET`, `POST` | `/api/resources/{id}/images/` | List or upload resource images |
| `DELETE` | `/api/resources/{id}/images/{image_id}/` | Remove a resource image |
| `GET`, `POST` | `/api/categories/` | List categories or create one as an admin |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/categories/{id}/` | Manage a category as an admin |

Resource list endpoints are paginated (`count`, `next`, `previous`, `results`; 12 per page). Combine `search`, `category` (category ID), `condition`, `availability`, `location`, `city`, and `state` query parameters. Search is partial and case-insensitive across title, description, and category text. `sort` accepts `recent`, `oldest`, `alphabetical`, or `nearest`. Nearest sorting and `distance_km` filtering (greater than 0 and up to 500 km) require both `latitude` and `longitude` query parameters. The database applies a coordinate bounding box before the distance expression for radius searches. Resource coordinates are optional and used for approximate distance only. Exact `latitude` and `longitude` fields are hidden from anyone except the resource owner and administrators; public `map_latitude`, `map_longitude`, and discovery distance calculations use coordinates rounded to two decimal places. Use neighborhood-center coordinates, never a home address.

Public `location` values are approximate neighborhood/town names; the API rejects common street-address, unit, and postal-code formats. Resources also support optional `city` and `state` fields. Lender responses include a display name only; email and user IDs are not exposed. Image uploads use multipart form data, the repeated `images` field, and accept JPEG, PNG, or WebP up to 5 MB each (maximum 8 images per resource). The API validates image contents, not only file extensions. Local development serves uploaded files from `/media/`; configure durable media storage or a media proxy before production deployment.

Resource fields include `condition` values `new`, `like_new`, `good`, `fair`; availability values `available`, `unavailable`, `pending`, `borrowed`; and optional `minimum_lending_days` / `maximum_lending_days`. The API assigns resource ownership from the authenticated user and ignores any client-supplied owner. Favorites are private to the signed-in account.

## Reports and disputes

Authenticated members can submit listing, suspicious-account, transaction, or general platform reports with up to five JPEG, PNG, or WebP evidence images (5 MB each). `GET /api/reports/` lists only the signed-in member's reports; `GET /api/reports/{id}/` is limited to the submitter or an administrator. Submit with `POST /api/reports/` using `category`, `description`, and optional `resource_id`, `reported_user_id`, `borrow_request_id`, and repeated `evidence` image fields. Evidence is stored privately and is streamed only through `GET /api/reports/{id}/evidence/{evidence_id}/` after ownership/admin authorization.

Administrators use `GET /api/admin/reports/?status=pending` and `PATCH /api/admin/reports/{id}/` with `status` (`pending`, `under_review`, `resolved`, or `rejected`) and optional `admin_response`. New reports notify active administrators and notify the submitter when their status or response is updated. Existing resource-listing report and borrowing-dispute routes remain supported.

## Community activity

`GET /api/community/activity/` is a public, read-only dashboard endpoint backed by current resource, borrowing, category, and activity-event records. It returns community totals, distinct active lender/borrower/member counts, popular categories, available recent listings, recent completed borrowings, 12 monthly activity values, and a short activity feed. The feed and completion list include resource titles and categories only; they do not include member names, contact details, messages, purposes, or exact locations.

Lenders are counted from active accounts with resource listings; borrowers are counted from active accounts with approved, active, return-requested, completed, or overdue requests. Availability-restored events are recorded from the time this feature is deployed; older availability transitions cannot be reconstructed. Listings and completed borrowing activity use their recorded creation and final update timestamps.

## Location discovery

The resource browser provides list/map views using Leaflet and OpenStreetMap tiles. It uses public rounded map coordinates; missing coordinates simply omit a listing's marker while keeping its list card. Users can choose a point on the map, enter coordinates, or explicitly grant browser geolocation. Only authenticated users can save a preferred location, and the saved value is private to that account. No geocoding service is called; the app therefore makes no Nominatim requests. Map tile attribution is shown in the UI; production deployments should review the OpenStreetMap tile usage policy and use a suitable tile provider for expected traffic.

## Borrow request API

Borrowing requests use the same JWT bearer authentication. The API assigns the borrower from the signed-in account; submitted borrower IDs are ignored. Request details are visible only to the borrower and the resource owner. Public profile data in these responses is limited to display names.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET`, `POST` | `/api/borrow-requests/` | List the signed-in borrower's requests or create a request |
| `GET` | `/api/borrow-requests/incoming/` | List requests for resources owned by the signed-in lender |
| `GET` | `/api/borrow-requests/{id}/` | Read a request as its borrower or lender |
| `POST` | `/api/borrow-requests/{id}/approve/` | Approve a pending request as the resource owner |
| `POST` | `/api/borrow-requests/{id}/reject/` | Reject a pending request as the resource owner |
| `POST` | `/api/borrow-requests/{id}/cancel/` | Cancel a pending request as its borrower |
| `POST` | `/api/borrow-requests/{id}/return/` | Ask the lender to confirm an active or overdue loan return |
| `POST` | `/api/borrow-requests/{id}/complete/` | Complete a return-requested loan as the resource owner |

Create requests with JSON fields `resource_id`, `start_date` (`YYYY-MM-DD`), `expected_return_date` (`YYYY-MM-DD`), `message`, and optional `purpose`. Dates must be valid, start today or later, and respect the resource's lending-duration limits. Requests for one's own resources, unavailable resources, or a duplicate open request are rejected. The borrower and lender dashboard list endpoints support pagination and `group=open`, `group=loans`, or `group=history`.

The status flow is `pending` → `approved` or `rejected`/`cancelled`. The borrower must confirm collection on or after the requested start date to move an approved request to `active`; active requests become `overdue` after the expected return date. Approved requests that pass their expected return date without collection are cancelled, with notifications sent to both participants. The borrower can request a return from active/overdue, and the lender completes it. Request reads apply the date-based cancellation/overdue transitions. Approval locks the resource row in a database transaction and rejects intersecting approved/active booking dates with HTTP 409, preventing simultaneous approvals for overlapping periods. The resource availability changes to `borrowed` for active loans and returns to `available` after a confirmed return.

## Notifications

Notifications are private to the recipient and use the same JWT bearer authentication.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/notifications/` | List notifications, unread count, and pagination |
| `GET` | `/api/notifications/{id}/` | Read one notification |
| `POST` | `/api/notifications/{id}/read/` | Mark one notification as read |
| `POST` | `/api/notifications/read-all/` | Mark all of the signed-in user's notifications as read |
| `DELETE` | `/api/notifications/{id}/` | Delete one of the signed-in user's notifications |

Borrow request creation and status actions generate notifications in the same transaction as the state change. Collection-start and overdue notices are generated when date-based request status transitions occur. The `GET /api/resources/{id}/reviews/` endpoint lists public display-name reviews; a borrower can submit one after a completed borrowing with `POST` to the same endpoint (`rating` 1–5, optional `comment`). Submit a resource listing report with `POST /api/resources/{id}/reports/` (`reason`, optional `details`); staff administrators are notified. A borrower may review or report each resource once.

Run the idempotent reminder job once daily to send upcoming-return notices and refresh date-based borrowing statuses:

```powershell
.\env\Scripts\python.exe manage.py send_borrowing_reminders
```

Schedule this command daily using Windows Task Scheduler or the deployment platform's scheduler. It creates reminders for both borrower and lender and uses per-recipient deduplication keys, so retrying the command does not create duplicates. The React dashboard polls the authenticated notification API every 30 seconds; the full notification page supports reading, deleting, and pagination.

## Member reviews and ratings

Peer reviews are tied to completed borrowing requests. Either the borrower or resource owner may submit one 1–5 star review of the other participant per completed request. The API derives reviewer and reviewee from the authenticated user and request; users cannot edit or delete submitted reviews.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET`, `POST` | `/api/borrow-requests/{id}/reviews/` | View transaction reviews or submit a participant review |
| `GET` | `/api/profiles/{user_id}/reviews/` | Read a public rating summary and up to 10 recent visible reviews |
| `POST` | `/api/user-reviews/{review_id}/reports/` | Report a member review |
| `GET` | `/api/admin/review-reports/` | List review reports as staff |
| `PATCH` | `/api/admin/review-reports/{id}/` | Update a report status as staff |
| `GET`, `PATCH`, `DELETE` | `/api/admin/user-reviews/{id}/` | Review, hide/restore, or remove feedback as staff |

Public profiles expose display names only, along with the average and total of visible reviews and recent written feedback. Resource details link to the lender's profile. Borrowers and lenders can submit their transaction review from completed request details. Signed-in users can report reviews; staff can review the report, hide inappropriate feedback from profiles, restore it, or remove it. Staff moderation is also available in Django admin.

## Community administration

Community Admin APIs require an authenticated Django staff or superuser account. Regular members receive `403 Forbidden`. The React admin dashboard reads live counts and trends from PostgreSQL; account status changes, resource/category management, report moderation, dispute decisions, and review moderation are recorded in the admin activity log.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/admin/dashboard/` | Live platform counts, 12-month trends, and popular categories |
| `GET` | `/api/admin/users/` | Search and filter accounts by `search`, `role`, and `status` |
| `GET` | `/api/admin/users/{id}/` | View account activity and related borrowing/resource details |
| `POST` | `/api/admin/users/{id}/suspend/` | Suspend an account (`reason` optional); the last active admin and self-suspension are blocked |
| `POST` | `/api/admin/users/{id}/reactivate/` | Reactivate an account |
| `GET`, `PATCH` | `/api/admin/resource-reports/`, `/api/admin/resource-reports/{id}/` | Review listing reports and update status or moderation note; report history is retained if a listing is removed |
| `GET`, `PATCH` | `/api/admin/disputes/`, `/api/admin/disputes/{id}/` | Review condition/damage disputes and record a resolution |
| `GET` | `/api/admin/activity/` | View paginated administrative audit history |

Borrowing participants can report a condition or damage issue at `GET`/`POST /api/borrow-requests/{id}/disputes/`. Only the borrower or resource owner can access a transaction's reports, and each participant may submit one report per transaction. Categories expose `resource_count`; deleting a category that is still in use is rejected. Existing admin resource and review-moderation pages are linked from the dashboard.

Apply the community-admin and report-moderation migrations, then run its focused tests:

```powershell
.\env\Scripts\python.exe manage.py migrate
.\env\Scripts\python.exe manage.py test community_admin resources
```

## AI resource features

AI assistance is optional and never publishes generated content automatically. Configure `GEMINI_API_KEY` in the backend `.env` to enable Gemini image analysis, description drafting, and borrowing-intent extraction. The key stays on the server. When Gemini is configured, an image submitted for analysis is sent to Google; users are informed in the resource form before choosing the feature. Without a key or when the provider is unavailable, image analysis returns a manual-entry message, descriptions use a factual editable template, and borrowing intent uses rule-based extraction.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `POST` | `/api/ai/analyze-image/` | Suggest an item name, existing category, and tags from an authenticated user's JPEG, PNG, or WebP image |
| `POST` | `/api/ai/generate-description/` | Draft a description from the submitted title, category, condition, and optional factual details |
| `GET` | `/api/ai/search/?q=...` | Search public available listings by semantic meaning, with the regular resource filters and pagination |
| `GET` | `/api/ai/recommendations/` | Recommend available listings using optional `q`, comma-separated `categories`, and approximate coordinates or the member's saved location |
| `POST` | `/api/ai/assistant/` | Extract borrowing needs and return matching available database listings for an authenticated member |

Sentence Transformers is also optional. Install `requirements-ai.txt` to enable local semantic embeddings; the model defaults to `sentence-transformers/all-MiniLM-L6-v2` and is loaded on first semantic search. Without that dependency/model, semantic search uses a lexical fallback and reports the active mode in its response. Resource embeddings are stored as PostgreSQL JSON because the current database setup does not provide pgvector; similarity is ranked in the application over a bounded candidate set. This implementation is suitable for the current project scale, not a substitute for pgvector indexing at larger inventory volumes.

Resource tags are optional, editable comma-separated values (up to 12, 40 characters each). AI-suggested tags are shown for review before they are applied. The borrowing assistant only serializes resources returned by the available-resource database query; it does not generate inventory or availability claims. All AI endpoints have scoped request throttles. Set `GEMINI_MODEL` and `SENTENCE_TRANSFORMER_MODEL` to override the defaults.

## API checks

Run the account-location, resource, borrowing, notification, peer-review, AI, review-report/moderation, geographic filtering, validation, upload, and category tests with:

```powershell
.\env\Scripts\python.exe manage.py test accounts resources notifications ai_assistant community_admin
```

In Postman, sign in at `/api/auth/login/`, copy the `access` token to the Bearer Token authorization tab, and try the endpoints above. Verify borrowing with separate lender and borrower accounts. Use `multipart/form-data` for resource creation with images and use a separate `images` form field for each file.
