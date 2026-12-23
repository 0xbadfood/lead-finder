// Talks to the lead box (lead.adtwist.ai): sign-in gives a token, kept on the phone; every call sends it.
import 'dart:convert';

import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

const base = 'https://lead.adtwist.ai';
const appBuild = 2;            // matches pubspec's build number; /api/app/version says when a newer one is up

class ApiError implements Exception {
  final String message;
  final int status;
  ApiError(this.message, [this.status = 0]);
  @override
  String toString() => message;
}

class Api {
  static String? token;
  static void Function()? onSignedOut;           // the app goes back to sign-in

  static Future<void> load() async => token = (await SharedPreferences.getInstance()).getString('token');

  static Future<void> _save(String? t) async {
    token = t;
    final p = await SharedPreferences.getInstance();
    t == null ? await p.remove('token') : await p.setString('token', t);
  }

  static Future<dynamic> _send(String method, String path, [Map<String, dynamic>? body]) async {
    final h = {'Accept': 'application/json', if (token != null) 'Authorization': 'Bearer $token',
      if (body != null) 'Content-Type': 'application/json'};
    final uri = Uri.parse('$base$path');
    http.Response r;
    try {
      r = method == 'GET' ? await http.get(uri, headers: h).timeout(const Duration(seconds: 40))
          : await http.post(uri, headers: h, body: jsonEncode(body ?? {})).timeout(const Duration(seconds: 60));
    } catch (_) {
      throw ApiError('No connection. Check the internet and try again.');
    }
    dynamic j;
    try { j = jsonDecode(utf8.decode(r.bodyBytes)); } catch (_) { j = null; }
    if (r.statusCode == 401 && path != '/api/app/login') {
      await _save(null);
      onSignedOut?.call();
      throw ApiError('Please sign in again.', 401);
    }
    if (r.statusCode >= 400) throw ApiError((j is Map && j['error'] is String) ? j['error'] : 'Something went wrong (${r.statusCode}).', r.statusCode);
    return j;
  }

  static Future<dynamic> get(String path) => _send('GET', path);
  static Future<dynamic> post(String path, [Map<String, dynamic>? body]) => _send('POST', path, body);

  static Future<void> login(String user, String pass) async {
    final j = await post('/api/app/login', {'username': user, 'password': pass});
    await _save(j['token'] as String);
  }

  static Future<void> logout() async {
    try { await post('/api/app/logout'); } catch (_) {}
    await _save(null);
  }
}
