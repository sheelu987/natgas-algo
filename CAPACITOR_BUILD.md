# 📱 Rachi Algo Console — Native App Build Guide

This project is wrapped with **Capacitor 7** for distribution on Apple App Store and Google Play Store. The web app + native projects live in `/app/frontend/`.

```
frontend/
├── src/                  # React source
├── build/                # Compiled web assets (yarn build)
├── android/              # Native Android project (Android Studio)
├── ios/                  # Native iOS project (Xcode — macOS required)
└── capacitor.config.ts   # Capacitor configuration
```

## Prerequisites

| Platform | Required |
|----------|----------|
| Android  | Android Studio (latest), JDK 17+, Android SDK 34+ |
| iOS      | macOS, Xcode 15+, CocoaPods (`sudo gem install cocoapods`), Apple Developer account ($99/yr) |
| Both     | Node 22+, Yarn 1.22+ |

---

## 🔧 First-time setup on your dev machine

```bash
# 1. Clone / pull the project to your local machine
cd frontend
yarn install

# 2. Build the React app (creates build/ folder)
yarn build

# 3. Sync to native projects (run after every web change)
npx cap sync
```

---

## 🤖 Android — Play Store release

### A. Open in Android Studio

```bash
yarn cap:android   # opens Android Studio
```

### B. Configure signing (one-time)

1. In Android Studio: **Build → Generate Signed Bundle / APK → Android App Bundle (AAB)**
2. Create a new keystore (save it safely — losing it means losing app updates):
   ```
   android/app/release.keystore
   ```
3. Fill in `android/key.properties` (do NOT commit):
   ```properties
   storePassword=YOUR_PASSWORD
   keyPassword=YOUR_PASSWORD
   keyAlias=rachialgo
   storeFile=release.keystore
   ```
4. In `android/app/build.gradle` add inside `android { ... }`:
   ```gradle
   signingConfigs {
       release {
           def keystorePropertiesFile = rootProject.file("key.properties")
           def keystoreProperties = new Properties()
           keystoreProperties.load(new FileInputStream(keystorePropertiesFile))
           keyAlias keystoreProperties['keyAlias']
           keyPassword keystoreProperties['keyPassword']
           storeFile file(keystoreProperties['storeFile'])
           storePassword keystoreProperties['storePassword']
       }
   }
   buildTypes {
       release {
           signingConfig signingConfigs.release
           minifyEnabled false
       }
   }
   ```

### C. Build AAB for Play Store

```bash
cd frontend/android
./gradlew bundleRelease
# Output: app/build/outputs/bundle/release/app-release.aab
```

### D. Upload to Play Console

1. https://play.google.com/console
2. Create app → fill listing (title: **Rachi Algo Console**, category: Finance, content rating)
3. Upload `app-release.aab`
4. Internal Testing → External Testing → Production

### E. Quick debug install (no signing needed)

```bash
yarn cap:android:debug
adb install android/app/build/outputs/apk/debug/app-debug.apk
```

---

## 🍎 iOS — App Store release (macOS only)

### A. Open in Xcode

```bash
yarn cap:ios   # opens Xcode
```

### B. Configure signing

1. Xcode: select **App** target → **Signing & Capabilities**
2. Team: select your Apple Developer team
3. Bundle Identifier: `co.rachialgo.app` (must match Apple Developer Portal app)
4. Capabilities: enable **Push Notifications** if needed (optional)

### C. Build IPA

1. Xcode: **Product → Archive**
2. Wait for archive to complete (5–10 min)
3. **Window → Organizer → Distribute App → App Store Connect → Upload**

### D. App Store Connect

