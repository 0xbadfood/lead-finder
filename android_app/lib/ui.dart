// Building blocks copied from the adtwist app (adtwist-app lib/widgets.dart, 2026-12-23), so the interns' app looks
// and feels the same: stadium buttons, hairline panels, pills, the round back button.
import 'package:material_ui/material_ui.dart';

import 'theme.dart';

Future<T?> go<T>(BuildContext c, Widget page) => Navigator.of(c).push<T>(MaterialPageRoute(builder: (_) => page));

double buttonHeight(BuildContext context) => 52;

class Logo extends StatelessWidget {
  final double size;
  final Color? color;
  const Logo({super.key, this.size = 30, this.color});
  @override
  Widget build(BuildContext context) => Row(mainAxisSize: MainAxisSize.min, children: [
        Image.asset('assets/brand/logo.png', height: size, errorBuilder: (c, e, s) => const SizedBox()),
        SizedBox(width: size * .3),
        Text('adtwist', style: ts(size * 1.02, w: FontWeight.w700, c: color ?? Pal.of(context).text, ls: -1)),
      ]);
}


class PrimaryButton extends StatelessWidget {
  final String label;
  final IconData? icon;
  final VoidCallback? onTap;
  final bool soft;
  final double scale; // 1 = the standard size
  final Widget Function(Color fg, Color bg, double size)? mark; // a drawn mark in place of the icon
  const PrimaryButton(this.label, {super.key, this.icon, this.onTap, this.soft = false, this.scale = 1, this.mark, this.textScale = 1});
  final double textScale; // the label and icon alone, on top of scale
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    final bg = soft ? p.accentSoft : p.accent;
    final fg = soft ? p.accentText : p.onAccent;
    return SizedBox(
      height: buttonHeight(context) * scale,
      width: double.infinity,
      child: Material(
        color: onTap == null ? bg.withValues(alpha: .45) : bg,
        shape: const StadiumBorder(),
        child: InkWell(
          customBorder: const StadiumBorder(),
          onTap: onTap,
          child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
            if (mark != null) ...[mark!(fg, bg, 22 * scale * textScale), SizedBox(width: 10 * scale)]
            else if (icon != null) ...[Icon(icon, color: fg, size: 22 * scale * textScale), SizedBox(width: 10 * scale)],
            Flexible(
                child: Text(label,
                    overflow: TextOverflow.ellipsis, style: ts(18 * scale * textScale, w: FontWeight.w600, c: fg))),
          ]),
        ),
      ),
    );
  }
}

class GhostButton extends StatelessWidget {
  final String label;
  final IconData? icon;
  final VoidCallback? onTap;
  final double scale; // 1 = the standard size
  final Widget? leading; // a drawn mark in place of the icon
  const GhostButton(this.label, {super.key, this.icon, this.onTap, this.scale = 1, this.leading, this.textScale = 1});
  final double textScale; // the label alone, on top of scale
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return SizedBox(
      height: buttonHeight(context) * scale,
      width: double.infinity,
      child: Material(
        color: p.surface,
        shape: StadiumBorder(side: BorderSide(color: p.line)),
        child: InkWell(
          customBorder: const StadiumBorder(),
          onTap: onTap,
          child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
            if (leading != null) ...[leading!, SizedBox(width: 12 * scale)]
            else if (icon != null) ...[Icon(icon, color: p.text, size: 22 * scale), SizedBox(width: 10 * scale)],
            Text(label, style: ts(17 * scale * textScale, w: FontWeight.w600, c: p.text)),
          ]),
        ),
      ),
    );
  }
}


class RoundIcon extends StatelessWidget {
  final IconData icon;
  final VoidCallback? onTap;
  final bool onImage;
  final double size;
  const RoundIcon(this.icon, {super.key, this.onTap, this.onImage = false, this.size = 46});
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Material(
      color: onImage ? Colors.black.withValues(alpha: .35) : p.surface,
      shape: CircleBorder(side: BorderSide(color: onImage ? Colors.white24 : p.line)),
      child: InkWell(
        customBorder: const CircleBorder(),
        onTap: onTap,
        child: SizedBox(width: size, height: size, child: Icon(icon, size: size * .48, color: onImage ? Colors.white : p.text)),
      ),
    );
  }
}


