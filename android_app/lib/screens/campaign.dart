// Send campaign, one page per choice: the message, the video, the discount, then a last look and Send. A message without
// a discount (user, 2026-12-24: be aspirational, not a discount) skips the discount page and makes no code.
// Send asks lead.adtwist.ai for this business's own code at that discount (adtwist checks the ad is still allowed),
// then WhatsApp Business opens the chat with the message; coming back to the app sends the video into it.
import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../theme.dart';
import '../ui.dart';
import '../wa.dart';
import 'businesses.dart';

const offers = [10, 20, 30, 40, 50];

class CampaignScreen extends StatefulWidget {
  final Lead lead;
  const CampaignScreen({super.key, required this.lead});
  @override
  State<CampaignScreen> createState() => _CampaignScreenState();
}

class _CampaignScreenState extends State<CampaignScreen> {
  int step = 0;                                   // 0 message, 1 video, 2 discount, 3 review
  List<Map<String, dynamic>>? messages, videos;
  Map<String, dynamic>? message, video;
  int? percent;
  bool busy = false;
  String error = '', status = '';
  bool get offer => message?['offer'] != false;          // an older server sends no flag: every message had an offer

  @override
  void initState() {
    super.initState();
    Api.get('/api/app/templates?kind=campaign').then((j) {
      if (mounted) setState(() => messages = [for (final t in j['templates']) Map<String, dynamic>.from(t)]);
    }).catchError((e) { if (mounted) setState(() => error = '$e'); });
    Api.get('/api/app/leads/${widget.lead.id}/videos').then((j) {
      if (mounted) setState(() => videos = [for (final t in j['videos']) Map<String, dynamic>.from(t)]);
    }).catchError((e) { if (mounted) setState(() => error = '$e'); });
  }

  String preview() {
    var t = (message?['body'] as String?) ?? '';
    final slug = video?['slug'] as String? ?? '';
    return t.replaceAll('{business}', widget.lead.name).replaceAll('{city}', widget.lead.city)
        .replaceAll('{link}', 'https://adtwist.ai/watch/$slug').replaceAll('{title}', video?['title'] as String? ?? '')
        .replaceAll('{percent}', '${percent ?? ''}').replaceAll('{code}', 'ADT-••••-••••').replaceAll('{until}', '(14 days)');
  }

