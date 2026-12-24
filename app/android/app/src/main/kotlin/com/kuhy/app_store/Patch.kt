package com.kuhy.app_store

import com.github.luben.zstd.ZstdDecompressCtx
import com.github.luben.zstd.ZstdDictContentType
import com.github.luben.zstd.ZstdDictDecompress
import java.io.File
import java.io.RandomAccessFile
import java.nio.MappedByteBuffer
import java.nio.channels.FileChannel.MapMode

/**
 * A new APK out of the installed one and the shelf's patch (`shelf/patches.py`): a zstd frame with the installed
 * APK as its prefix. All three files are mapped, not read into memory: an APK may be 80 MB. Whatever comes out is
 * checked like a download (sha256, signer), so a wrong base only costs the attempt.
 */
object Patch {
    fun apply(base: File, patch: File, out: File, size: Long) {
        ZstdDictDecompress(map(base), true, ZstdDictContentType.RAW_CONTENT).use { dict ->
            ZstdDecompressCtx().use { ctx ->
                ctx.loadDict(dict)
                RandomAccessFile(out, "rw").use { file ->
                    file.setLength(size)
                    ctx.decompress(file.channel.map(MapMode.READ_WRITE, 0, size), map(patch))
                }
            }
        }
    }

    private fun map(file: File): MappedByteBuffer =
        RandomAccessFile(file, "r").use { it.channel.map(MapMode.READ_ONLY, 0, it.length()) }
}