/// Back / title / action bar used on pushed screens.
class TopBar extends StatelessWidget {
  final String title;
  final IconData leading;
  final Widget? trailing;
  final bool onImage;
  const TopBar(this.title, {super.key, this.leading = Icons.arrow_back_rounded, this.trailing, this.onImage = false});
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 8, 20, 8),
      child: Row(children: [
        RoundIcon(leading, onImage: onImage, onTap: () => Navigator.of(context).maybePop()),
        Expanded(
            child: Text(title,
                textAlign: TextAlign.center,
                style: ts(19, w: FontWeight.w600, c: onImage ? Colors.white : p.text))),
        trailing ?? const SizedBox(width: 46),
      ]),
    );
  }
}


class SectionHead extends StatelessWidget {
  final String title;
  final String? action;
  final VoidCallback? onAction;
  const SectionHead(this.title, {super.key, this.action, this.onAction});
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 26, 20, 12),
      child: Row(children: [
        Expanded(child: Text(title, style: ts(19, w: FontWeight.w600, c: p.text, ls: -.4))),
        if (action != null)
          GestureDetector(
            onTap: onAction,
            child: Row(children: [
              Text(action!, style: ts(15, w: FontWeight.w600, c: p.accentText)),
              const SizedBox(width: 4),
              Icon(Icons.arrow_forward_rounded, size: 18, color: p.accentText),
            ]),
          ),
      ]),
    );
  }
}

class Pill extends StatelessWidget {
  final String label;
  final bool selected;
  final VoidCallback? onTap;
  final IconData? icon;
  const Pill(this.label, {super.key, this.selected = false, this.onTap, this.icon});
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Material(
      color: selected ? p.accentSoft : p.surface,
      shape: StadiumBorder(side: BorderSide(color: selected ? p.accent.withValues(alpha: .6) : p.line)),
      child: InkWell(
        customBorder: const StadiumBorder(),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            if (icon != null) ...[Icon(icon, size: 18, color: selected ? p.accentText : p.muted), const SizedBox(width: 6)],
            Text(label, style: ts(15, w: FontWeight.w600, c: selected ? p.accentText : p.muted)),
          ]),
        ),
      ),
    );
  }
}


/// A card with a hairline border on the surface colour.
class Panel extends StatelessWidget {
  final Widget child;
  final EdgeInsets padding;
  final VoidCallback? onTap;
  final bool selected;
  const Panel({super.key, required this.child, this.padding = const EdgeInsets.all(18), this.onTap, this.selected = false});
  @override
  Widget build(BuildContext context) {
    final p = Pal.of(context);
    return Material(
      color: selected ? p.accentSoft : p.surface,
      shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(22),
          side: BorderSide(color: selected ? p.accent : p.line, width: selected ? 1.6 : 1)),
      child: InkWell(
          borderRadius: BorderRadius.circular(22), onTap: onTap, child: Padding(padding: padding, child: child)),
    );
  }
}

class Meta extends StatelessWidget {
  final List<String> parts;
  final Color? color;
  final double size;
  const Meta(this.parts, {super.key, this.color, this.size = 15});
  @override
  Widget build(BuildContext context) =>
      Text(parts.where((x) => x.isNotEmpty).join('  ·  '), style: ts(size, w: FontWeight.w500, c: color ?? Pal.of(context).muted));
}


/// The WhatsApp mark in one colour: a speech bubble with a handset cut out of it.
class WhatsAppMark extends StatelessWidget {
  final double size;
  final Color color, cut;
  const WhatsAppMark({super.key, this.size = 20, required this.color, required this.cut});
  @override
  Widget build(BuildContext context) => CustomPaint(size: Size.square(size), painter: _WhatsAppPainter(color, cut));
}

class _WhatsAppPainter extends CustomPainter {
  final Color color, cut;
  _WhatsAppPainter(this.color, this.cut);
  @override
  void paint(Canvas canvas, Size size) {
    final s = size.width;
    final fill = Paint()..color = color;
    canvas.drawCircle(Offset(s * .52, s * .48), s * .46, fill);
    canvas.drawPath(
        Path()
          ..moveTo(s * .02, s * .98)
          ..lineTo(s * .12, s * .62)
          ..lineTo(s * .40, s * .90)
          ..close(),
        fill);
    final line = Paint()
      ..color = cut
      ..style = PaintingStyle.stroke
      ..strokeCap = StrokeCap.round
      ..strokeWidth = s * .10;
    canvas.drawPath(
        Path()
          ..moveTo(s * .37, s * .31)
          ..quadraticBezierTo(s * .36, s * .64, s * .69, s * .63),
        line);
    final end = Paint()..color = cut;
    canvas.drawCircle(Offset(s * .385, s * .32), s * .085, end);
    canvas.drawCircle(Offset(s * .68, s * .615), s * .085, end);
  }

  @override
  bool shouldRepaint(covariant _WhatsAppPainter old) => old.color != color || old.cut != cut;
}

