import 'package:flutter/material.dart';

class AppTheme {
  static const Color oceanDeep = Color(0xFF0D5F78);
  static const Color oceanPrimary = Color(0xFF0E7490);
  static const Color oceanGreen = Color(0xFF1E8C68);
  static const Color oceanSoft = Color(0xFFE6F6FC);
  static const Color bgLight = Color(0xFFF3F8FB);
  static const Color ink = Color(0xFF06253A);
  static const Color muted = Color(0xFF5D7386);
  static const Color border = Color(0xFFD8E5EE);
  static const Color danger = Color(0xFFD64242);
  static const Color warning = Color(0xFFD97706);
  static const Color success = Color(0xFF1F9D6A);

  static const LinearGradient heroGradient = LinearGradient(
    begin: Alignment.topLeft,
    end: Alignment.bottomRight,
    colors: [oceanDeep, oceanPrimary, oceanGreen],
  );

  static ThemeData get lightTheme {
    final base = ThemeData(
      useMaterial3: true,
      colorScheme: ColorScheme.fromSeed(
        seedColor: oceanPrimary,
        primary: oceanPrimary,
        secondary: oceanGreen,
        surface: Colors.white,
      ),
    );
    return base.copyWith(
      scaffoldBackgroundColor: bgLight,
      appBarTheme: const AppBarTheme(
        backgroundColor: Colors.white,
        foregroundColor: ink,
        elevation: 0,
        scrolledUnderElevation: 0.5,
        centerTitle: false,
      ),
      cardTheme: CardThemeData(
        color: Colors.white,
        elevation: 0,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(20),
          side: const BorderSide(color: border),
        ),
        margin: EdgeInsets.zero,
      ),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: Colors.white,
        contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(14),
          borderSide: const BorderSide(color: border),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(14),
          borderSide: const BorderSide(color: border),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(14),
          borderSide: const BorderSide(color: oceanPrimary, width: 1.6),
        ),
      ),
      elevatedButtonTheme: ElevatedButtonThemeData(
        style: ElevatedButton.styleFrom(
          backgroundColor: oceanPrimary,
          foregroundColor: Colors.white,
          elevation: 0,
          minimumSize: const Size.fromHeight(50),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(14),
          ),
          textStyle: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15),
        ),
      ),
    );
  }
}
