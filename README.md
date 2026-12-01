# Backend setup

1. Install and start PostgreSQL, then create the database:

   ```sql
   CREATE DATABASE db_lendora;
   ```

2. Copy `.env.example` to `.env` and set `DB_PASSWORD` to the password for your PostgreSQL user.
3. Install dependencies and initialize Django's authentication tables:

   ```powershell
   .\env\Scripts\python.exe -m pip install -r requirements.txt
   .\env\Scripts\python.exe manage.py migrate
   .\env\Scripts\python.exe manage.py runserver
   ```

Accounts use the custom `accounts.User` model with unique email addresses and a borrower or lender role. Create an administrator with `.\env\Scripts\python.exe manage.py createsuperuser`. Administrators cannot register through public signup. They sign in through `/api/auth/login/` and open the admin dashboard. Django's `/admin/` site remains available to superusers.

The authentication API is available at `/api/auth/signup/` and `/api/auth/login/`. Lenders, borrowers, and administrators are sent to their own dashboards after signing in.
