// WhatsApp Business only (user, 2026-12-23): every chat opens in WhatsApp Business, never the ordinary WhatsApp.
// The phone hands the chat over (android MainActivity); the person presses Send there.
import 'package:flutter/services.dart';

const _ch = MethodChannel('adtwist/whatsapp');

class WA {
  static Future<bool> hasBusiness() async => (await _ch.invokeMethod<bool>('hasBusiness')) ?? false;

  /// Opens the chat with this text typed in.
  static Future<void> text(String number, String text) => _ch.invokeMethod('text', {'number': number, 'text': text});

  /// Downloads the video (kept for next time), opens the chat with [text] typed in, and attaches the video in that chat
  /// when the person comes back to the app ("twostep").
  static Future<String> video(String number, String text, String url) async =>
      (await _ch.invokeMethod<String>('video', {'number': number, 'text': text, 'video': url})) ?? '';

  static Future<void> open(String url) => _ch.invokeMethod('open', {'url': url});
}
