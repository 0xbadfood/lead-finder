// One business: three actions. Send message, Send campaign, Instagram (when it has an account).
import 'package:material_ui/material_ui.dart';

import '../theme.dart';
import '../ui.dart';
import '../wa.dart';
import 'businesses.dart';
import 'campaign.dart';
import 'instagram.dart';
import 'message.dart';

class BusinessScreen extends StatefulWidget {
  final Lead lead;
  const BusinessScreen({super.key, required this.lead});
  @override
  State<BusinessScreen> createState() => _BusinessScreenState();
}

class _BusinessScreenState extends State<BusinessScreen> {
  bool? business;

  @override
  void initState() {
    super.initState();
    WA.hasBusiness().then((b) { if (mounted) setState(() => business = b); });
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    final l = widget.lead;
    final canSend = l.whatsapp && business == true;
    Widget action(IconData? icon, Widget? mark, String title, String line, VoidCallback? onTap) => Padding(
          padding: const EdgeInsets.only(bottom: 12),
          child: Opacity(
            opacity: onTap == null ? .45 : 1,
            child: Panel(
              onTap: onTap,
              padding: const EdgeInsets.all(20),
              child: Row(children: [
                Container(width: 52, height: 52, decoration: BoxDecoration(color: p.accentSoft, shape: BoxShape.circle),
                    child: Center(child: mark ?? Icon(icon, color: p.accentText, size: 26))),
                const SizedBox(width: 16),
                Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(title, style: ts(18, w: FontWeight.w600, c: p.text)),
                  const SizedBox(height: 3),
                  Text(line, style: ts(14, c: p.muted)),
                ])),
                Icon(Icons.chevron_right_rounded, color: p.muted),
              ]),
            ),
          ),
        );
    return Scaffold(
      body: SafeArea(
        child: ListView(padding: const EdgeInsets.only(bottom: 24), children: [
          const TopBar(''),
          Padding(
            padding: const EdgeInsets.fromLTRB(22, 8, 22, 22),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(l.name, style: ts(28, w: FontWeight.w700, c: p.text, ls: -.8, h: 1.1)),
              const SizedBox(height: 8),
              Meta([l.category, l.city, l.status, if (l.campaigns > 0) 'ad sent'], size: 14.5),
            ]),
          ),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 20),
            child: Column(children: [
              if (business == false) Padding(padding: const EdgeInsets.only(bottom: 12), child: Text(
                  'WhatsApp Business isn\'t on this phone. Install it and sign in with your work number to send.',
                  style: ts(15, c: Colors.redAccent))),
              if (!l.whatsapp) Padding(padding: const EdgeInsets.only(bottom: 12), child: Text(
                  'This business has no number that works on WhatsApp.', style: ts(15, c: p.muted))),
              action(null, WhatsAppMark(size: 26, color: p.accentText, cut: p.accentSoft), 'Send message',
                  'A message from the team\'s list, in WhatsApp Business',
                  canSend ? () => go(context, MessageScreen(lead: l)) : null),
              action(Icons.campaign_rounded, null, 'Send campaign', 'An ad with this business\'s own discount code',
                  canSend ? () async { await go(context, CampaignScreen(lead: l)); } : null),
              action(Icons.photo_camera_outlined, null, 'Instagram',
                  l.instagram ? '@${l.handle}: how big is this business?' : 'No Instagram account found',
                  l.instagram ? () => go(context, InstagramScreen(lead: l)) : null),
            ]),
          ),
        ]),
      ),
    );
  }
}
