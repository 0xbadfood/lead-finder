// The main screen: the businesses assigned to me. Tap one for its three actions.
import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../theme.dart';
import '../ui.dart';
import '../wa.dart';
import 'business.dart';
import 'login.dart';

class Lead {
  final Map<String, dynamic> j;
  Lead(this.j);
  int get id => j['id'] as int;
  String get name => j['name'] as String? ?? '';
  String get city => j['city'] as String? ?? '';
  String get category => j['category'] as String? ?? '';
  String get status => j['status'] as String? ?? '';
  bool get instagram => j['instagram'] == true;
  String get handle => j['handle'] as String? ?? '';
  bool get whatsapp => j['whatsapp'] == true;
  int get campaigns => (j['campaigns'] as num?)?.toInt() ?? 0;
  int? get followers => (j['followers'] as num?)?.toInt();
}

String categoryOf(Lead l) => l.category.trim().isEmpty ? 'Other' : l.category.trim();

Future<List<Lead>> myLeads() async {
  final j = await Api.get('/api/app/leads');
  return [for (final x in j['leads']) Lead(Map<String, dynamic>.from(x))];
}

String short(int n) => n >= 1000000 ? '${(n / 1000000).toStringAsFixed(1)}M' : n >= 10000 ? '${(n / 1000).toStringAsFixed(1)}K' : '$n';

class BusinessesScreen extends StatefulWidget {
  final String category;
  const BusinessesScreen({super.key, required this.category});
  @override
  State<BusinessesScreen> createState() => _BusinessesScreenState();
}

class _BusinessesScreenState extends State<BusinessesScreen> {
  List<Lead>? leads;
  String error = '', find = '';

  @override
  void initState() {
    super.initState();
    load();
  }

  Future<void> load() async {
    try {
      final all = await myLeads();
      if (mounted) setState(() { leads = all.where((l) => categoryOf(l) == widget.category).toList(); error = ''; });
    } on ApiError catch (e) {
      if (mounted) setState(() => error = e.message);
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    final q = find.toLowerCase();
    final shown = (leads ?? []).where((l) => q.isEmpty || '${l.name} ${l.city}'.toLowerCase().contains(q)).toList();
    return Scaffold(
      body: SafeArea(
        child: Column(children: [
          TopBar(widget.category),
          Expanded(
            child: RefreshIndicator(
              onRefresh: load,
              child: ListView(physics: const AlwaysScrollableScrollPhysics(), padding: const EdgeInsets.fromLTRB(20, 4, 20, 24), children: [
                TextField(
                  onChanged: (v) => setState(() => find = v),
                  decoration: InputDecoration(hintText: 'Find a business', prefixIcon: const Icon(Icons.search_rounded), filled: true, fillColor: p.surface,
                      border: OutlineInputBorder(borderRadius: BorderRadius.circular(30), borderSide: BorderSide(color: p.line))),
                ),
                const SizedBox(height: 16),
                if (error.isNotEmpty) Text(error, style: ts(15, c: Colors.redAccent)),
                if (leads == null && error.isEmpty) const Padding(padding: EdgeInsets.all(40), child: Center(child: CircularProgressIndicator())),
                if (leads != null && leads!.isEmpty) Text('No businesses left in this category.', style: ts(16, c: p.muted)),
                for (final l in shown) Padding(
                  padding: const EdgeInsets.only(bottom: 10),
                  child: Panel(
                    onTap: () async { await go(context, BusinessScreen(lead: l)); load(); },
                    padding: const EdgeInsets.fromLTRB(18, 14, 14, 14),
                    child: Row(children: [
                      Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text(l.name, style: ts(17, w: FontWeight.w600, c: p.text), maxLines: 2, overflow: TextOverflow.ellipsis),
                        const SizedBox(height: 4),
                        Meta([l.city, if (l.followers != null) '${short(l.followers!)} followers'], size: 13.5),
                      ])),
                      const SizedBox(width: 8),
                      _StatusDot(l.status, l.campaigns),
                      Icon(Icons.chevron_right_rounded, color: p.muted),
                    ]),
                  ),
                ),
              ]),
            ),
          ),
        ]),
      ),
    );
  }
}

class _StatusDot extends StatelessWidget {
  final String status;
  final int campaigns;
  const _StatusDot(this.status, this.campaigns);
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    final c = status == 'replied' ? p.good : status == 'contacted' ? p.wait : status == 'not interested' ? p.muted : p.accent;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(color: c.withValues(alpha: .16), borderRadius: BorderRadius.circular(20)),
      child: Text(campaigns > 0 ? '$status · ad sent' : status, style: ts(12.5, w: FontWeight.w600, c: c)),
    );
  }
}


