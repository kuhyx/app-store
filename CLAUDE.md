# CLAUDE.md — app-store

kuhy's personal app store. Remote: `github.com/kuhyx/app-store` (public, kuhy 2026-12-16; nothing secret is committed, and a GitHub release APK must never carry the shelf login). README.md describes the whole thing
(shelf layout, index.json schema 1, versionCode rule, what the shelf refuses, the phone app's states). DOCS-phone-updates.md: `phone_deploy.sh`,
a release's word on the phone, `store.sh install`.

- `shelf/` Python (stdlib only) behind `scripts/store.sh`: `release` (find the Flutter app, carry gitignored inputs
  from kuhy's checkout when run in a worktree, `flutter build apk --release`, add), `next`, `add`, `list`, `remove`,
  `where`. aapt2/apksigner from the newest Android build-tools read the APK. Every index change runs under the
  shelf's flock with atomic writes.
- `shelf/turns.py` (kuhy 2026-12-24: two sessions must not clash): one `release` per package at a time
  (`~/.local/state/app-store/turns/<package>.lock` names the holder); a waiter takes the other's build of the same
  commit; a checkout lacking a pushed commit that the newest shelf build has is refused (pull first).
  The next in line builds meanwhile and waits only for the shelf.
- App builds run side by side: `shelf/gradle_plugin.py` bind-mounts (bwrap) a private copy of the SDK's Gradle plugin
  for each build, kept in `~/.local/state/app-store/gradle-plugin/<gradle version>-<n>`. Never hold a store-wide lock
  around an app build: it also holds through the wait for a build slot. Games still take turns (`build_turn`).
- `shelf/godot.py`: games (kuhy 2026-12-23: "i dont see games available in app store"). Found by an Android preset in
  `export_presets.cfg`; versionCode stamped there for the build; a repo's `tools/export_build.sh --android` wins over
  plain `godot`; repacked (engine uncompressed, but compressed when the APK would pass 50 MiB) and signed here, whatever
  key Godot used. A repo with several Android presets is several apps: `release` builds
  each in turn or the one `--package` names, and its own exporter gets `--android <out> <package>`. A phone copy signed with a debug
  key takes no shelf build: never uninstall it (saves), `adb install -r -i com.kuhy.app_store` once its own APK
  signed again with both keys and a lineage (`~/.android/release/*-to-release.lineage`, `apksigner sign --lineage`).
  Without `-i` the store's first update waits for a dark screen, which a phone on USB with "stay awake" never has.
- Shelf: `<dufs serve-path>/apps` (= `/home/kuhy/data/cloud/apps`), served at `https://kuhy-cloud.duckdns.org/apps/`.
  `APP_STORE_SHELF`, `APP_STORE_SIGNER=any`, `APP_STORE_DEFINES` override it in tests.
- Only APKs signed with kuhy's release key (`9dcc2e6c...f846`, same as `phone_deploy.sh`) and packages
  `com.kuhy.` / `dev.kuhy.` / `com.kadonoakari` / `io.itch.kuhyx.` go on the shelf, and none that declares an accessibility service
  (`READS_SCREEN` in `shelf/apk.py`: his bank blocked its app on 2026-12-29, most likely over one). Keep all three
  checks (the store must never become a sideload path past focus mode). The app checks again: package, versionCode, sha256, signer.
- `app/` Flutter (`com.kuhy.app_store`): `lib/store/` catalog, client (Basic auth), status, controller;
  `lib/ui/` pages. Kotlin `PmChannel.kt` is the package-manager bridge, channel `app_store/pm`, `Installer.kt` the install itself;
  `AutoUpdateJob.kt` (JobScheduler, every 15 minutes, any network but roaming; at once on a push) runs Dart's
  `autoUpdateMain` in a windowless engine (`lib/store/auto_update.dart`): installs what needs no dialog (installer of record is the store,
  or itself), one notification names the rest. An auto install must never open a dialog or a settings page.
  An app in use waits 5 minutes (`InUse.kt`; the screen may be on). One whose service never stops (Unified; kuhy
  2026-12-25: "make it so it updates by itself") sets the meta-data `com.kuhy.app_store.RESTARTS` = "true", and then
  only its open window counts: only for an app that starts again on MY_PACKAGE_REPLACED and loses nothing when killed.
  The new build's mark counts (`restarts` in the index, then the APK itself). An app whose service Android holds always counts
  as in use, so never ask Android about focus-owner (its VPN; ask it: `Owner.closed`) or the store (its running
  AutoUpdateJob; `MainActivity.onScreen`). The holder counts, not the app: an accessibility service is held by the
  system, always "in sight". A RESTARTS app with one exports a provider `<package>.store` that answers `closed` to the
  store alone, with Bundle `ok`. An app Focuser hides shows `Hidden`.
  Home is a no-scroll grid; order (kuhy 2026-12-22): the store, updates/installing, then latest updated.
  Tiles are never scaled down (kuhy 2026-12-25, one component variant): what does not fit goes on the next page.
  `InstallReceiver.kt` takes the session result; each background run drops the store's sessions left over 10 minutes.
  Read framework objects through getters by name (`getSessionId()`): SDK 36's jar has fields that Android 17 lacks.
  Tests share fakes in `test/support.dart`.
- A Wi-Fi that blocks the store (kuhy 2026-12-22): `MobileData.kt` binds the process to the mobile network for the
  list and every install. Automatic updates use mobile data (kuhy 2026-12-24: "i would expect it to just run updates
  in the background", on 5G; they had waited for Wi-Fi): never gate them on Wi-Fi again. Android allows the binding only
  because focus-owner's DNS filter VPN exempts `com.kuhy.app_store` (`DnsFilterVpnService.kt` in kuhyx/phone-focus-mode).
- Leaving the store (kuhy 2026-12-25: an install goes on): Android 17 cuts the network of an app 6 s after it leaves the
  screen and freezes it after 70 s. `DownloadService.kt` (foreground service) holds the store; `_awake` in `controller.dart`
  spans a whole run of installs, since Android refuses a new hold in the background. `ShelfClient.download` takes a broken
  download up where it stopped. A dialog Android asks for meanwhile waits for the store to be on screen (`InstallReceiver.ask`),
  with a notification. So `context is Activity` does not mean "on screen": ask `MainActivity.onScreen`.
  Back on the first page is Android's, not Flutter's: it ends the window (and its downloads) unless the store was opened from
  the home screen, so `MainActivity.leaveOnBack` sends it to the back instead.
- Battery (kuhy 2026-12-24: "10x ... WITHOUT reducing their functionalities"): the store's cost was mobile data, 79
  whole APKs in a day. `shelf/patches.py` + `Patch.kt` (zstd-jni) send only what changed since the installed build;
  `ShelfClient` asks for the list by its tag. Any fault of a patch falls back to the whole APK: keep that path.
- Push (kuhy 2026-12-22: "in the background on their own"): `release`, `release-all`, `add` end in `shelf/push.py`,
  one write to kuhy's Realtime Database: `<root>/<package with "-" for ".">` = `{id, at, data}`, a state and no queue.
  `<shelf>/push.json` turns it on and may name another `root` than `wake/v1`; the app reads it with the shelf login.
- The phone's one connection (kuhy 2026-12-28: no Firebase messaging in his apps): `WakeService.kt`, a foreground
  service of type `specialUse`, listens on `<root>` (`WakeStream.kt`). Its own event runs
  `AutoUpdateJob`; an event for another `com.kuhy.*` app becomes the broadcast `com.kuhy.action.WAKE` (extras `id`,
  `data`) to that package, guarded by the signature permission `com.kuhy.permission.WAKE`, which both apps declare.
  A node `com-kuhy-app_store-note-<tag>` with `data` = `{title, body}` is a message for kuhy himself: the store shows it
  with a sound (`TapNote.message`), unless it is over four days old. Its writer is digital-wellbeing's away mode
  (`lib/payloads/away-mode/phone_push.py`), whose heat alarms come this way: keep the name and the fields.
  The login comes from TodoImpl (`com.kuhy.action.LOGIN` to the service) and is kept in `noBackupFilesDir`: never log
  it, nor the text of a network error, which can hold the token. Without one a note asks kuhy to open TodoImpl.
  Only a 400 from the token address drops the login. The exact alarm is there because Android lets only such an alarm
  start a foreground service from the background. The 15-minute job stays the fallback.
  Battery (kuhy 2026-12-29: "lower than fennec"): it speaks the database's websocket (`DatabaseLine.kt`), not the HTTP
  event stream, whose "keep-alive" each 30 s held the radio on. The database hangs up after 120 s without a word from
  the phone, so an exact alarm asks each 100 s, at the same moment as every second beat of Unified: keep them in step.
- A lockdown hides the store: Android then files it under standby bucket NEVER (50) and runs none of its jobs until it
  is opened. focus-owner lists it in `USER_CONTROL_DISABLED_PACKAGES`, which exempts it; keep it there.
- Never tell kuhy to install an app (2026-12-29: "you install it ... permanently for all future sessions"): the phone
  updates by itself, and the last lines of a release say what it runs (`shelf/phone.py`). An app the phone lacks and he
  asked for: `store.sh install PACKAGE` (adb). `phone_deploy.sh` waits for the release unit, so that check stays short.
- No dialogs (kuhy 2026-12-22): apps the store did not install go through focus-owner, the device owner
  (`Owner.kt` -> its `StoreInstallProvider.kt`), which hands them to the store. It installs its own update too
  (its process dies first: `Owner.install` then watches the installed version). Mass updates take the store FIRST;
  `Rest` (Dart prefs) + `ReplacedReceiver` reopen the store and go on.
- Public shelf (kuhy 2026-12-16): apps of public GitHub repos whose kept builds have no private inputs
  (dart-defines, gitignored or never-added lib/ or assets/ files) live in `<shelf>/public/<package>/`, listed by
  `public/index.json`, served with no login by kuhyx/dufs-cloud's read-only `dufs-apps-public` unit. The rest
  stays behind dufs user `appstore` (read-only, `/apps`; `~/.config/dufs/logins/appstore.env`). The store's
  own build bakes in no login (so it is public); kuhy types the password in Settings once.
- `release-all` builds every app under ~/src from its pushed default branch in a throwaway worktree
  (`~/.cache/app-store/worktrees`), but the merged (`MERGED`, `shelf/fleet.py`) and retired ones (`RETIRED`,
  `shelf/config.py`: the shelf refuses them); `sync` re-checks visibility and moves apps.
- versionCode = commit count + `.versioncode-offset`, raised above the shelf's newest and the code last seen on
  the phone (`~/.local/state/app-store/phone-codes/<package>`, written by `phone_deploy.sh`), at most +50 over that count.
- Versions (kuhy 2026-12-23: "on each version release at least one digit ... shpuld chang"): `shelf/releases.py`.
  Release n = x.y.z digits of n (128 = 1.2.8) + entry n of the app's own list (`shelf/names/*.txt`, map in
  `names/apps.json`). pubspec's version is ignored. A new app takes a spare list by itself; better: give it a fitting
  one in apps.json before its first release, and add a spare file when fewer than 5 are left (a test counts them).
  Never reorder or insert in a list in use: it renames shown releases. Ledger `<shelf>/releases.json` (private), written
  under the shelf's lock; the public page (`scripts/site_releases.py`) numbers GitHub releases from it too, by commit.
  GitHub titles: `scripts/github_titles.py` (timer `app-store-github-titles`, units linked from `systemd/`) sets
  `1.2.4 Alkeste (199)` on every APK release of a kuhyx repo; the tags carry no release number.
- GitHub releases (kuhy 2026-12-24: no GitHub Actions): `shelf/github.py`, `store.sh publish PACKAGE[:versionCode]`.
  `release` and `release-all` run it for their public-shelf builds in a unit of its own (phone_deploy waits for the
  release unit); not `add`. Tags and asset names are the old `release-apk` workflows'; nothing is ever deleted. A
  private APK on GitHub cannot be taken back: public shelf, no private input, kuhy's key, the commit on the default
  branch, and GitHub calling the repo public right before each upload; any doubt, no upload. Tags of a repo with
  several apps start with the app (`clock-v...`); the public page leaves those out.
- Repos with only a browser build get their app from utils `site_app/android.py` (`[site_app.android]` in
  repo-contract.toml): `publish.py` packs the APK itself, asks `store.sh next PACKAGE --repo PATH` for the version, then
  runs `store.sh add`. `release` and `release-all` do not see these apps.
- Every production build goes through this store (kuhy 2026-12-22): `~/.claude/scripts/phone_deploy.sh` calls
  `store.sh release --detach` and parses its `started <unit>` / `log: <path>` lines and the log's `on the shelf: <file>`
  and `store: flutter build apk failed`: keep those texts. Exit 48 there = this store failed and adb was only a
  stopgap: fix it here, rerun until 0 (`~/.local/state/app-store/fallbacks.log` lists each case).

- A release runs up to four calls (`lint_first` in `shelf/ahead.py`). Each holds a build slot for less than 60 s.
- First the Dart code (`shelf/dart_first.py`), then Kotlin and Java, then lint, then `flutter build apk`.
- An app with `checkReleaseBuilds` in its build file gets no lint call.
- The last call uses the work of the ones before it.
- Only an app with a `flutter_worker.gradle` gets the Dart call: in its android/, or a shared one its build file applies.
- The last call runs with `--no-pub`: `pub get` ran before the build slot (`needs_no_pub` in `shelf/ahead.py`).
- An app without that file gets no Dart call. It asks for the others with the line `# app-store: lint-first`.
  The line goes in its android/gradle.properties.
- After a Flutter update, run `flutter build apk --release -v`. Find the `flutter assemble` line in it.
  Its values must match `shelf/dart_first.py`. With other values the Dart code builds twice.
- A detached release has no `GRADLE_OPTS` (`PASS_ENV` in `shelf/cli.py`): the board's build slot sets them
  (`buildlock_gradle.sh` in todoImplementer). Without them a build takes 340 s of CPU, not 143.

## Commands

- test: `python3 -m unittest discover -s tests -t .` and `cd app && flutter test --reporter=compact`
- nightly: `scripts/nightly.sh`
- lint: `cd app && flutter analyze && dart format --output=none --set-exit-if-changed lib test`
- build: `scripts/store.sh release . --detach` (the store itself goes on its own shelf; follow the printed log)
- deploy: `git -C ~/src/app-store pull --ff-only && ~/src/app-store/scripts/store.sh release ~/src/app-store --detach`;
  the phone then updates the store from itself (first install on a new phone: the APK on the GitHub release page).
- run: `cd app && flutter run` (phone attached; the shelf side is `scripts/store.sh list`)
- test-changed: `scripts/test_changed.sh`
- coverage: n/a: dropped (kuhy, 2026-11-27)
- coverage-gaps: n/a: dropped (kuhy, 2026-11-27)
