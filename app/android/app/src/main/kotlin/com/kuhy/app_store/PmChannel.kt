package com.kuhy.app_store

import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageInfo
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
 * really is (package, versionCode, signer, file hash), and opening an app; [Installer] does the install itself.
 * The Dart side decides; this side only reports and acts. Serves both the app's own engine and the background
 * one of AutoUpdateJob; `onAutoDone` is that job's end.
 */
class PmChannel(private val context: Context, private val onAutoDone: (again: Boolean) -> Unit = {}) {
    private val packageManager = context.packageManager
    private val packageName = context.packageName
    private val installer = Installer(context)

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
            "install" -> installer.install(call.argument<String>("path")!!, call.argument<Boolean>("auto") ?: false, result)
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
            "hold" -> {
                DownloadService.hold(context)
                result.success(null)
            }
            "letGo" -> {
                DownloadService.letGo(context)
                result.success(null)
            }
            "pushReady" -> result.success(Push.ready(context))
            "configurePush" -> {
                Push.configure(context, call.argument<String>("json")!!)
                result.success(null)
            }
            "free" -> {
                val pkg = call.argument<String>("package")!!
                val inUse = InUse(context)
                // Such an app is asked for the moment once the download is here.
                if (inUse.picksMoment(pkg)) {
                    result.success(true)
                } else {
                    inUse.free(pkg, call.argument<Boolean>("restarts") ?: false) { result.success(it) }
                }
            }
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
        (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && (pkg == packageName || installer.installedByUs(pkg))) ||
            owner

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
}
