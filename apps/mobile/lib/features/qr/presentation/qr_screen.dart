import 'package:all_washing_mobile/core/theme/app_theme.dart';
import 'package:all_washing_mobile/core/widgets/load_feedback.dart';
import 'package:all_washing_mobile/features/car_washes/data/car_wash_repository.dart';
import 'package:all_washing_mobile/features/car_washes/domain/car_wash_models.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

class QrEntryScreen extends StatefulWidget {
  const QrEntryScreen({super.key});

  @override
  State<QrEntryScreen> createState() => _QrEntryScreenState();
}

class _QrEntryScreenState extends State<QrEntryScreen> {
  final _controller = TextEditingController();
  String? _error;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  void _openQr() {
    final raw = _controller.text.trim();
    if (raw.isEmpty) {
      setState(() => _error = 'Вставьте QR-ссылку или токен.');
      return;
    }

    final parsed = Uri.tryParse(raw);
    final token =
        parsed != null && parsed.pathSegments.isNotEmpty
            ? parsed.pathSegments.last
            : raw;

    if (token.isEmpty || token == 'q') {
      setState(() => _error = 'Не удалось найти токен в этой ссылке.');
      return;
    }

    setState(() => _error = null);
    context.push('/q/${Uri.encodeComponent(token)}');
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('QR-код поста')),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(19, 24, 19, 30),
          children: [
            Container(
              height: 190,
              decoration: BoxDecoration(
                color: const Color(0xFFEAF2FF),
                borderRadius: BorderRadius.circular(26),
              ),
              child: const Center(
                child: Icon(
                  Icons.qr_code_scanner_rounded,
                  color: AppColors.primary,
                  size: 92,
                ),
              ),
            ),
            const SizedBox(height: 24),
            const Text(
              'Откройте нужный пост',
              style: TextStyle(fontSize: 26, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: 8),
            const Text(
              'В текущем прототипе вставьте ссылку или токен, выпущенный в кабинете владельца. Сканирование камерой подключим отдельно.',
              style: TextStyle(color: AppColors.muted, height: 1.5),
            ),
            const SizedBox(height: 22),
            TextField(
              controller: _controller,
              onSubmitted: (_) => _openQr(),
              decoration: InputDecoration(
                labelText: 'QR-ссылка или токен',
                hintText: 'http://localhost:8080/q/...',
                errorText: _error,
                prefixIcon: const Icon(Icons.link_rounded),
              ),
            ),
            const SizedBox(height: 16),
            FilledButton.icon(
              onPressed: _openQr,
              icon: const Icon(Icons.arrow_forward_rounded),
              label: const Text('Открыть пост'),
            ),
          ],
        ),
      ),
    );
  }
}

class QrDetailsScreen extends ConsumerWidget {
  const QrDetailsScreen({required this.token, super.key});

  final String token;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final qrDetails = ref.watch(qrDetailsProvider(token));

    return Scaffold(
      appBar: AppBar(title: const Text('Пост мойки')),
      body: qrDetails.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error:
            (error, stackTrace) => Padding(
              padding: const EdgeInsets.all(18),
              child: LoadFeedback(
                title: 'QR-код не удалось открыть',
                message: 'Код мог устареть, либо backend сейчас недоступен.',
                showApiAddress: true,
                onRetry: () => ref.invalidate(qrDetailsProvider(token)),
              ),
            ),
        data: (details) => _QrDetailsContent(details: details),
      ),
    );
  }
}

class _QrDetailsContent extends StatelessWidget {
  const _QrDetailsContent({required this.details});

  final QrDetails details;

  IconData _programIcon(String code) {
    return switch (code) {
      'WATER' => Icons.water_drop_outlined,
      'FOAM' => Icons.bubble_chart_outlined,
      'WAX' => Icons.auto_awesome_rounded,
      'OSMOSIS' => Icons.blur_circular_rounded,
      _ => Icons.local_car_wash_outlined,
    };
  }

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: ListView(
        padding: const EdgeInsets.fromLTRB(18, 12, 18, 30),
        children: [
          Container(
            padding: const EdgeInsets.all(21),
            decoration: BoxDecoration(
              gradient: const LinearGradient(
                colors: [Color(0xFF0F315F), Color(0xFF1769E8)],
              ),
              borderRadius: BorderRadius.circular(24),
            ),
            child: Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        details.carWash.name,
                        style: const TextStyle(
                          color: Colors.white,
                          fontSize: 21,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                      const SizedBox(height: 7),
                      Text(
                        details.carWash.address,
                        style: TextStyle(
                          color: Colors.white.withValues(alpha: 0.76),
                        ),
                      ),
                    ],
                  ),
                ),
                Container(
                  width: 73,
                  height: 78,
                  decoration: BoxDecoration(
                    color: Colors.white.withValues(alpha: 0.13),
                    borderRadius: BorderRadius.circular(17),
                  ),
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      const Text(
                        'ПОСТ',
                        style: TextStyle(color: Colors.white70, fontSize: 10),
                      ),
                      Text(
                        '${details.station.number}',
                        style: const TextStyle(
                          color: Colors.white,
                          fontSize: 32,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 17),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 10),
            decoration: BoxDecoration(
              color:
                  details.station.isAvailable
                      ? const Color(0xFFE8F7EF)
                      : const Color(0xFFFFEFEE),
              borderRadius: BorderRadius.circular(13),
            ),
            child: Text(
              details.station.isAvailable
                  ? 'Пост свободен'
                  : 'Пост сейчас недоступен',
              style: TextStyle(
                color:
                    details.station.isAvailable
                        ? AppColors.success
                        : Colors.red,
                fontWeight: FontWeight.w700,
              ),
            ),
          ),
          const SizedBox(height: 24),
          const Text(
            'Программы мойки',
            style: TextStyle(fontSize: 21, fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 13),
          if (details.programs.isEmpty)
            const LoadFeedback(
              title: 'Тариф пока не опубликован',
              message: 'Владелец ещё не настроил программы для этого поста.',
            )
          else
            for (final program in details.programs) ...[
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 15,
                  vertical: 15,
                ),
                decoration: BoxDecoration(
                  color: Colors.white,
                  borderRadius: BorderRadius.circular(17),
                  border: Border.all(color: AppColors.border),
                ),
                child: Row(
                  children: [
                    Icon(_programIcon(program.code), color: AppColors.primary),
                    const SizedBox(width: 11),
                    Expanded(
                      child: Text(
                        program.name,
                        style: const TextStyle(fontWeight: FontWeight.w700),
                      ),
                    ),
                    Text(
                      program.priceLabel,
                      style: const TextStyle(fontSize: 12),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 9),
            ],
          const SizedBox(height: 20),
          FilledButton.icon(
            onPressed:
                details.station.isAvailable
                    ? () =>
                        context.push('/station/${details.station.id}/payment')
                    : null,
            icon: const Icon(Icons.credit_card_rounded),
            label: const Text('Оплатить картой'),
          ),
        ],
      ),
    );
  }
}
