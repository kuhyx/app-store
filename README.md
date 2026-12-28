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
- It can install an app.
- It gets and installs each update on its own.

## `store.sh` puts a build on the shelf

```sh
scripts/store.sh release <repo-or-app-dir> [--detach]
scripts/store.sh release-all [package-or-repo...] [--detach]
scripts/store.sh sync
scripts/store.sh add <apk> [--repo owner/name] [--commit sha] [--notes text]
scripts/store.sh list [--json]
scripts/store.sh remove <package>
scripts/store.sh where
```

- `release` builds the app.
- Then it adds the APK to the shelf.
- It finds the `Flutter` app at the path or at `<path>/app`.
- It also tries each folder one step down.
- It finds a `Godot` game there too, when `export_presets.cfg` has an `Android` preset.
- It runs this build: `flutter build apk --release --target-platform=android-arm64`.
- A build takes more time than one tool call of 60 `s`.
- So `--detach` runs it as a `systemd` job and prints the log path.
- `release-all` finds each of kuhy's apps in `~/src` and builds each one.
- It builds the last pushed commit in a spare worktree, not kuhy's checkout.
- It skips an app when the shelf has that commit.
- `add` puts an APK you built on the shelf.
- `sync` asks GitHub again which repos are public and moves each app.
- `list` shows what the shelf holds.
- `remove` takes an app and its files off the shelf.
- `where` prints the shelf folder.

A worktree lacks the files that Git does not track.
So `release` copies those it needs from kuhy's checkout for the build.
It takes `android/key.properties` and `google-services.json`.
It takes small files in `lib/` and `assets/` too.
It drops the copies when the build ends.
With no `key.properties`, it takes `~/.android/release/key.properties`.

### `release` builds `Godot` games too

- It sets the `versionCode` in `export_presets.cfg` for the build and then puts the old text back.
- A repo with several Android presets holds several apps.
- `release` then builds each of them, or only the one that `--package` names.
- It runs `tools/export_build.sh --android <folder> <package>` when the repo has that script.
- If not, it runs `godot --export-release` with the Android preset of that package.
- It signs the APK with kuhy's release key.
- It keeps the engine in the APK with no compression, so the phone does not hold it two times.
- If the APK would then be larger than 50 MiB, it keeps the engine compressed.
- A folder that Git does not track, such as the art of `herosi`, can be a link in kuhy's checkout.
- `release` makes the same link in the worktree.

### `release` picks the `versionCode`

- The code is the count of Git commits plus `.versioncode-offset`.
- CI and `phone_deploy` count it the same way.
- The shelf may hold a code that is the same or more.
- Then `release` sets the code to one past the top code on the shelf.
- It also goes past the last code that `phone_deploy` saw on the phone.
- It never sets the code more than 50 past the CI count.
- Past that, the phone could not take a CI build again.

### Each release has its own number and name

- `release` counts the releases of each app.
- The digits of that count make the version: release 128 is `1.2.8`, and release 129 is `1.2.9`.
- So each release changes the version, and the `version` in `pubspec.yaml` plays no part.
- Each app has a list of names in `shelf/names/`, and release 128 takes name 128.
- `Workout` takes mountains from the top down: `Everest`, `K2`, and so on.
- After the last name the list starts again, as `Everest II`.
- `shelf/names/apps.json` says which app has which list.
- A new app that this file lacks takes a free list on its own.
- To choose a list for a new app, add it to that file before the first release.
- `releases.json` on the shelf holds each release of each app, and the web can not read it.
- A build that fails takes no number.
- `scripts/github_titles.py` gives the app releases on GitHub the same number and name as their title.
- A timer in `systemd/` runs it every 15 minutes, at most 50 titles a run. The tags stay as they were made.
- To install it: `systemctl --user enable --now ~/src/app-store/systemd/app-store-github-titles.timer`.
- Its service needs a link too: `systemctl --user link ~/src/app-store/systemd/app-store-github-titles.service`.

### A repo can pick its kind of build

- A repo can name the kind of build it ships in `.phone-deploy-flavor`.
- `release` then builds that kind, as `phone_deploy` does.

### Each app can get its own build values

- `~/.config/app-store/defines/<package>.env` holds `KEY=VALUE` lines.
- `release` gives each line to the build through `--dart-define`.
- The build log shows each key but hides its value.
- `APP_STORE_EXTRA_DEFINES` adds more such lines for one run.

