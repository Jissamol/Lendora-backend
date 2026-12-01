# Backend setup

1. Install and start PostgreSQL, then create the database:

   ```sql
   CREATE DATABASE db_lendora;
   ```

2. Copy `.env.example` to `.env` and set `DB_PASSWORD` to the password for your PostgreSQL user.
3. Install dependencies, apply migrations (including the resource tables), and start Django:

   ```powershell
   .\env\Scripts\python.exe -m pip install -r requirements.txt
   .\env\Scripts\python.exe manage.py migrate
   .\env\Scripts\python.exe manage.py runserver
   ```

Accounts use the custom `accounts.User` model with unique email addresses and a borrower or lender role. Create an administrator with `.\env\Scripts\python.exe manage.py createsuperuser`. Administrators cannot register through public signup. They sign in through `/api/auth/login/` and open the admin dashboard. Django's `/admin/` site remains available to superusers.

The authentication API is available at `/api/auth/signup/` and `/api/auth/login/`. Lenders, borrowers, and administrators are sent to their own dashboards after signing in.

## Resource management API

Resource endpoints use the existing JWT authentication (`Authorization: Bearer <access-token>`). Browsing resources and listing categories are public; creating a resource requires authentication. Members can update or delete their own resources, while staff administrators can manage all resources and categories. Regular members see available resources and their own listings; `/api/resources/my-resources/` always returns only the authenticated member's listings.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET`, `POST` | `/api/resources/` | Browse resources or create one |
| `GET` | `/api/resources/my-resources/` | List the signed-in member's resources |
| `GET` | `/api/resources/favorites/` | List the signed-in member's available favorites |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/resources/{id}/` | Read or manage a resource |
| `POST`, `DELETE` | `/api/resources/{id}/favorite/` | Save or remove a favorite |
| `GET`, `POST` | `/api/resources/{id}/images/` | List or upload resource images |
| `DELETE` | `/api/resources/{id}/images/{image_id}/` | Remove a resource image |
| `GET`, `POST` | `/api/categories/` | List categories or create one as an admin |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/categories/{id}/` | Manage a category as an admin |

Resource list endpoints are paginated (`count`, `next`, `previous`, `results`; 12 per page). Combine `search`, `category` (category ID), `condition`, `availability`, and `location` query parameters. Search is partial and case-insensitive across title, description, and category text. `sort` accepts `recent`, `oldest`, `alphabetical`, or `nearest`. Nearest sorting and `distance_km` filtering (greater than 0 and up to 500 km) require both `latitude` and `longitude` query parameters. Resource coordinates are optional, are used for approximate distance only, and are hidden from anyone except the resource owner and administrators. Use neighborhood-center coordinates, never a home address.

Public `location` values are approximate neighborhood/town names; the API rejects common street-address, unit, and postal-code formats. Lender responses include a display name only; email and user IDs are not exposed. Image uploads use multipart form data, the repeated `images` field, and accept JPEG, PNG, or WebP up to 5 MB each (maximum 8 images per resource). The API validates image contents, not only file extensions. Local development serves uploaded files from `/media/`; configure durable media storage or a media proxy before production deployment.

Resource fields include `condition` values `new`, `like_new`, `good`, `fair`; availability values `available`, `unavailable`, `pending`, `borrowed`; and optional `minimum_lending_days` / `maximum_lending_days`. The API assigns resource ownership from the authenticated user and ignores any client-supplied owner. Favorites are private to the signed-in account and can be saved only for currently available resources.

## API checks

Run the resource authorization, filtering, validation, upload, and category tests with:

```powershell
.\env\Scripts\python.exe manage.py test resources
```

In Postman, sign in at `/api/auth/login/`, copy the `access` token to the Bearer Token authorization tab, and try the endpoints above. Use `multipart/form-data` for resource creation with images and use a separate `images` form field for each file.
