# Client Mobile and Spare Approval Workflow

This branch adds the client-facing Android profile workflow and improves admin spare replacement approvals.

## Client Android App

- Login uses username and password only.
- Login errors are cleaned up for users:
  - `Username not found.`
  - `Password is incorrect.`
- Client profile edit supports:
  - Profile photo upload.
  - Address update.
  - Location update.
  - `Use current location`, which stores coordinates in `latitude, longitude` format.

The Android app sends profile photo uploads to:

```text
POST /api/auth/profile/photo/
```

The normal profile update API accepts:

```text
PUT /api/auth/profile/update/
```

with fields such as `username`, `email`, `phone`, `address`, `location`, and `spare_alert_lead_days`.

## Client Location

The client location field can contain any of these:

- Current GPS coordinates from the app, for example `10.850516, 76.271080`.
- A Google Maps share link.
- A plus code.
- A manual place/address string.

Admin direction buttons use the location first. If location is empty, address is used as a fallback.

## Admin Client Pages

Admin client pages now show the client profile photo where available:

- Clients list.
- Assigned clients list.
- Client details page.

Admin users can open Google Maps directions from client location/address.

## Upcoming Spare Changes Approval

When a client marks a spare as replaced, the admin dashboard row shows:

- `Awaiting Approval` status.
- `Approve` action.
- `Deny` action.

Approve opens a confirmation modal with:

- Technician/company name.
- Replacement date.

Deny opens a reason modal. The reason is optional.

Both actions reuse the existing spare response endpoint:

```text
POST /products/client-product/<client_product_id>/spare/<spare_id>/respond/
```

Pending replacement history is resolved to `accepted` or `denied` instead of leaving a stale pending history row.

## Django Admin

Client profile history remains available only in Django admin through `ProfileChangeHistoryAdmin`.

The public/client profile history API route was removed.

## Deployment Notes

Run migrations after deploying:

```powershell
python manage.py migrate
```

For Android production builds, make sure `ApiClient.BASE_URL` points to the production HTTPS domain before generating the release APK/AAB.