### Every app build goes through the shelf

- `~/.claude/scripts/phone_deploy.sh <app> --release` calls `release` for you.
- It waits for the build and checks that the server gives out the APK.
- The phone needs no cable.
- Exit code `0` means the shelf holds the build.
- Exit code `34` means the app does not build.
- Exit code `48` means the store broke.
- Then the script tries `adb` once and still fails.
- Fix the store and run the script again until it gives `0`.
- `~/.local/state/app-store/fallbacks.log` lists each such case.

## The shelf takes just kuhy's own builds

`add` shows an error and stops for three faults.

- The APK lacks kuhy's release key as its signer.
- The key has the `SHA-256` hash `9dcc2e6c053c44bb0507903b9dd351015ea7d4315b6ee6c853dd8d807b98f846`.
- Android needs the same key on an update as on the app it has.
- The package lacks one of kuhy's names: `com.kuhy.`, `dev.kuhy.`, `com.kadonoakari` or `io.itch.kuhyx.`.
- This way the store can not get round focus mode.
- The shelf has that `versionCode` for the app now.

The shelf keeps the last 3 builds of each app.
It drops the files of the rest.
Each change holds one lock (`flock`).
So two tasks at once never lose a build.
Two sessions can release the same app at once too.
The second one waits, and it sees which session it waits for.
It builds nothing when the first one shelved the same commit.
The store refuses code that lacks a pushed commit the newest shelf build has.
It builds no app that draws a button, card or message of its own.
The code writes each file to a spare name first.
Then it moves the file to its real name.
So the phone never reads half a file.

### A patch holds just what changed

- The shelf keeps past builds of each app.
- `shelf/patches.py` makes a patch from each past build to the last one.
- The last build lists each patch in `index.json`: `{"from": 41, "file": "...", "size": 0}`.
- A patch has about 1/46 of the size of the APK.
- `zstd --patch-from` reads and makes the same kind of file.
- `add` needs Python 3.14 for this, and makes no patch without it.
- The shelf drops a patch that saves less than half of the APK.

### Apps of public repos need no sign in

- The web can read `apps/public` with no sign in.
- `kuhyx/dufs-cloud` serves that one folder with a `dufs` that can just read.
- `release` puts an app in `public/<package>/` when two things hold.
- GitHub shows its repo as public.
- No kept build holds a value that the repo lacks.
- `--dart-define` gives the build such a value.
- Git skips some files in `lib/` or `assets/`, and they hold such values too.
- kuhy keeps those files out of his public repos.
- The build would put them in the APK.
- Each build lists their names in `private_inputs`, but not the values.
- `public/index.json` lists just the public apps.
- `index.json.gz` holds the same list, packed to a sixth of the size; the app reads that one.
- Both lists give each path from the shelf root.
- The other apps need the sign in.

`index.json` (`schema` 1) lists each app with its last build first:

```json
{"schema": 1, "updated": "...", "apps": [{"package": "com.kuhy.x", "name": "X", "repo": "kuhyx/x", "public": false,
  "icon": "com.kuhy.x/icon.png", "versions": [{"version_name": "1.2.8", "release": 128, "release_name": "Nemesis",
  "built_as": "1.2.8", "version_code": 42, "private_inputs": [],
  "file": "com.kuhy.x/com.kuhy.x-1.2.8+42.apk", "size": 0, "sha256": "...", "signer_sha256": "...",
  "min_sdk": 26, "added": "...", "commit": "abc1234", "notes": "commit subjects since the last build"}]}]}
```

`built_as` is the version that the APK itself shows in the Android settings.
The builds from before 2026-12-23 show their old version there.

## The phone runs the store app

The GitHub release page of this repo holds the APK for the first install.

## GitHub releases

This PC makes them; no GitHub Actions. After `release` or `release-all`, each build on the public shelf also goes to
its repo's GitHub releases, in a background unit of its own. A private repo's app, or a build with a private input,
never does, and nothing is uploaded unless GitHub says right then that the repo is public.
By hand, with no rebuild: `scripts/store.sh publish PACKAGE[:versionCode]`.
On the phone, that page shows the file `app-store.apk`, and you tap it.
Then you tap the button `Install`.
Later the store takes each new build of the store app from the shelf.

The store shows the apps of public repos with no sign in.
You type the password of `appstore` in `Settings`.
Then the store shows the private apps too.

