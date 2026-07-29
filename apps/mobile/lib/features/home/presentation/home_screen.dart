import 'package:flutter/material.dart';

class HomeScreen extends StatelessWidget {
  const HomeScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('AllWashing')),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          Text('Мойки рядом', style: Theme.of(context).textTheme.headlineMedium),
          const SizedBox(height: 12),
          const Card(
            child: Padding(
              padding: EdgeInsets.all(18),
              child: Text('Yandex MapKit и реальные партнёрские мойки будут добавлены в Sprint 2.'),
            ),
          ),
          const SizedBox(height: 16),
          FilledButton.icon(
            onPressed: null,
            icon: Icon(Icons.qr_code_scanner),
            label: Text('Сканировать QR'),
          ),
        ],
      ),
    );
  }
}