/// The landing screen (user, 2026-12-23): one card per category ("Candle business"); tap one for its businesses.
class CategoriesScreen extends StatefulWidget {
  const CategoriesScreen({super.key});
  @override
  State<CategoriesScreen> createState() => _CategoriesScreenState();
}

class _CategoriesScreenState extends State<CategoriesScreen> {
  List<Lead>? leads;
  String error = '', name = '';
  bool update = false;

  @override
  void initState() {
    super.initState();
    load();
    Api.get('/api/app/version').then((v) { if (mounted && ((v['build'] as num?) ?? 0) > appBuild) setState(() => update = true); }).catchError((_) {});
    Api.get('/api/app/me').then((m) { if (mounted) setState(() => name = m['name'] as String? ?? ''); }).catchError((_) {});
  }

  Future<void> load() async {
    try {
      final all = await myLeads();
      if (mounted) setState(() { leads = all; error = ''; });
    } on ApiError catch (e) {
      if (mounted) setState(() => error = e.message);
    }
  }

  Future<void> signOut() async {
    await Api.logout();
    if (!mounted) return;
    Navigator.of(context).pushAndRemoveUntil(MaterialPageRoute(builder: (_) => const LoginScreen()), (_) => false);
  }

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    final groups = <String, List<Lead>>{};
    for (final l in leads ?? <Lead>[]) {
      groups.putIfAbsent(categoryOf(l), () => []).add(l);
    }
    final cats = groups.keys.toList()..sort((a, b) => groups[b]!.length.compareTo(groups[a]!.length));
    return Scaffold(
      body: SafeArea(
        child: RefreshIndicator(
          onRefresh: load,
          child: ListView(physics: const AlwaysScrollableScrollPhysics(), padding: const EdgeInsets.fromLTRB(20, 16, 20, 24), children: [
            Row(children: [
              const Logo(size: 24),
              const Spacer(),
              RoundIcon(Icons.logout_rounded, size: 40, onTap: () => showDialog(context: context, builder: (c) => AlertDialog(
                  title: const Text('Sign out?'),
                  actions: [TextButton(onPressed: () => Navigator.pop(c), child: const Text('Stay')),
                    TextButton(onPressed: () { Navigator.pop(c); signOut(); }, child: const Text('Sign out'))]))),
            ]),
            const SizedBox(height: 24),
            ScriptTitle(name.isEmpty ? 'Pick a' : 'Hi $name, pick a', 'category.', size: 32),
            const SizedBox(height: 16),
            if (update) Padding(padding: const EdgeInsets.only(bottom: 14), child: Panel(
                onTap: () => WA.open('$base/app'), selected: true, padding: const EdgeInsets.all(14),
                child: Row(children: [Icon(Icons.system_update_rounded, color: p.accentText), const SizedBox(width: 12),
                  Expanded(child: Text('A new version of the app is ready. Tap to download it.', style: ts(15, w: FontWeight.w600, c: p.accentText)))]))),
            if (error.isNotEmpty) Text(error, style: ts(15, c: Colors.redAccent)),
            if (leads == null && error.isEmpty) const Padding(padding: EdgeInsets.all(40), child: Center(child: CircularProgressIndicator())),
            if (leads != null && leads!.isEmpty) Text('No businesses are assigned to you yet. Ask an admin to assign some.', style: ts(16, c: p.muted)),
            for (final c in cats) Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Panel(
                onTap: () async { await go(context, BusinessesScreen(category: c)); load(); },
                padding: const EdgeInsets.all(20),
                child: Row(children: [
                  Container(width: 52, height: 52, decoration: BoxDecoration(color: p.accentSoft, shape: BoxShape.circle),
                      child: Icon(Icons.storefront_rounded, color: p.accentText, size: 26)),
                  const SizedBox(width: 16),
                  Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(c, style: ts(19, w: FontWeight.w600, c: p.text)),
                    const SizedBox(height: 3),
                    Text('${groups[c]!.length} ${groups[c]!.length == 1 ? 'business' : 'businesses'}'
                        '${groups[c]!.where((l) => l.campaigns > 0).isEmpty ? '' : ' · ${groups[c]!.where((l) => l.campaigns > 0).length} sent an ad'}',
                        style: ts(14, c: p.muted)),
                  ])),
                  Icon(Icons.chevron_right_rounded, color: p.muted),
                ]),
              ),
            ),
          ]),
        ),
      ),
    );
  }
}
