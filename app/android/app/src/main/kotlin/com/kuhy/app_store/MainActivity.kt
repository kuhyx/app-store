package com.kuhy.app_store

import android.app.PendingIntent
import android.content.Intent
import android.content.pm.PackageInfo
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.io.File
import java.security.MessageDigest

/**
 * The package-manager half of the store (channel `app_store/pm`): what is installed, what a downloaded APK
 * really is (package, versionCode, signer, file hash), the install itself through a PackageInstaller session,
 * and opening an app. The Dart side decides; this side only reports and acts.
 */
class MainActivity : FlutterActivity() {
    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "app_store/pm").setMethodCallHandler { call, result ->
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
            "canInstall" -> result.success(packageManager.canRequestPackageInstalls())
            "openInstallSettings" -> {
                startActivity(
                    Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:$packageName"))
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                )
                result.success(null)
            }
            "checkApk" -> result.success(checkApk(call.argument<String>("path")!!))
            "install" -> install(call.argument<String>("path")!!, result)
            "launch" -> {
                val intent = packageManager.getLaunchIntentForPackage(call.argument<String>("package")!!)
                if (intent != null) startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                result.success(intent != null)
            }
            else -> result.notImplemented()
        }
    }

    private fun installed(packages: List<String>): Map<String, Map<String, Any?>> {
        val out = HashMap<String, Map<String, Any?>>()
        for (pkg in packages) {
            try {
                val info = packageManager.getPackageInfo(pkg, PackageManager.GET_SIGNING_CERTIFICATES)
                out[pkg] = mapOf("code" to code(info), "name" to info.versionName, "signer" to signer(info))
            } catch (_: PackageManager.NameNotFoundException) {
                // not installed
            }
        }
        return out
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

    /** One PackageInstaller session; the result arrives once Android reports the final status. */
    private fun install(path: String, result: MethodChannel.Result) {
        val file = File(path)
        val installer = packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        params.setSize(file.length())
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        }
        val id = installer.createSession(params)
        InstallReceiver.pending[id] = result
        try {
            installer.openSession(id).use { session ->
                file.inputStream().use { input ->
                    session.openWrite("base.apk", 0, file.length()).use { out ->
                        input.copyTo(out, 1 shl 16)
                        session.fsync(out)
                    }
                }
                val intent = Intent(this, InstallReceiver::class.java).setAction(InstallReceiver.ACTION)
                val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE
                session.commit(PendingIntent.getBroadcast(this, id, intent, flags).intentSender)
            }
        } catch (e: Exception) {
            InstallReceiver.pending.remove(id)
            installer.abandonSession(id)
            throw e
        }
    }
}
