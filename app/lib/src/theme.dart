import 'package:material_ui/material_ui.dart';

/// Colours and font from docs/design/README.md.
class Palette {
  Palette._();
  static const ink = Color(0xFF12263F);
  static const background = Color(0xFFE6EBF1);
  static const orderCard = Color(0xFFFFB81C);
  static const danger = Color(0xFFB3202F);
  static const good = Color(0xFF0A6B4C);
  static const muted = Color(0xFF465770);
  static const line = Color(0xFFC3CDD9);
  static const white = Color(0xFFFFFFFF);
}

ThemeData buildTheme() {
  final base = ThemeData(
    useMaterial3: true,
    fontFamily: 'AnekBangla',
    colorScheme: ColorScheme.fromSeed(seedColor: Palette.ink, primary: Palette.ink, surface: Palette.background),
    scaffoldBackgroundColor: Palette.background,
  );
  return base.copyWith(
    textTheme: base.textTheme.apply(bodyColor: Palette.ink, displayColor: Palette.ink),
    appBarTheme: const AppBarTheme(backgroundColor: Palette.background, foregroundColor: Palette.ink, elevation: 0, scrolledUnderElevation: 0),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: Palette.ink,
        foregroundColor: Palette.white,
        minimumSize: const Size.fromHeight(56),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
        textStyle: const TextStyle(fontSize: 19, fontWeight: FontWeight.w600),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: Palette.ink,
        minimumSize: const Size.fromHeight(56),
        side: const BorderSide(color: Palette.ink, width: 2),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
        textStyle: const TextStyle(fontSize: 19, fontWeight: FontWeight.w600),
      ),
    ),
  );
}
