import 'package:all_washing_mobile/app/router.dart';
import 'package:all_washing_mobile/core/auth/auth_gate.dart';
import 'package:all_washing_mobile/core/theme/app_theme.dart';
import 'package:flutter/material.dart';

class AllWashingApp extends StatelessWidget {
  const AllWashingApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp.router(
      title: 'AllWashing',
      debugShowCheckedModeBanner: false,
      theme: buildAppTheme(),
      routerConfig: appRouter,
      builder:
          (context, child) => AuthGate(child: child ?? const SizedBox.shrink()),
    );
  }
}
