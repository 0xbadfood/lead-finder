// The business's Instagram, to judge how big it is: followers, posts, the latest posts.
import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../theme.dart';
import '../ui.dart';
import '../wa.dart';
import 'businesses.dart';

class InstagramScreen extends StatefulWidget {
  final Lead lead;
  const InstagramScreen({super.key, required this.lead});
  @override
  State<InstagramScreen> createState() => _InstagramScreenState();
}

class _InstagramScreenState extends State<InstagramScreen> {
  Map<String, dynamic>? j;
  String error = '';

  @override
  void initState() {
    super.initState();
    Api.get('/api/app/leads/${widget.lead.id}/instagram').then((v) { if (mounted) setState(() => j = Map<String, dynamic>.from(v)); })
        .catchError((e) { if (mounted) setState(() => error = '$e'); });
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    final prof = j?['profile'] as Map?;
    String n(dynamic v) => v == null ? '–' : short((v as num).toInt());
    Widget stat(String label, dynamic v) => Expanded(child: Column(children: [
          Text(n(v), style: ts(22, w: FontWeight.w700, c: p.text)),
          Text(label, style: ts(13, c: p.muted)),
        ]));
    return Scaffold(
      body: SafeArea(
        child: ListView(padding: const EdgeInsets.only(bottom: 24), children: [
          TopBar('@${widget.lead.handle}'),
          if (j == null && error.isEmpty) const Padding(padding: EdgeInsets.all(40), child: Center(child: CircularProgressIndicator())),
          if (error.isNotEmpty) Padding(padding: const EdgeInsets.all(20), child: Text(error, style: ts(15, c: Colors.redAccent))),
          if (j != null && prof == null) Padding(padding: const EdgeInsets.all(20), child: Text(
              (j!['note'] as String?) ?? (j!['unavailable'] == true
                  ? 'Instagram doesn\'t share this account with us: it\'s personal or private, or the handle is wrong.'
                  : 'Nothing to show yet.'), style: ts(15, c: p.muted))),
          if (prof != null) ...[
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 8, 20, 0),
              child: Row(children: [
                ClipOval(child: SizedBox(width: 68, height: 68, child: (prof['picture'] as String?) == null ? ColoredBox(color: p.surface2)
                    : Image.network(prof['picture'] as String, fit: BoxFit.cover, errorBuilder: (c, e, s) => ColoredBox(color: p.surface2)))),
                const SizedBox(width: 16),
                Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text((prof['name'] as String?)?.isNotEmpty == true ? prof['name'] as String : widget.lead.name,
                      style: ts(18, w: FontWeight.w600, c: p.text)),
                  GestureDetector(onTap: () => WA.open('https://www.instagram.com/${prof['username']}/'),
                      child: Text('@${prof['username']}', style: ts(14.5, c: p.accentText))),
                ])),
              ]),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 18, 20, 6),
              child: Panel(padding: const EdgeInsets.symmetric(vertical: 14), child: Row(children: [
                stat('posts', prof['media_count']), stat('followers', prof['followers']), stat('following', prof['following'])])),
            ),
            if ((prof['bio'] as String? ?? '').isNotEmpty)
              Padding(padding: const EdgeInsets.fromLTRB(22, 10, 22, 4), child: Text(prof['bio'] as String, style: ts(14.5, c: p.text, h: 1.35))),
            const SectionHead('Latest posts'),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 16),
              child: GridView.count(crossAxisCount: 3, shrinkWrap: true, physics: const NeverScrollableScrollPhysics(),
                  mainAxisSpacing: 4, crossAxisSpacing: 4, children: [
                for (final m in (prof['posts'] as List? ?? []))
                  GestureDetector(
                    onTap: m['link'] == null ? null : () => WA.open(m['link'] as String),
                    child: ClipRRect(borderRadius: BorderRadius.circular(8), child: Stack(fit: StackFit.expand, children: [
                      m['image'] == null ? ColoredBox(color: p.surface2)
                          : Image.network(m['image'] as String, fit: BoxFit.cover, errorBuilder: (c, e, s) => ColoredBox(color: p.surface2)),
                      Positioned(left: 6, bottom: 4, child: Text(
                          '♥ ${n(m['likes'])}', style: ts(12, w: FontWeight.w600, c: Colors.white).copyWith(shadows: const [Shadow(blurRadius: 4)]))),
                    ])),
                  ),
              ]),
            ),
          ],
        ]),
      ),
    );
  }
}
