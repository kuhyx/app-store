import java.util.Properties

plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

// kuhy's release key, kept out of the repo (android/key.properties is gitignored; `store.sh release` copies
// ~/.android/release/key.properties in for the build). Every com.kuhy.* app carries the one key, so updates
// install over each other. With no key.properties the build falls back to the debug key, and the shelf
// refuses that APK (shelf/catalog.py `check`).
val keystoreProperties = Properties().apply {
    val f = rootProject.file("key.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

android {
    namespace = "com.kuhy.app_store"
    compileSdk = 37 // zstd-jni asks for 37; Flutter 3.50 still says 36
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        applicationId = "com.kuhy.app_store"
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        // Uses the version code from pubspec.yaml. When using split APKs, 1000 * ABI_VERSION
        // is added automatically by Flutter. (https://developer.android.com/studio/build/configure-apk-splits#configure-APK-versions)
        // You can force using the value of versionCode by specifying the `-P force-version-code-ignoring-abi=true`
        // flag during build.
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    signingConfigs {
        if (keystoreProperties.getProperty("storeFile") != null) {
            create("release") {
                storeFile = file(keystoreProperties.getProperty("storeFile"))
                storePassword = keystoreProperties.getProperty("storePassword")
                keyAlias = keystoreProperties.getProperty("keyAlias")
                keyPassword = keystoreProperties.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            signingConfig = signingConfigs.findByName("release")
                ?: signingConfigs.getByName("debug")
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}

dependencies {
    // Push.kt. No google-services plugin: the ids come from the private shelf at run time.
    implementation("com.google.firebase:firebase-messaging:26.0.3")
    // Patch.kt: Android has no zstd of its own.
    implementation("com.github.luben:zstd-jni:1.6.0-3@aar")
}

// The Dart code compiles beside Kotlin, R8 and packaging: see flutter_worker.gradle.
apply(from = rootProject.file("flutter_worker.gradle"))
