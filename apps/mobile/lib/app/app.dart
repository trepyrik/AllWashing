import 'package:all_washing_mobile/app/router.dart';
import 'package:flutter/material.dart';

class AllWashingApp extends StatelessWidget {
  const AllWashingApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp.router(
      title: 'AllWashing',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xFF1268E5)),
        useMaterial3: true,
      ),
      routerConfig: appRouter,
    );
  }
}
