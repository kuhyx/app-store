# `app-store` gives kuhy a store for his own apps

This repo gives kuhy a small app store.
It has three parts.

- The `dufs` cloud keeps the shelf in the folder `<dufs serve-path>/apps`.
- The web shows it at `https://kuhy-cloud.duckdns.org/apps/`.
- The shelf holds `index.json` and one folder per app.
- Each app folder holds its APKs and its icon.
- `scripts/store.sh` puts new builds on the shelf.
- todoImplementer runs it when a task has changed an Android app.
- `app/` holds the store app for the phone (`Flutter`, `com.kuhy.app_store`).
- The app lists the shelf and shows what the phone has.
- It can install an app or get the update.

## `store.sh` puts a build on the shelf

```sh
scripts/store.sh release <repo-or-app-dir> [--detach]
scripts/store.sh add <apk> [--repo owner/name] [--commit sha] [--notes text]
scripts/store.sh list [--json]
scripts/store.sh remove <package>
scripts/store.sh where
```

- `release` builds the app.
- Then it adds the APK to the shelf.
- It finds the `Flutter` app at the path or at `<path>/app`.
- It also tries each folder one step down.
- It runs this build: `flutter build apk --release --target-platform=android-arm64`.
- A build takes more time than one tool call of 60 `s`.
- So `--detach` runs it as a `systemd` job and prints the log path.
- `add` puts an APK you built on the shelf.
- `list` shows what the shelf holds.
- `remove` takes an app and its files off the shelf.
- `where` prints the shelf folder.

A worktree lacks the files that Git does not track.
So `release` copies those it needs from kuhy's checkout for the build.
It takes `android/key.properties` and `google-services.json`.
It takes small files in `lib/` and `assets/` too.
It drops the copies when the build ends.
With no `key.properties`, it takes `~/.android/release/key.properties`.

### `release` picks the `versionCode`

- The code is the count of Git commits plus `.versioncode-offset`.
- CI and `phone_deploy` count it the same way.
- The shelf may hold a code that is the same or more.
- Then `release` sets the code to one past the top code on the shelf.
- It never sets the code more than 50 past the CI count.
- Past that, the phone could not take a CI build again.

### Each app can get its own build values

- `~/.config/app-store/defines/<package>.env` holds `KEY=VALUE` lines.
- `release` gives each line to the build through `--dart-define`.
- The build log shows each key but hides its value.

## The shelf takes just kuhy's own builds

`add` shows an error and stops for three faults.

- The APK lacks kuhy's release key as its signer.
- The key has the `SHA-256` hash `9dcc2e6c053c44bb0507903b9dd351015ea7d4315b6ee6c853dd8d807b98f846`.
- Android needs the same key on an update as on the app it has.
- The package lacks one of kuhy's names: `com.kuhy.`, `dev.kuhy.` or `com.kadonoakari`.
- This way the store can not get round focus mode.
- The shelf has that `versionCode` for the app now.

The shelf keeps the last 3 builds of each app.
It drops the files of the rest.
Each change holds one lock (`flock`).
So two tasks at once never lose a build.
The code writes each file to a spare name first.
Then it moves the file to its real name.
So the phone never reads half a file.

`index.json` (`schema` 1) lists each app with its last build first:

```json
{"schema": 1, "updated": "...", "apps": [{"package": "com.kuhy.x", "name": "X", "repo": "kuhyx/x",
  "icon": "com.kuhy.x/icon.png", "versions": [{"version_name": "1.0.0", "version_code": 42,
  "file": "com.kuhy.x/com.kuhy.x-1.0.0+42.apk", "size": 0, "sha256": "...", "signer_sha256": "...",
  "min_sdk": 26, "added": "...", "commit": "abc1234", "notes": "commit subjects since the last build"}]}]}
```

## The phone runs the store app

The GitHub release page of this repo holds the APK for the first install.
On the phone, that page shows the file `app-store.apk`, and you tap it.
Then you tap the button `Install`.
That APK holds no sign in, since the whole web can get it.
So on first start you type the password of `appstore` in `Settings`.
Later the store takes each new build of the store app from the shelf.

- The app reads the shelf as the `dufs` user `appstore`.
- That user can read `/apps` and no more.
- `~/src/dufs-cloud/scripts/add_dufs_login.sh appstore /apps ro` made it.
- `release` puts the sign in for that user in the app.
- It reads it from `~/.config/app-store/defines/com.kuhy.app_store.env`.
- That file holds `STORE_URL`, `STORE_USER` and `STORE_PASS`.
- You can change the URL and the sign in in `Settings`.

Each app on the shelf shows one of these.

- `Install`: the phone lacks the app.
- `Update`: the shelf has a `versionCode` past the phone's.
- `Open`: the phone has the last build.
- The app shows no button, but says why, in three ways:
  - The phone has a build that is past the shelf's.
  - Some other key signed the app on the phone, such as a debug build.
  - Android would take that update only once you drop the app.
  - That would wipe the data of the app.
  - The app needs a later Android than the one on the phone.

The page of an app lists each build that the shelf keeps.
It shows the commit notes of each build.
You can install an old build too.
Its code must still pass the code on the phone.

The app first gets the APK and checks it.
The package, the `versionCode`, the `SHA-256` hash and the signer must match `index.json`.
Then `PackageInstaller` puts the APK on the phone.
The app calls it through `MainActivity.kt` on the channel `app_store/pm`.
From Android 12 on, Android asks you once, at the first install of an app.
No update of that app needs a tap from then on.
`Update all` gets the update of the store app last.

## These commands run the tests

```sh
python3 -m unittest discover -s tests -t .
cd app && flutter analyze && flutter test --reporter=compact
```
