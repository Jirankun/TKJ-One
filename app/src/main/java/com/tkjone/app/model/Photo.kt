package com.tkjone.app.model

import com.tkjone.app.config.AppConfig
import org.json.JSONObject

data class Photo(
    val name: String,
    val url: String,
    val type: String,   // "video" or "photo"
    val date: String,
    val uploader: String = ""
) {
    /** Video ditentukan dari `type` ATAU ekstensi URL — sama seperti isVideo() di web. */
    val isVideo: Boolean
        get() = type.lowercase() == VIDEO_TYPE ||
            VIDEO_EXTENSION.containsMatchIn(url)

    companion object {
        private const val VIDEO_TYPE = "video"
        private const val DEFAULT_NAME = "Tanpa Nama"

        private val WHITESPACE = Regex("\\s+")
        private val VIDEO_EXTENSION = Regex("\\.(mp4|webm|mov|m4v)(\\?|#|$)", RegexOption.IGNORE_CASE)

        /**
         * Normalisasi URL foto persis seperti normUrl() di Web-Ver/tkj1
         * (code/js/gallery/galeri.js, photo.js, story.js):
         *
         *  1. Semua spasi dibuang — URL di JSON kadang mengandung spasi/baris baru
         *     sehingga permintaan gambar gagal.
         *  2. i.ibb.co (tanpa .com) memakai sertifikat TLS milik domain lain, jadi
         *     browser/Coil menolaknya. Arahkan ke i.ibb.co.com yang resmi.
         *  3. Path relatif ("/photo/xxx.jpg") diselesaikan terhadap BASE_URL supaya
         *     tidak pernah diminta sebagai URL tanpa host.
         */
        fun normalizeUrl(raw: String?): String {
            var url = raw.orEmpty().replace(WHITESPACE, "").trim()
            if (url.isEmpty()) return ""

            url = url.replace(
                Regex("^(https?:)?//i\\.ibb\\.co/", RegexOption.IGNORE_CASE),
                "https://i.ibb.co.com/"
            )
            if (url.startsWith("//")) url = "https:$url"
            if (!url.startsWith("http://", ignoreCase = true) &&
                !url.startsWith("https://", ignoreCase = true)
            ) {
                url = AppConfig.BASE_URL + "/" + url.trimStart('/')
            }
            return url
        }

        fun fromJson(json: JSONObject): Photo {
            return Photo(
                name = json.optString("name", "").trim().ifEmpty { DEFAULT_NAME },
                url = normalizeUrl(json.optString("url", "")),
                type = json.optString("type", "").trim().lowercase().ifEmpty { "photo" },
                date = json.optString("date", "").trim(),
                uploader = json.optString("uploader", "").trim()
            )
        }
    }
}
