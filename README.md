# Billwise — Advance Billing System with QR

Billwise is a Django application for distributors to manage customers, products, and invoices. Invoices include customer and billing details and display a scannable QR code. The app also provides customer, distributor, and admin account experiences.

## Features

- Role-aware registration and sign-in for distributors and customers, plus an admin portal
- Customer contact management
- Product catalog with search, editing, and deletion
- Invoice creation and listing with QR codes
- Password reset with email verification codes
- Django admin site for managing application data

## Requirements

- Python with support for Django 6.0
- pip

## Local setup

From the project root, create and activate a virtual environment, then install dependencies:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Create a local environment file from the example:

```powershell
Copy-Item .env.example .env
```

Set `DJANGO_SECRET_KEY` in `.env` to a unique secret for your environment. The example file also documents optional SMTP settings for sending password-reset emails. Without SMTP configuration, reset emails are written to the development console.

Apply database migrations and start the development server:

```powershell
python manage.py migrate
python manage.py runserver
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/) to register. Create a Django superuser with `python manage.py createsuperuser` to access the admin site at [http://127.0.0.1:8000/admin/](http://127.0.0.1:8000/admin/).

The project uses SQLite by default and stores the local database in `db.sqlite3`.

## Tests

Run the accounts app test suite with:

```powershell
python manage.py test accounts
```

## Security note

The checked-in settings are intended for local development. Configure production security settings, secrets, hosts, and email delivery before deploying.
