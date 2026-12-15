# ETTMS Mobile App (Android & iOS — Flutter)

Cross-platform Flutter passenger app connected to the ETTMS Django REST API and Channels WebSocket server.

## Prerequisites
- Flutter SDK (`3.24+` / Dart `3.3+`)
- Android Studio / Android SDK (for Android APK/AAB)
- Xcode on macOS (for iOS IPA)

## Setup & Run
```bash
cd mobile_app
flutter create --platforms=android,ios .
flutter pub get
flutter run --dart-define=ETTMS_BASE_URL=http://10.0.2.2:8000
```

Replace `http://10.0.2.2:8000` with your deployed HTTPS domain (e.g., `https://your-domain.com`) for physical Android/iOS devices.

## Build Release Packages
- **Android APK:** `flutter build apk --release --dart-define=ETTMS_BASE_URL=https://your-domain.com`
- **Android App Bundle:** `flutter build appbundle --release --dart-define=ETTMS_BASE_URL=https://your-domain.com`
- **iOS (on macOS):** `flutter build ipa --release --dart-define=ETTMS_BASE_URL=https://your-domain.com`