  Future<void> send() async {
    setState(() { busy = true; error = ''; status = offer ? 'Getting the code…' : 'Checking the ad…'; });
    try {
      final j = await Api.post('/api/app/leads/${widget.lead.id}/campaign',
          {'template': message!['id'], 'video': video!['slug'], 'percent': offer ? percent : 0});
      if (mounted) setState(() => status = 'Getting the video ready…');
      final how = await WA.video(j['number'] as String, j['text'] as String, j['video'] as String);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(duration: const Duration(seconds: 8), content: Text(how == 'twostep'
          ? 'Press Send on the message, then come back here: the video opens in the same chat, press Send again.'
          : 'Press Send in WhatsApp Business.')));
      if (how != 'twostep') Navigator.of(context).pop();     // stay: coming back here hands the video over
    } catch (e) {
      if (mounted) setState(() { error = '$e'; status = ''; });
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    final titles = [('Pick a', 'message.'), ('Pick a', 'video.'), ('Pick the', 'offer.'), ('Ready to', 'send?')];
    final (lead, word) = titles[step];
    Widget body;
    VoidCallback? next;
    String nextLabel = 'Next';
    switch (step) {
      case 0:
        body = _list(messages, (t) => Panel(
              selected: message?['id'] == t['id'],
              onTap: () => setState(() => message = t),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(t['title'] as String, style: ts(16, w: FontWeight.w600, c: p.text)),
                const SizedBox(height: 6),
                Text(t['body'] as String, style: ts(14, c: p.muted, h: 1.35), maxLines: message?['id'] == t['id'] ? 30 : 4,
                    overflow: TextOverflow.ellipsis),
              ])), 'No campaign messages yet. An admin adds them on lead.adtwist.ai → Templates.');
        next = message == null ? null : () => setState(() => step = 1);
      case 1:
        body = _list(videos, (v) {
          final had = v['had'] == true;
          return Opacity(opacity: had ? .45 : 1, child: Panel(
            selected: video?['slug'] == v['slug'],
            onTap: had ? null : () => setState(() => video = v),
            padding: const EdgeInsets.all(12),
            child: Row(children: [
              ClipRRect(borderRadius: BorderRadius.circular(12), child: SizedBox(width: 64, height: 112,
                  child: Image.network(v['poster'] as String, fit: BoxFit.cover, errorBuilder: (c, e, s) => ColoredBox(color: p.surface2)))),
              const SizedBox(width: 14),
              Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(v['title'] as String, style: ts(16, w: FontWeight.w600, c: p.text)),
                const SizedBox(height: 4),
                Meta([v['business'] as String, '${(v['seconds'] as num).round()} s', v['lang'] as String], size: 13.5),
                const SizedBox(height: 6),
                Text(had ? 'Already sent to this business' : v['own'] == true ? 'Made for this kind of business' : 'For ${v['category']}',
                    style: ts(13.5, w: FontWeight.w600, c: had ? p.muted : v['own'] == true ? p.good : p.muted)),
                if (v['player'] is String && (v['player'] as String).isNotEmpty)
                  TextButton.icon(onPressed: () => WA.open(v['player'] as String), icon: const Icon(Icons.play_circle_outline_rounded, size: 18),
                      label: const Text('Watch'), style: TextButton.styleFrom(padding: EdgeInsets.zero, foregroundColor: p.accentText)),
              ])),
            ]),
          ));
        }, 'No campaign ads are allowed right now. Ask an admin.');
        next = video == null ? null : () => setState(() => step = offer ? 2 : 3);
      case 2:
        body = Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('The discount on ${widget.lead.name}\'s own code. The message says the same number.', style: ts(15, c: p.muted)),
          const SizedBox(height: 22),
          for (final o in offers) Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: Panel(
              selected: percent == o,
              onTap: () => setState(() => percent = o),
              padding: const EdgeInsets.symmetric(horizontal: 22, vertical: 16),
              child: Row(children: [
                Text('$o%', style: ts(26, w: FontWeight.w700, c: percent == o ? p.accentText : p.text)),
                const SizedBox(width: 12),
                Text('off on adtwist.ai', style: ts(15, c: p.muted)),
              ]),
            ),
          ),
        ]);
        next = percent == null ? null : () => setState(() => step = 3);
      default:
        body = Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            ClipRRect(borderRadius: BorderRadius.circular(12), child: SizedBox(width: 72, height: 128,
                child: Image.network(video!['poster'] as String, fit: BoxFit.cover, errorBuilder: (c, e, s) => ColoredBox(color: p.surface2)))),
            const SizedBox(width: 14),
            Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(widget.lead.name, style: ts(17, w: FontWeight.w600, c: p.text)),
              const SizedBox(height: 4),
              Text('${video!['title']}  ·  ${offer ? '$percent% off' : 'No discount'}', style: ts(14.5, c: p.muted)),
              const SizedBox(height: 4),
              Text(message!['title'] as String, style: ts(14.5, c: p.muted)),
            ])),
          ]),
          const SizedBox(height: 18),
          Panel(child: Text(preview(), style: ts(14.5, c: p.text, h: 1.4))),
          const SizedBox(height: 10),
          Text(offer ? 'The real code is made when you press Send. The video goes with the message as its caption.'
              : 'The video goes with the message as its caption.', style: ts(13.5, c: p.muted)),
        ]);
        next = busy ? null : send;
        nextLabel = busy ? status : 'Send in WhatsApp Business';
    }
    return PopScope(
      canPop: step == 0,
      onPopInvokedWithResult: (did, _) { if (!did && !busy) setState(() { step = (step == 3 && !offer) ? 1 : step - 1; error = ''; }); },
      child: Scaffold(
        body: SafeArea(
          child: Column(children: [
            TopBar('Send campaign · ${offer ? step + 1 : (step == 3 ? 3 : step + 1)} of ${offer ? 4 : 3}'),
            Expanded(child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 20), children: [
              ScriptTitle(lead, word, size: 30),
              const SizedBox(height: 18),
              body,
              if (error.isNotEmpty) Padding(padding: const EdgeInsets.only(top: 14), child: Text(error, style: ts(15, c: Colors.redAccent))),
            ])),
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 4, 20, 16),
              child: PrimaryButton(nextLabel, onTap: next,
                  mark: step == 3 ? (fg, bg, s) => WhatsAppMark(size: s, color: fg, cut: bg) : null),
            ),
          ]),
        ),
      ),
    );
  }

  Widget _list(List<Map<String, dynamic>>? items, Widget Function(Map<String, dynamic>) row, String empty) {
    if (items == null) return error.isEmpty ? const Padding(padding: EdgeInsets.all(30), child: Center(child: CircularProgressIndicator())) : const SizedBox();
    if (items.isEmpty) return Text(empty, style: ts(15, c: Pal.of(context).muted));
    return Column(children: [for (final t in items) Padding(padding: const EdgeInsets.only(bottom: 10), child: row(t))]);
  }
}
