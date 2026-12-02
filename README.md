# PureH2O Water Purifier Management System

A Django web application for managing water purifier products and client maintenance schedules.

## Features

- **Multi-user Authentication**: Admin and Client roles
- **Product Management**: Add purifiers with images and spare part details
- **Client Management**: Register clients and assign products
- **Maintenance Tracking**: Automatic notifications for spare part changes
- **Dashboard**: Separate dashboards for admin and clients

## Setup Instructions

1. Install dependencies:
```bash
pip install -r requirements.txt
```

2. Run migrations:
```bash
python manage.py makemigrations
python manage.py migrate
```

3. Create admin user:
```bash
python manage.py create_admin
```

4. Run the server:
```bash
python manage.py runserver
```

## Environment Configuration

Use `.env.example` as reference for production-safe settings:

- `DJANGO_SECRET_KEY`
- `DJANGO_DEBUG`
- `DJANGO_ALLOWED_HOSTS`
- `DJANGO_CSRF_TRUSTED_ORIGINS`
- `DJANGO_CORS_ALLOWED_ORIGINS`
- `DJANGO_SESSION_COOKIE_SECURE`
- `DJANGO_CSRF_COOKIE_SECURE`
- `DJANGO_SECURE_SSL_REDIRECT`
- `DJANGO_SECURE_HSTS_SECONDS`
- `DJANGO_LOGIN_RATE_LIMIT_ENABLED`
- `DJANGO_LOGIN_RATE_LIMIT_ATTEMPTS`

For local development, set:

- `DJANGO_DEBUG=True`
- `DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost,testserver`
- `WHATSAPP_PHONE_NUMBER_ID=...`
- `WHATSAPP_ACCESS_TOKEN=...`

## Support Contact Configuration

Admin can configure public support details from:

- `Admin Panel -> Support Settings`
- `Profile page (admin) -> Company Branding & Support`

This controls support phone/email/address and the global company logo shown across the app.
The same admin profile screen now also controls automatic WhatsApp spare-expiry reminders.

## Default Login Credentials

**Admin:**
- Username: admin
- Password: admin123

## Usage

### Admin Features:
1. Login with admin credentials
2. Add new products with spare part details
3. View pending client registrations
4. Assign products to approved clients
5. Receive notifications for new registrations

### Client Features:
1. Register new account
2. Wait for admin approval
3. View assigned products
4. Check maintenance schedules
5. Receive notifications for spare changes

### Maintenance Notifications:
Schedule this command on the Django server so reminders are generated even when every phone is closed:
```bash
python manage.py check_maintenance
```

The command also retries pending and failed FCM deliveries even when there are no new reminders.

### WhatsApp Spare Expiry Setup
1. Add Meta Cloud API credentials to `.env`:
   - `WHATSAPP_PHONE_NUMBER_ID`
   - `WHATSAPP_ACCESS_TOKEN`
2. In WhatsApp Manager, create and get approval for a utility template whose body is only `{{1}}`.
3. In the admin profile page, enable `WhatsApp Spare Alerts`, then save the approved template name and language code such as `en_US`.
4. Run `python manage.py check_maintenance` on a daily schedule. The command now prepares and sends pending WhatsApp spare expiry reminders for client notifications.

## File Structure

- `accounts/` - User authentication and management
- `products/` - Product and spare part management
- `notifications/` - Notification system
- `templates/` - HTML templates
- `media/` - Uploaded product images
- `static/` - CSS, JS, and static files
