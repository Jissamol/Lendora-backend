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
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/resources/{id}/` | Read or manage a resource |
| `GET`, `POST` | `/api/resources/{id}/images/` | List or upload resource images |
| `DELETE` | `/api/resources/{id}/images/{image_id}/` | Remove a resource image |
| `GET`, `POST` | `/api/categories/` | List categories or create one as an admin |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/categories/{id}/` | Manage a category as an admin |

Resource list endpoints are paginated (`count`, `next`, `previous`, `results`; 12 per page). Use `search`, `category` (category ID), `condition`, and `availability` query parameters to filter. Image uploads use multipart form data, the repeated `images` field, and accept JPEG, PNG, or WebP up to 5 MB each (maximum 8 images per resource). The API validates image contents, not only file extensions. Local development serves uploaded files from `/media/`; configure durable media storage or a media proxy before production deployment.

Resource fields include `condition` values `new`, `like_new`, `good`, `fair`; availability values `available`, `unavailable`, `pending`, `borrowed`; and optional `minimum_lending_days` / `maximum_lending_days`. The API assigns resource ownership from the authenticated user and ignores any client-supplied owner.

## API checks

Run the resource authorization, filtering, validation, upload, and category tests with:

```powershell
.\env\Scripts\python.exe manage.py test resources
```

In Postman, sign in at `/api/auth/login/`, copy the `access` token to the Bearer Token authorization tab, and try the endpoints above. Use `multipart/form-data` for resource creation with images and use a separate `images` form field for each file.
