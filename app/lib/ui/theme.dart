import 'package:material_ui/material_ui.dart';

import 'icons.dart';

/// UI 최종안(길동무 + 노선도) 색. 밝은 화면만 있다 (다크 테마는 아직 디자인 전).
abstract final class AppColors {
  static const ink = Color(0xFF15302A); // 글자·아이콘
  static const brand = Color(0xFF1B6E5A); // 주 버튼·P·여유
  static const bg = Color(0xFFEDF5F0); // 화면 배경
  static const sub = Color(0xFF5E736B); // 보조 글자
  static const faint = Color(0xFF8CA097); // 라벨 · 운전 점선
  static const line = Color(0xFFDCE7E1); // 점선 구분 · 보조 버튼 테두리
  static const tint = Color(0xFFE1EDE6); // 비교 기준 칸 · 2위 이하 순위
  static const soft = Color(0xFFF1F6F3); // 카드 안 줄
  static const mint = Color(0xFFD9EDE4); // 여유·브랜드 옅은 면
  static const cone = Color(0xFFFF7A1A); // 고깔 주황 · 1위 · 플랜 B 핀
  static const coneDeep = Color(0xFFDD5F08);
  static const coneSoft = Color(0xFFFFEAD7); // 주의 옅은 면
  static const caution = Color(0xFFB95A06); // 주의 글자
  static const crowded = Color(0xFFD43C2F); // 혼잡 글자
  static const crowdedSoft = Color(0xFFFBE3E0);
  static const moon = Color(0xFFFFD44D); // 달 노랑 (귀가 마감)
  static const tip = Color(0xFFFFF3C4); // 고깔이 도움말
  static const night = Color(0xFF0E4337); // 귀가 마감 카드
  static const nightLine = Color(0xFF2B6354);
  static const nightSub = Color(0xFFBFD6CC);
  static const nightLabel = Color(0xFF9DC4B5);
}

const kJua = 'Jua';
const kPretendard = 'Pretendard';

/// 제목·큰 숫자 글꼴. Jua는 굵기가 하나라 굵게를 따로 주지 않는다.
/// Jua에 없는 글자(→ ·)는 Pretendard로 그린다.
TextStyle jua(double size, {Color? color, double? height}) => TextStyle(
      fontFamily: kJua,
      fontFamilyFallback: const [kPretendard],
      fontSize: size,
      fontWeight: FontWeight.w400,
      letterSpacing: 0,
      height: height,
      color: color,
    );

/// 시각·금액처럼 자리를 맞출 숫자
const tabular = [FontFeature.tabularFigures()];

ThemeData buildTheme() {
  final cs = ColorScheme.fromSeed(seedColor: AppColors.brand).copyWith(
    primary: AppColors.brand,
    onPrimary: Colors.white,
    primaryContainer: AppColors.mint,
    onPrimaryContainer: AppColors.ink,
    secondaryContainer: AppColors.mint,
    onSecondaryContainer: AppColors.ink,
    surface: AppColors.bg,
    onSurface: AppColors.ink,
    onSurfaceVariant: AppColors.sub,
    surfaceContainerHighest: AppColors.tint,
    outline: AppColors.faint,
    outlineVariant: AppColors.line,
    error: AppColors.crowded,
    errorContainer: AppColors.crowdedSoft,
    onErrorContainer: AppColors.crowded,
  );
  final base = ThemeData(colorScheme: cs, fontFamily: kPretendard, scaffoldBackgroundColor: AppColors.bg);
  const body = TextStyle(fontSize: 14, height: 1.35, letterSpacing: -0.14);
  return base.copyWith(
    textTheme: base.textTheme
        .copyWith(bodyMedium: base.textTheme.bodyMedium?.merge(body))
        .apply(bodyColor: AppColors.ink, displayColor: AppColors.ink),
    appBarTheme: AppBarTheme(
      backgroundColor: AppColors.bg,
      foregroundColor: AppColors.ink,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      scrolledUnderElevation: 0,
      centerTitle: false,
      titleSpacing: 4,
      titleTextStyle: jua(19, color: AppColors.ink),
    ),
    actionIconTheme: ActionIconThemeData(
      backButtonIconBuilder: (_) => const Ico(AppIcon.back, size: 24, color: AppColors.ink),
    ),
    cardTheme: CardThemeData(
      color: Colors.white,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      margin: EdgeInsets.zero,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(26)),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: AppColors.brand,
        foregroundColor: Colors.white,
        disabledBackgroundColor: const Color(0xFFC3D9CF),
        disabledForegroundColor: Colors.white,
        minimumSize: const Size(64, 52),
        shape: const StadiumBorder(),
        textStyle: jua(18),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: AppColors.ink,
        backgroundColor: Colors.white,
        side: const BorderSide(color: AppColors.line, width: 2),
        shape: const StadiumBorder(),
        textStyle: const TextStyle(fontFamily: kPretendard, fontSize: 15, fontWeight: FontWeight.w700),
      ),
    ),
    segmentedButtonTheme: SegmentedButtonThemeData(
      style: SegmentedButton.styleFrom(
        backgroundColor: Colors.white,
        foregroundColor: AppColors.sub,
        selectedBackgroundColor: AppColors.ink,
        selectedForegroundColor: Colors.white,
        side: const BorderSide(color: AppColors.line),
        textStyle: const TextStyle(fontFamily: kPretendard, fontSize: 14, fontWeight: FontWeight.w600),
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: Colors.white,
      labelStyle: const TextStyle(color: AppColors.sub),
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(18), borderSide: BorderSide.none),
      enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(18), borderSide: BorderSide.none),
      focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(18), borderSide: const BorderSide(color: AppColors.brand, width: 2)),
    ),
    switchTheme: SwitchThemeData(
      thumbColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? Colors.white : null),
      trackColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? AppColors.brand : null),
    ),
    snackBarTheme: SnackBarThemeData(
      backgroundColor: AppColors.ink,
      behavior: SnackBarBehavior.floating,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
    ),
    bottomSheetTheme: const BottomSheetThemeData(
      backgroundColor: Colors.white,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(28))),
    ),
    dividerTheme: const DividerThemeData(color: AppColors.line),
    progressIndicatorTheme: const ProgressIndicatorThemeData(color: AppColors.brand),
  );
}