- The app reads the shelf as the `dufs` user `appstore`.
- That user can read `/apps` and no more.
- `~/src/dufs-cloud/scripts/add_dufs_login.sh appstore /apps ro` made it.
- With no password, the app reads just `public/index.json`.
- A wrong password shows the public apps and a note to check `Settings`.
- The app never sends the password to `public/`.
- You can change the URL and the sign in in `Settings`.

Each app on the shelf shows one of these.

- `Install`: the phone lacks the app.
- `Update`: the shelf has a `versionCode` past the phone's.
- `Open`: the phone has the last build, or one past the shelf's.
- A grey button says why the app can do no more, in two ways:
  - Some other key signed the app on the phone, such as a debug build.
  - Android would take that update only once you drop the app.
  - That would wipe the data of the app.
  - The app needs a later Android than the one on the phone.
- `Hidden` is grey too: `Focuser` hides that app now, and the phone still has it.

The app shows all the apps on one screen.
The store app has the first place.
Then the app shows each app that has an update or installs one now.
Then it shows the rest, with the last build on the shelf first.
You tap an app and see its page.

### The store installs each update for you

- Each release tells the phone at once: `shelf/push.py` writes one short message to kuhy's database.
- The store holds one connection to that database (`WakeService.kt`), so Android always shows a note for it.
- The message comes over that connection, and the job `AutoUpdateJob.kt` runs within seconds.
- The same connection wakes kuhy's other apps when there is news for them.
- The store gets the login for the database from `TodoImpl`: open that app once on a new phone.
- Android also runs the job about once in 15 minutes, in case a message gets lost.
- The job runs on Wi-Fi and on mobile data, but not while the phone roams.
- To keep it off mobile data, turn off `Background data` for the store in the Android settings.
- The job reads the shelf, then gets and installs each update.
- The app keeps the last `index.json` and its tag.
- The shelf sends the list just when it has a new one.
- You do not need to tap.
- With no message, Android can start the job late while the phone sleeps.
- The store does the same at once when you start it.
- It never installs an app that the phone lacks.
- The job waits with an app that you use at that time, and looks again 5 minutes later (`InUse.kt`).
- An app whose service runs counts as in use, for example while it plays music.
- Some apps always run a service, for example to receive messages, and start again after an update.
- Such an app has the mark `com.kuhy.app_store.RESTARTS` in its manifest, and waits just while its window is open.
- One with an accessibility service tells the store itself that its window is closed (`Owner.closed`).
- The job updates the store app first, then starts again for the rest.

`Focuser` is the device owner of the phone.
It installs an app for the store with no tap (`Owner.kt`), its own app too.
It also keeps Android from stopping the job after it hid the store for a night.
The next part holds just for a phone with no `Focuser`.

The file `push.json` on the shelf turns the messages on, and it can name another place in the database.
The file needs the password, so just a phone with the password gets the message.
With no such file, the shelf sends nothing, and the phone still looks on its own.

Android knows which apps the store did not install.
Android wants one tap for the first update of such an app.
A PC or a file manager put such apps on the phone.
You tap `Update` once, and the next update needs no tap.
The store shows a note on the phone with the names of these apps.

The page of an app lists each build that the shelf keeps.
It shows the commit notes of each build.
You can install an old build too.
Its code must still pass the code on the phone.

The app gets the patch for the build on the phone.
`Patch.kt` makes the new APK from that build and the patch.
With no patch on the shelf, the app gets the whole APK.
It does the same when the patch fails.
Then the app checks the APK.
The package, the `versionCode`, the `SHA-256` hash and the signer must match `index.json`.
Then `PackageInstaller` puts the APK on the phone.
The app calls it through `PmChannel.kt` on the channel `app_store/pm`.
From Android 12 on, Android asks you once, at the first install of an app.
No update of that app needs a tap from then on.
You can leave the store while it installs: the installs go on, and a notification shows it when they take over ten seconds.
Closing the store from the list of recent apps stops them.
When a download breaks, the store goes on from where it stopped. When Android wants a tap and the store is not
on screen, a notification says so.
`Update all` gets the update of the store app first.
The store stops, starts again and then updates the rest.

## These commands run the tests

```sh
python3 -m unittest discover -s tests -t .
cd app && flutter analyze && flutter test --reporter=compact
```
