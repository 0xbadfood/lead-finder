// The adtwist app's look (copied from adtwist-app lib/theme.dart, 2026-12-23): dark plum with lavender, a light twin,
// DM Sans for everything and one italic Instrument Serif word per title ("Pick a *story.*").
import 'package:material_ui/material_ui.dart';

class Pal {
  final bool dark;
  const Pal(this.dark);
  static Pal of(BuildContext c) => Pal(Theme.of(c).brightness == Brightness.dark);

  Color get bg => dark ? const Color(0xFF0D0C12) : const Color(0xFFF7F6FB);
  Color get surface => dark ? const Color(0xFF1A1921) : Colors.white;
  Color get surface2 => dark ? const Color(0xFF25232E) : const Color(0xFFF0EDF7);
  Color get line => dark ? const Color(0xFF2F2D39) : const Color(0xFFE4E0ED);
  Color get text => dark ? Colors.white : const Color(0xFF15131C);
  Color get muted => dark ? const Color(0xFFA6A3B3) : const Color(0xFF6B6879);
  Color get accent => dark ? const Color(0xFFC6B4FF) : const Color(0xFF6A3FC6);
  Color get onAccent => dark ? const Color(0xFF17112B) : Colors.white;
  Color get accentSoft => dark ? const Color(0xFF2B2440) : const Color(0xFFEDE6FF);
  Color get accentText => dark ? const Color(0xFFC6B4FF) : const Color(0xFF5B32B5);
  Color get good => const Color(0xFF5BD6A0);
  Color get wait => const Color(0xFFF5C451);
}

TextStyle ts(double size, {FontWeight w = FontWeight.w400, Color? c, double? h, double ls = 0}) => TextStyle(
      fontFamily: 'DMSans',
      fontSize: size,
      fontWeight: w,
      fontVariations: [FontVariation('wght', w.value.toDouble())],
      color: c,
      height: h,
      letterSpacing: ls,
    );

TextStyle script(double size, Color c) =>
    TextStyle(fontFamily: 'InstrumentSerif', fontStyle: FontStyle.italic, fontSize: size, color: c, height: 1.0);

ThemeData buildTheme(bool dark) {
  final p = Pal(dark);
  final b = dark ? Brightness.dark : Brightness.light;
  return ThemeData(
    useMaterial3: true,
    brightness: b,
    fontFamily: 'DMSans',
    scaffoldBackgroundColor: p.bg,
    colorScheme: ColorScheme.fromSeed(
      seedColor: const Color(0xFF6A3FC6),
      brightness: b,
      primary: p.accent,
      onPrimary: p.onAccent,
      surface: p.bg,
    ),
    splashFactory: InkRipple.splashFactory,
    dividerColor: p.line,
    bottomSheetTheme: BottomSheetThemeData(backgroundColor: p.surface, surfaceTintColor: Colors.transparent),
    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: p.surface2,
      contentTextStyle: ts(15, c: p.text),
    ),
  );
}

/// "Pick a *story.*" - plain words, then one italic script word.
class ScriptTitle extends StatelessWidget {
  final String lead;
  final String word;
  final String tail;
  final double size;
  final Color? color;
  final TextAlign align;
  const ScriptTitle(this.lead, this.word,
      {super.key, this.tail = '', this.size = 40, this.color, this.align = TextAlign.start});

  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    final plain = ts(size, w: FontWeight.w700, c: color ?? p.text, ls: -size * 0.035, h: 1.08);
    return Text.rich(
      TextSpan(children: [
        if (lead.isNotEmpty) TextSpan(text: '$lead ', style: plain),
        TextSpan(text: word, style: script(size * 1.15, p.accent)),
        if (tail.isNotEmpty) TextSpan(text: tail, style: plain),
      ]),
      textAlign: align,
    );
  }
}
