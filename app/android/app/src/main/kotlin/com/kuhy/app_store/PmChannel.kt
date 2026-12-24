package com.kuhy.app_store

import android.app.Activity
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageInfo
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.io.File
import java.security.MessageDigest
import kotlin.concurrent.thread

/**
 * The package-manager half of the store (channel `app_store/pm`): what is installed, what a downloaded APK
 * really is (package, versionCode, signer, file hash), the install itself through a PackageInstaller session,
 * and opening an app. The Dart side decides; this side only reports and acts. Serves both the app's own engine
 * and the background one of AutoUpdateJob; `onAutoDone` is that job's end.
 */
class PmChannel(private val context: Context, private val onAutoDone: (again: Boolean) -> Unit = {}) {
    private companion object {
        const val IDLE_TIMEOUT_MS = 60_000L
        const val WATCH_MS = 1_500L
        const val GONE_LOOKS = 3
        const val DISMISSED_LOOKS = 20
    }

    private val packageManager = context.packageManager
    private val packageName = context.packageName

    fun attach(engine: FlutterEngine) {
        MethodChannel(engine.dartExecutor.binaryMessenger, "app_store/pm").setMethodCallHandler { call, result ->
            try {
                handle(call, result)
            } catch (e: Exception) {
                result.error("pm", e.message ?: e.javaClass.simpleName, null)
            }
        }
    }

    private fun handle(call: MethodCall, result: MethodChannel.Result) {
        when (call.method) {
            "sdkInt" -> result.success(Build.VERSION.SDK_INT)
            "installed" -> result.success(installed(call.argument<List<String>>("packages") ?: emptyList()))
            "canInstall" -> result.success(packageManager.canRequestPackageInstalls() || Owner.ready(context))
            "openInstallSettings" -> {
                context.startActivity(
                    Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:$packageName"))
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                )
                result.success(null)
            }
            "checkApk" -> result.success(checkApk(call.argument<String>("path")!!))
            "patch" -> patch(call, result)
            "install" -> install(call.argument<String>("path")!!, call.argument<Boolean>("auto") ?: false, result)
            "launch" -> {
                val intent = packageManager.getLaunchIntentForPackage(call.argument<String>("package")!!)
                if (intent != null) context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                result.success(intent != null)
            }
            "roaming" -> result.success(roaming())
            "holdMobileData" -> MobileData.hold(context) { result.success(it) }
            "canReopen" -> result.success(Owner.ready(context))
            "onMobileData" -> result.success(MobileData.bound)
            "releaseMobileData" -> {
                MobileData.release()
                result.success(null)
            }
            "notifyTapNeeded" -> {
                TapNote.show(context, call.argument<List<String>>("names") ?: emptyList())
                result.success(null)
            }
            "pushReady" -> result.success(Push.ready(context))
            "configurePush" -> {
                Push.configure(context, call.argument<String>("json")!!)
                result.success(null)
            }
            "free" -> InUse(context).free(call.argument<String>("package")!!) { result.success(it) }
            "autoDone" -> {
                result.success(null)
                onAutoDone(call.argument<Boolean>("again") ?: false)
            }
            else -> result.notImplemented()
        }
    }

    private fun installed(packages: List<String>): Map<String, Map<String, Any?>> {
        val out = HashMap<String, Map<String, Any?>>()
        val owner = Owner.ready(context)
        for (pkg in packages) {
            val shown = runCatching { packageManager.getPackageInfo(pkg, PackageManager.GET_SIGNING_CERTIFICATES) }.getOrNull()
            val info = shown ?: hiddenInfo(pkg) ?: continue
            out[pkg] = mapOf(
                "code" to code(info), "name" to info.versionName, "signer" to signer(info),
                "silent" to (shown != null && silent(pkg, owner)), "hidden" to (shown == null),
            )
        }
        return out
    }

    /**
     * An app the device owner hides counts as not installed in every plain question (Cloud, hidden each night,
     * showed "Install"). Android still knows it, marked installed; an app removed with its data kept is not.
     */
    private fun hiddenInfo(pkg: String): PackageInfo? = runCatching {
        packageManager.getPackageInfo(
            pkg, PackageManager.MATCH_UNINSTALLED_PACKAGES or PackageManager.GET_SIGNING_CERTIFICATES,
        )
    }.getOrNull()?.takeIf { (it.applicationInfo?.flags ?: 0) and ApplicationInfo.FLAG_INSTALLED != 0 }

