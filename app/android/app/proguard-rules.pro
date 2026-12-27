# zstd-jni (Patch.kt): a dictionary passed by reference is only safe while its buffer lives, and this field, which
# nothing reads, is all that holds it. Without the rule R8 drops the field, the garbage collector unmaps the installed
# APK in the middle of a patch, and the store crashes (SIGSEGV in ZSTD_decompressDCtx, 2026-12-26 and 2026-12-27).
# The rules inside the library do not name it.
-keepclassmembers class com.github.luben.zstd.ZstdDictDecompress {
    java.nio.ByteBuffer sharedDict;
}