1. https://appstoreconnect.apple.com
2. My Apps → New App (iOS, Bundle ID `co.rachialgo.app`)
3. Fill metadata, screenshots (6.7" iPhone, 5.5" iPhone, 12.9" iPad)
4. Submit build for review (takes 1–3 days typically)

---

## 🌐 Backend URL configuration

The native app calls the backend via `REACT_APP_BACKEND_URL` baked into the React build at compile time. **You MUST set this to your production backend URL before running `yarn build`** for store releases.

Edit `/app/frontend/.env` (or `.env.production`):

```
REACT_APP_BACKEND_URL=https://api.rachialgo.com
```

⚠️ **Do NOT use the Emergent preview URL** for production app store releases — it changes / expires. Deploy your backend to a stable domain (Render / Railway / your own VPS) and point `REACT_APP_BACKEND_URL` there.

### Live updates without re-submission

To push web updates without app store re-review, edit `capacitor.config.ts`:

```ts
server: {
  url: 'https://app.rachialgo.com',  // your hosted React app
  cleartext: false,
}
```

Then the native shell loads your latest web app on every launch. Useful for the first few months of iteration.

---

## 📋 Pre-release Checklist

- [ ] `REACT_APP_BACKEND_URL` points to production backend
- [ ] Razorpay keys set in production backend `.env` (not test mode)
- [ ] App icon: replace `android/app/src/main/res/mipmap-*/ic_launcher.*` and iOS `App/Assets.xcassets/AppIcon.appiconset` (use https://icon.kitchen)
- [ ] Splash screen: replace `android/app/src/main/res/drawable*/splash.png` and iOS `App/Assets.xcassets/Splash.imageset`
- [ ] Privacy policy + Terms of service URLs (required by both stores) — host on rachialgo.com/privacy
- [ ] Screenshots (mandatory): 1080×1920 (Android), 1290×2796 (iPhone 15 Pro Max)
- [ ] Google Play: data safety form (specify what data you collect — email, broker token, etc.)
- [ ] Apple: App Privacy questionnaire + ITSAppUsesNonExemptEncryption=NO in Info.plist (you use HTTPS only)
- [ ] Test on real device before upload (`yarn cap:android` → run on phone)

---

## 🔄 Update workflow

```bash
# Pull latest, install deps
git pull && yarn install

# Update web → native
yarn cap:sync

# Bump version in:
# - android/app/build.gradle  (versionCode + versionName)
# - ios/App/App.xcodeproj/project.pbxproj  (CFBundleShortVersionString + CFBundleVersion)

# Build + upload (per platform sections above)
```

---

## ❓ Troubleshooting

| Issue | Fix |
|-------|-----|
| "TypeScript not found" on `cap sync` | `yarn add -D typescript` |
| Android Gradle build fails | Open Android Studio, accept SDK license, then retry |
| iOS "No team selected" | Sign into Xcode with Apple ID + add team in project settings |
| White screen on launch | Check `REACT_APP_BACKEND_URL` is set; CORS allowed for app origin |
| Razorpay checkout fails in app | Razorpay JS SDK does not work inside WebView — use Razorpay native SDK plugin or web-only payment portal |

For Razorpay native checkout in Capacitor, the **`capacitor-razorpay`** plugin is already installed. The Paywall page automatically detects native vs web platform and uses:
- **Native (Android/iOS app)**: `Checkout.open(options)` from `capacitor-razorpay` (uses Razorpay native SDK)
- **Web**: standard `window.Razorpay()` checkout
- **Fallback**: opens hosted `short_url` in external browser via `@capacitor/browser`

### Android-specific Razorpay setup
After running `yarn cap:android`, in Android Studio:
1. The plugin auto-registers — no manifest changes needed
2. Ensure `minSdkVersion` is at least 21 in `android/variables.gradle` (default is 23 — OK)
3. Test payment with Razorpay test card: `4111 1111 1111 1111`, any future expiry, any CVV

### iOS-specific Razorpay setup
After running `yarn cap:ios`:
1. `cd ios/App && pod install` (CocoaPods will install Razorpay iOS SDK automatically)
2. Open `ios/App/App.xcworkspace` (NOT `.xcodeproj`) in Xcode
3. No additional URL schemes required for in-app checkout
