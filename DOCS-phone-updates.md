# The phone gets each new build

## Each app build goes on the shelf

- `~/.claude/scripts/phone_deploy.sh <app> --release` calls `release` for you.
- It waits for the build and checks that the server gives out the APK.
- Exit code `0` means the shelf holds the build.
- Exit code `34` means the app does not build.
- Exit code `48` means the store broke.
- With code `48`, the script tries `adb` once and still fails.
- You then fix the store and run the script again, until code `0`.
- `~/.local/state/app-store/fallbacks.log` lists each such case.

## A release says what the phone runs

- After the build, `release` asks the phone which version it has (`shelf/phone.py`).
- `release` waits up to 60 seconds for the new build there.
- Then the log shows one of three lines.
  - `on the phone`: the phone has the new build.
  - `not on the phone yet`: the phone gets the build later, with no tap.
  - `NOT on the phone`: the phone lacks the app.
- `store.sh install <package>` puts such an app on the phone with `adb`.
- kuhy must want that app on his phone.
- Each later update then needs no tap.
- The command skips an app that `Focuser` hides now.
