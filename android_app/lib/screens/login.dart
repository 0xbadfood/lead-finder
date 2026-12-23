import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../theme.dart';
import '../ui.dart';
import 'businesses.dart';

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key});
  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final user = TextEditingController(), pass = TextEditingController();
  bool busy = false;
  String error = '';

  Future<void> signIn() async {
    if (user.text.trim().isEmpty || pass.text.isEmpty) { setState(() => error = 'Type your username and password.'); return; }
    setState(() { busy = true; error = ''; });
    try {
      await Api.login(user.text.trim(), pass.text);
      if (!mounted) return;
      Navigator.of(context).pushReplacement(MaterialPageRoute(builder: (_) => const CategoriesScreen()));
    } on ApiError catch (e) {
      setState(() => error = e.message);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    InputDecoration box(String label) => InputDecoration(labelText: label, filled: true, fillColor: p.surface,
        border: OutlineInputBorder(borderRadius: BorderRadius.circular(16), borderSide: BorderSide(color: p.line)));
    return Scaffold(
      body: SafeArea(
        child: ListView(padding: const EdgeInsets.fromLTRB(24, 48, 24, 24), children: [
          const Align(alignment: Alignment.centerLeft, child: Logo(size: 30)),
          const SizedBox(height: 40),
          const ScriptTitle('Your', 'leads.', size: 42),
          const SizedBox(height: 10),
          Text('Sign in with your Lead Finder username and password.', style: ts(16, c: p.muted)),
          const SizedBox(height: 28),
          TextField(controller: user, autocorrect: false, textInputAction: TextInputAction.next, decoration: box('Username')),
          const SizedBox(height: 14),
          TextField(controller: pass, obscureText: true, onSubmitted: (_) => signIn(), decoration: box('Password')),
          const SizedBox(height: 22),
          if (error.isNotEmpty) Padding(padding: const EdgeInsets.only(bottom: 14), child: Text(error, style: ts(15, c: Colors.redAccent))),
          PrimaryButton(busy ? 'Signing in…' : 'Sign in', onTap: busy ? null : signIn),
        ]),
      ),
    );
  }
}
