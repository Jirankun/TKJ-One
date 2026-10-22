package com.tkjone.app.service

import android.content.Context
import android.content.Intent
import com.tkjone.app.R
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.concurrent.TimeUnit

data class UpdateInfo(
    val tagVersion: String,
    val title: String,
    val description: String,
    val apkUrl: String,
    val apkSizeBytes: Long,
    val htmlUrl: String
) {
    val formattedSize: String
        get() {
            if (apkSizeBytes < 1024 * 1024) {
                return String.format("%.1f KB", apkSizeBytes / 1024.0)
            }
            return String.format("%.1f MB", apkSizeBytes / (1024.0 * 1024))
        }
}

data class UpdateCheckResult(
    val updateInfo: UpdateInfo? = null,
    val error: String? = null
) {
    val hasUpdate: Boolean get() = updateInfo != null
}

object UpdateService {
    // Ambil daftar rilis, bukan endpoint /releases/latest: rilis dengan tanda "latest"
    // di GitHub bisa menunjuk versi lama, dan tag tidak selalu berawalan "v".
    private const val GITHUB_RELEASES_API = "https://api.github.com/repos/Jirankun/TKJ-One/releases"
    private const val GITHUB_RELEASES_PAGE = "https://github.com/Jirankun/TKJ-One/releases/tag"

    private val client = OkHttpClient.Builder()
        .dns(FastDns)
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .build()

    fun getCurrentVersion(context: Context): String {
        return try {
            context.packageManager.getPackageInfo(context.packageName, 0).versionName ?: "1.0.0"
        } catch (_: Exception) {
            "1.0.0"
        }
    }

    suspend fun checkForUpdate(context: Context): UpdateCheckResult {
        return withContext(Dispatchers.IO) {
            try {
                val currentVersionStr = getCurrentVersion(context)
                val currentVersion = parseVersion(currentVersionStr)

                val request = Request.Builder()
                    .url("$GITHUB_RELEASES_API?per_page=30")
                    .addHeader("Accept", "application/vnd.github.v3+json")
                    .build()
                val response = client.newCall(request).execute()
                if (response.code != 200) {
                    return@withContext UpdateCheckResult(
                        error = context.getString(R.string.update_check_failed_http, response.code)
                    )
                }

                val body = response.body?.string() ?: ""
                val releases = JSONArray(body)
                val best = findNewestRelease(releases, currentVersion)
                    ?: return@withContext UpdateCheckResult()
                val data = best.first
                val apkAsset = best.second
                val tagName = data.optString("tag_name", "")
                val cleanTag = tagName.removePrefix("v")

                UpdateCheckResult(
                    updateInfo = UpdateInfo(
                        tagVersion = cleanTag,
                        // Dipakai sebagai nama file unduhan — harus berekstensi .apk.
                        title = apkAsset.optString("name", "").ifEmpty { "TKJ-OnE-$cleanTag.apk" },
                        description = data.optString("body", context.getString(R.string.update_no_description)).trim(),
                        apkUrl = apkAsset.optString("browser_download_url", ""),
                        apkSizeBytes = apkAsset.optLong("size", 0),
                        htmlUrl = data.optString("html_url", "$GITHUB_RELEASES_PAGE/" + tagName.removePrefix("v"))
                    )
                )
            } catch (e: Exception) {
                UpdateCheckResult(error = context.getString(R.string.update_check_failed, e.message ?: ""))
            }
        }
    }

    /**
     * Ambil bagian angka dari nama versi.
     * "v1.0.2", "1.0.2" dan "1.0.2-nightly" semuanya menjadi [1, 0, 2]
     * (sebelumnya sufiks seperti "-nightly" membuat angka patch hilang).
     */
    private fun parseVersion(versionStr: String): List<Int> {
        val match = Regex("(\\d+)(?:\\.(\\d+))?(?:\\.(\\d+))?")
            .find(versionStr.trim().removePrefix("v").removePrefix("V"))
            ?: return emptyList()
        return match.groupValues.drop(1).mapNotNull { it.toIntOrNull() }
    }