    /** Of the network the store's traffic takes: the mobile one while [MobileData] holds it. */
    private fun roaming(): Boolean {
        val manager = context.getSystemService(ConnectivityManager::class.java)
        val network = manager.boundNetworkForProcess ?: manager.activeNetwork
        return manager.getNetworkCapabilities(network)
            ?.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_ROAMING) == false
    }

    /**
     * Whether `pkg` updates with no dialog: the store's own installs and itself from API 31, and the rest through
     * the device owner.
     */
    private fun silent(pkg: String, owner: Boolean): Boolean =
        (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && (pkg == packageName || installedByUs(pkg))) ||
            owner

    private fun installedByUs(pkg: String): Boolean = Build.VERSION.SDK_INT >= Build.VERSION_CODES.R &&
        packageManager.getInstallSourceInfo(pkg).installingPackageName == packageName

    /** Takes a second or so for a big app, hence the thread. */
    private fun patch(call: MethodCall, result: MethodChannel.Result) {
        val base = File(packageManager.getApplicationInfo(call.argument<String>("package")!!, 0).sourceDir)
        val patch = File(call.argument<String>("patch")!!)
        val out = File(call.argument<String>("out")!!)
        val size = call.argument<Number>("size")!!.toLong()
        val main = Handler(Looper.getMainLooper())
        thread {
            // Throwable: a missing native library is an Error, and then the whole APK is downloaded.
            val failed = runCatching { Patch.apply(base, patch, out, size) }.exceptionOrNull()
            main.post {
                if (failed == null) result.success(null) else result.error("patch", failed.toString(), null)
            }
        }
    }

    private fun checkApk(path: String): Map<String, Any?> {
        val info = packageManager.getPackageArchiveInfo(path, PackageManager.GET_SIGNING_CERTIFICATES)
            ?: throw IllegalArgumentException("not a readable APK")
        return mapOf(
            "package" to info.packageName,
            "code" to code(info),
            "name" to info.versionName,
            "signer" to signer(info),
            "sha256" to fileSha256(File(path)),
        )
    }

    private fun code(info: PackageInfo): Long = info.longVersionCode

    private fun signer(info: PackageInfo): String? {
        val signing = info.signingInfo ?: return null
        val certs = if (signing.hasMultipleSigners()) signing.apkContentsSigners else signing.signingCertificateHistory
        val first = certs?.firstOrNull() ?: return null
        // The history lists the original cert first; a rotated key is the last one.
        val cert = if (signing.hasMultipleSigners()) first else certs.last()
        return hex(MessageDigest.getInstance("SHA-256").digest(cert.toByteArray()))
    }

    private fun fileSha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buf = ByteArray(1 shl 16)
            while (true) {
                val n = input.read(buf)
                if (n < 0) break
                digest.update(buf, 0, n)
            }
        }
        return hex(digest.digest())
    }

    private fun hex(bytes: ByteArray): String = bytes.joinToString("") { "%02x".format(it) }

    /**
     * An app the store did not install: the device owner puts it in with no dialog and makes it the store's. It
     * cannot wait for the app to be unused: the Dart side asks `free` ([InUse]) first. A Focuser before
     * 2026-12-23 refuses its own update: `refused` then does it Android's way, with a tap.
     */
    private fun installByOwner(file: File, target: String?, result: MethodChannel.Result, refused: () -> Unit) {
        val main = Handler(Looper.getMainLooper())
        thread {
            val done = runCatching { Owner.install(context, file, target) }
            main.post {
                val ok = done.getOrNull()?.getBoolean("ok") == true
                val message = done.exceptionOrNull()?.message ?: done.getOrNull()?.getString("message")
                if (!ok && target == Owner.PACKAGE) refused() else result.success(mapOf("ok" to ok, "message" to message))
            }
        }
    }

    /**
     * Android's final word can get lost (Homer, 2026-12-22: installed, yet "installing" for good). So look: a
     * session that is gone is over, and one whose dialog has long been gone with the store in front was not
     * confirmed. `gone` and `dismissed` count the looks in a row that found that: the usual answer comes first,
     * and a big app may still be going in after its dialog closed.
     */
    private fun watch(id: Int, target: String?, started: Long, gone: Int = 0, dismissed: Int = 0) {
        Handler(Looper.getMainLooper()).postDelayed({
            val waiting = InstallReceiver.pending[id] ?: return@postDelayed
            val isGone = packageManager.packageInstaller.getSessionInfo(id) == null
            val isDismissed = !isGone && waiting.asked && (context as? Activity)?.hasWindowFocus() == true
            val goneNow = if (isGone) gone + 1 else 0
            val dismissedNow = if (isDismissed) dismissed + 1 else 0
            if (goneNow < GONE_LOOKS && dismissedNow < DISMISSED_LOOKS) {
                watch(id, target, started, goneNow, dismissedNow)
                return@postDelayed
            }
            InstallReceiver.pending.remove(id) ?: return@postDelayed
            if (isDismissed) runCatching { packageManager.packageInstaller.abandonSession(id) }
            val ok = isGone && target != null &&
                runCatching { packageManager.getPackageInfo(target, 0).lastUpdateTime >= started }.getOrDefault(false)
            waiting.result.success(mapOf("ok" to ok, "message" to if (ok) null else "not installed: tap again"))
        }, WATCH_MS)
    }

    /**
     * One PackageInstaller session; the result arrives once Android reports the final status. An `auto` install
     * never opens a dialog, and from API 34 waits until the app is not in use (an update closes it).
     */
    private fun install(path: String, auto: Boolean, result: MethodChannel.Result) {
        val target = packageManager.getPackageArchiveInfo(path, 0)?.packageName
        if (!auto || target == null) return commit(path, target, auto, result)
        // Asked again: kuhy may have opened the app during the download.
        InUse(context).free(target) { free ->
            if (!free) {
                result.success(mapOf("ok" to false, "message" to "in use"))
                return@free
            }
            try {
                commit(path, target, auto = true, result)
            } catch (e: Exception) {
                result.error("pm", e.message ?: e.javaClass.simpleName, null)
            }
        }
    }

    private fun commit(path: String, target: String?, auto: Boolean, result: MethodChannel.Result) {
        val file = File(path)
        // A lockdown of Focuser hides the store, and Android then forgets that it may install apps: Focuser does it.
        val allowed = packageManager.canRequestPackageInstalls()
        val ours = target == null || allowed && runCatching { installedByUs(target) }.getOrDefault(false)
        if (ours || !Owner.ready(context)) return session(file, target, auto, result)
        installByOwner(file, target, result) {
            try {
                session(file, target, auto, result)
            } catch (e: Exception) {
                result.error("pm", e.message ?: e.javaClass.simpleName, null)
            }
        }
    }

    private fun session(file: File, target: String?, auto: Boolean, result: MethodChannel.Result) {
        val installer = packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        params.setSize(file.length())
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        }
        val id = installer.createSession(params)
        InstallReceiver.pending[id] = InstallReceiver.Pending(result, auto)
        try {
            installer.openSession(id).use { session ->
                file.inputStream().use { input ->
                    session.openWrite("base.apk", 0, file.length()).use { out ->
                        input.copyTo(out, 1 shl 16)
                        session.fsync(out)
                    }
                }
                val intent = Intent(context, InstallReceiver::class.java).setAction(InstallReceiver.ACTION)
                val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE
                val sender = PendingIntent.getBroadcast(context, id, intent, flags).intentSender
                // Only the installer of record may ask whether an app is in use. Not for Focuser and the store: an app
                // whose service Android holds counts as visible, and it holds Focuser's VPN for good and the store's
                // AutoUpdateJob right now, so the wait ran out each time (kuhy's phone, 2026-12-23). InUse has asked
                // the two themselves just before.
                if (auto && Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE &&
                    target != null && target != Owner.PACKAGE && target != packageName && installedByUs(target)
                ) {
                    // Not the GENTLE_UPDATE preset: it also counts an app that is not even running as in use at
                    // times (seen on API 36), and the update then never goes in. InUse has looked at foreground
                    // services (music, a workout timer) just before.
                    val unused = PackageInstaller.InstallConstraints.Builder().setAppNotTopVisibleRequired().build()
                    installer.commitSessionAfterInstallConstraintsAreMet(id, sender, unused, IDLE_TIMEOUT_MS)
                } else {
                    session.commit(sender)
                }
            }
            watch(id, target, file.lastModified())
        } catch (e: Exception) {
            InstallReceiver.pending.remove(id)
            installer.abandonSession(id)
            throw e
        }
    }
}
