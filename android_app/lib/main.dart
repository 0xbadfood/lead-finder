// Adtwist Leads: the interns' app (user, 2026-12-23). Their businesses in a list; for each, three actions:
// send a message, send a campaign ad (message, video, discount), look at its Instagram. Messages go from WhatsApp
// Business on the phone; the person presses Send there. Everything else (finding leads, users, templates, which ads
// may go out) lives on lead.adtwist.ai.
import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'screens/businesses.dart';
import 'screens/login.dart';
import 'theme.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await Api.load();
  runApp(const LeadsApp());
}

final navKey = GlobalKey<NavigatorState>();

class LeadsApp extends StatefulWidget {
  const LeadsApp({super.key});
  @override
  State<LeadsApp> createState() => _LeadsAppState();
}

class _LeadsAppState extends State<LeadsApp> {
  @override
  void initState() {
    super.initState();
    Api.onSignedOut = () => navKey.currentState?.pushAndRemoveUntil(
        MaterialPageRoute(builder: (_) => const LoginScreen()), (_) => false);
  }

  @override
  Widget build(BuildContext context) => MaterialApp(
        navigatorKey: navKey,
        title: 'Adtwist Leads',
        debugShowCheckedModeBanner: false,
        theme: buildTheme(false),
        darkTheme: buildTheme(true),
        themeMode: ThemeMode.dark,
        home: Api.token == null ? const LoginScreen() : const BusinessesScreen(),
      );
}
