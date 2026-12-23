package com.toystech.adtwist_leads

import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import androidx.core.content.FileProvider
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

// WhatsApp Business only (user, 2026-12-23): every chat opens in WhatsApp Business (com.whatsapp.w4b), never the
// ordinary WhatsApp. The person presses Send there.
// - text: the chat with the message typed in;
// - video: the campaign video (downloaded once, kept in the cache) attached, the message as its caption, the chat
//   opened by number (the "jid" hand-off, tested 2026-12-23); if WhatsApp Business won't take the number, it opens
//   with the same video and caption and asks which chat;
// - open: a web link (the app's update page, a post on Instagram).
class MainActivity : FlutterActivity() {
    private val business = "com.whatsapp.w4b"

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "adtwist/whatsapp").setMethodCallHandler { call, result ->
            try {
                when (call.method) {
                    "hasBusiness" -> result.success(installed(business))
                    "text" -> {
                        needBusiness()
                        val n = call.argument<String>("number") ?: ""
                        val t = URLEncoder.encode(call.argument<String>("text") ?: "", "UTF-8").replace("+", "%20")
                        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://api.whatsapp.com/send?phone=$n&text=$t")).setPackage(business))
                        result.success("direct")
                    }
                    "video" -> {
                        needBusiness()
                        val n = call.argument<String>("number") ?: ""
                        val t = call.argument<String>("text") ?: ""
                        val url = call.argument<String>("video") ?: ""
                        Thread {
                            try {
                                val f = download(url)
                                runOnUiThread {
                                    try { result.success(shareVideo(f, n, t)) } catch (e: Exception) { result.error("video", e.message ?: "failed", null) }
                                }
                            } catch (e: Exception) {
                                runOnUiThread { result.error("video", e.message ?: "The video didn't download.", null) }
                            }
                        }.start()
                    }
                    "open" -> {
                        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(call.argument<String>("url") ?: "")))
                        result.success(null)
                    }
                    else -> result.notImplemented()
                }
            } catch (e: Exception) {
                result.error(call.method, e.message ?: "failed", null)
            }
        }
    }

    private fun installed(pkg: String): Boolean = try {
        packageManager.getPackageInfo(pkg, 0); true
    } catch (e: PackageManager.NameNotFoundException) { false }

    private fun needBusiness() {
        if (!installed(business)) throw Exception("WhatsApp Business isn't on this phone. Install it and sign in with your work number.")
    }

    private fun download(url: String): File {
        if (!url.startsWith("https://")) throw Exception("This ad has no video to attach.")
        val dir = File(cacheDir, "videos").apply { mkdirs() }
        val file = File(dir, "ad-" + url.hashCode().toUInt().toString(16) + ".mp4")
        if (file.length() > 100_000) return file
        var link = url
        repeat(5) {
            val c = URL(link).openConnection() as HttpURLConnection
            c.instanceFollowRedirects = false
            c.setRequestProperty("User-Agent", "adtwist-leads")
            c.connectTimeout = 20000; c.readTimeout = 90000
            when (c.responseCode) {
                in 300..399 -> { link = URL(URL(link), c.getHeaderField("Location")).toString(); c.disconnect() }
                200 -> {
                    val part = File(dir, file.name + ".part")
                    c.inputStream.use { i -> part.outputStream().use { o -> i.copyTo(o) } }
                    part.renameTo(file); return file
                }
                else -> throw Exception("The video didn't download (" + c.responseCode + "). Try again.")
            }
        }
        throw Exception("The video didn't download. Try again.")
    }

    private fun shareVideo(file: File, number: String, text: String): String {
        val uri = FileProvider.getUriForFile(this, "$packageName.files", file)
        grantUriPermission(business, uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
        val send = Intent(Intent.ACTION_SEND).apply {
            type = "video/mp4"
            putExtra(Intent.EXTRA_STREAM, uri)
            putExtra(Intent.EXTRA_TEXT, text)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            setPackage(business)
        }
        try {
            startActivity(Intent(send).putExtra("jid", "$number@s.whatsapp.net"))
            return "direct"
        } catch (e: Exception) {
            startActivity(send)               // WhatsApp Business asks which chat
            return "picker"
        }
    }
}
