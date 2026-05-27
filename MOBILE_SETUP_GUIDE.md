# Pure H2O Android Setup Guide

## Framework

Use native Android: Kotlin + standard Android Views + Firebase Cloud Messaging.

This is the best fit now because the app is client-side only, needs reliable background push notifications, and you already created a Kotlin Android project under `kotlin/`.

## What Is Wired

- Login through `POST /api/auth/login/`
- Token-based API calls using `Authorization: Token ...`
- Client dashboard through `GET /api/auth/dashboard/`
- Notification list through `GET /api/notifications/`
- FCM token registration through `POST /api/devices/register/`
- Firebase background service for token refresh and foreground message display
- Android notification channel: `pureh2o_updates`

## Required Firebase File

Download `google-services.json` from Firebase Console and place it here:

```text
kotlin/app/google-services.json
```

Use this Android package name in Firebase:

```text
com.gihostings.pureh20
```

Without this file, Gradle will stop at `processDebugGoogleServices`.

## Backend Setup

In Django `.env`, enable FCM only after Firebase service account is ready:

```env
FCM_ENABLED=True
FIREBASE_SERVICE_ACCOUNT_FILE=C:\path\to\firebase-service-account.json
```

`google-services.json` is only for the Android app build. For notifications to arrive when
the app is closed, Django also needs a Firebase Admin service-account JSON from Firebase
Console > Project settings > Service accounts > Generate new private key.

Then run:

```bash
python manage.py migrate
python manage.py runserver 0.0.0.0:8000
```

For Android emulator, the app uses:

```text
http://10.0.2.2:8000/
```

For a real phone, change `ApiClient.BASE_URL` in:

```text
kotlin/app/src/main/java/com/gihostings/pureh20/ApiClient.kt
```

Example:

```kotlin
const val BASE_URL = "http://192.168.1.10:8000/"
```

Also add that IP/domain to Django `ALLOWED_HOSTS`.

## Build

Use Android Studio, or from terminal:

```powershell
cd kotlin
$env:JAVA_HOME='C:\Program Files\Android\Android Studio\jbr'
$env:Path="$env:JAVA_HOME\bin;$env:Path"
.\gradlew.bat --no-daemon :app:assembleDebug
```

If `google-services.json` is missing, the build will fail before Kotlin compilation.

## Test Flow

1. Start Django server.
2. Run the Android app.
3. Login with an approved client account.
4. App sends FCM token to `/api/devices/register/`.
5. Create a notification from the admin side, product assignment, spare expiry, or replacement flow.
6. Backend sends push notification to the registered Android device.