    /** Rilis terbaru (bukan draft/prerelease) yang punya APK dan versinya lebih baru. */
    private fun findNewestRelease(
        releases: JSONArray,
        currentVersion: List<Int>
    ): Pair<JSONObject, JSONObject>? {
        var best: Pair<JSONObject, JSONObject>? = null
        var bestVersion: List<Int> = emptyList()
        for (i in 0 until releases.length()) {
            val release = releases.optJSONObject(i) ?: continue
            if (release.optBoolean("draft") || release.optBoolean("prerelease")) continue
            val version = parseVersion(release.optString("tag_name", ""))
            if (version.isEmpty()) continue
            if (compareVersions(version, currentVersion) <= 0) continue
            val apk = findApkAsset(release) ?: continue
            if (best == null || compareVersions(version, bestVersion) > 0) {
                best = release to apk
                bestVersion = version
            }
        }
        return best
    }

    /** Utamakan APK yang tidak berlabel "unsigned" — APK unsigned tidak bisa dipasang. */
    private fun findApkAsset(release: JSONObject): JSONObject? {
        val assets = release.optJSONArray("assets") ?: return null
        val apks = (0 until assets.length())
            .mapNotNull { assets.optJSONObject(it) }
            .filter { it.optString("browser_download_url", "").isNotEmpty() }
            .filter { it.optString("name", "").endsWith(".apk", ignoreCase = true) }
        if (apks.isEmpty()) return null
        return apks.firstOrNull { !it.optString("name").contains("unsigned", ignoreCase = true) }
            ?: apks.first()
    }

    private fun compareVersions(a: List<Int>, b: List<Int>): Int {
        val maxLen = maxOf(a.size, b.size)
        for (i in 0 until maxLen) {
            val va = a.getOrElse(i) { 0 }
            val vb = b.getOrElse(i) { 0 }
            if (va != vb) return va.compareTo(vb)
        }
        return 0
    }

    suspend fun downloadApk(
        context: Context,
        url: String,
        fileName: String,
        onProgress: ((progress: Float) -> Unit)? = null
    ): String {
        return withContext(Dispatchers.IO) {
            val downloadDir = File(context.filesDir, "downloads")
            if (downloadDir.exists()) {
                downloadDir.listFiles()?.forEach { it.delete() }
            } else {
                downloadDir.mkdirs()
            }

            val safeName = if (fileName.endsWith(".apk", ignoreCase = true)) fileName else "$fileName.apk"
            val savePath = File(downloadDir, safeName)
            val request = Request.Builder().url(url).build()
            val response = client.newCall(request).execute()
            if (!response.isSuccessful) throw Exception("HTTP ${response.code}")

            val body = response.body ?: throw Exception("Empty response")
            val contentLength = body.contentLength()
            var bytesRead = 0L

            body.byteStream().use { input ->
                savePath.outputStream().use { output ->
                    val buffer = ByteArray(8192)
                    var read: Int
                    while (input.read(buffer).also { read = it } != -1) {
                        output.write(buffer, 0, read)
                        bytesRead += read
                        if (contentLength > 0) {
                            onProgress?.invoke(bytesRead.toFloat() / contentLength)
                        }
                    }
                }
            }

            savePath.absolutePath
        }
    }

    fun installApk(context: Context, filePath: String): String {
        return try {
            val file = File(filePath)
            if (!file.exists()) return context.getString(R.string.update_apk_not_found)

            val uri = androidx.core.content.FileProvider.getUriForFile(
                context, "${context.packageName}.fileprovider", file
            )
            val intent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            context.startActivity(intent)
            context.getString(R.string.update_install_starting)
        } catch (e: Exception) {
            context.getString(R.string.update_install_failed, e.message ?: "")
        }
    }
}
