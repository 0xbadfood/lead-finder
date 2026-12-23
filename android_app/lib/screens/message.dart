// Send message: pick one of the team's messages, then WhatsApp Business opens with it typed in.
import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../theme.dart';
import '../ui.dart';
import '../wa.dart';
import 'businesses.dart';

class MessageScreen extends StatefulWidget {
  final Lead lead;
  const MessageScreen({super.key, required this.lead});
  @override
  State<MessageScreen> createState() => _MessageScreenState();
}

class _MessageScreenState extends State<MessageScreen> {
  List<Map<String, dynamic>>? list;
  int? picked;
  bool busy = false;
  String error = '';

  @override
  void initState() {
    super.initState();
    Api.get('/api/app/templates?kind=message').then((j) {
      if (mounted) setState(() => list = [for (final t in j['templates']) Map<String, dynamic>.from(t)]);
    }).catchError((e) { if (mounted) setState(() => error = '$e'); });
  }

  String preview(String body) => body.replaceAll('{business}', widget.lead.name).replaceAll('{city}', widget.lead.city);

  Future<void> open() async {
    setState(() { busy = true; error = ''; });
    try {
      final j = await Api.post('/api/app/leads/${widget.lead.id}/message', {'template': picked});
      await WA.text(j['number'] as String, j['text'] as String);
      if (mounted) Navigator.of(context).pop();
    } catch (e) {
      if (mounted) setState(() => error = '$e');
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Scaffold(
      body: SafeArea(
        child: Column(children: [
          const TopBar('Send message'),
          Expanded(child: ListView(padding: const EdgeInsets.fromLTRB(20, 8, 20, 20), children: [
            const ScriptTitle('Pick a', 'message.', size: 30),
            const SizedBox(height: 6),
            Text('For ${widget.lead.name}', style: ts(15, c: p.muted)),
            const SizedBox(height: 18),
            if (list == null && error.isEmpty) const Center(child: Padding(padding: EdgeInsets.all(30), child: CircularProgressIndicator())),
            if (list != null && list!.isEmpty) Text('No messages yet. An admin adds them on lead.adtwist.ai → Templates.', style: ts(15, c: p.muted)),
            for (final t in list ?? <Map<String, dynamic>>[]) Padding(
              padding: const EdgeInsets.only(bottom: 10),
              child: Panel(
                selected: picked == t['id'],
                onTap: () => setState(() => picked = t['id'] as int),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(t['title'] as String, style: ts(16, w: FontWeight.w600, c: p.text)),
                  const SizedBox(height: 6),
                  Text(preview(t['body'] as String), style: ts(14.5, c: p.muted, h: 1.35), maxLines: picked == t['id'] ? 30 : 4, overflow: TextOverflow.ellipsis),
                ]),
              ),
            ),
            if (error.isNotEmpty) Text(error, style: ts(15, c: Colors.redAccent)),
          ])),
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 4, 20, 16),
            child: PrimaryButton(busy ? 'Opening…' : 'Open in WhatsApp Business',
                mark: (fg, bg, s) => WhatsAppMark(size: s, color: fg, cut: bg), onTap: picked == null || busy ? null : open),
          ),
        ]),
      ),
    );
  }
}
