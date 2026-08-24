import 'package:all_washing_mobile/core/api/api_client.dart';
import 'package:all_washing_mobile/core/theme/app_theme.dart';
import 'package:all_washing_mobile/core/widgets/load_feedback.dart';
import 'package:all_washing_mobile/features/car_washes/data/car_wash_repository.dart';
import 'package:all_washing_mobile/features/car_washes/presentation/car_wash_card.dart';
import 'package:all_washing_mobile/features/payments/presentation/pending_payment_card.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

class HomeScreen extends ConsumerWidget {
  const HomeScreen({super.key});

  Future<void> _refresh(WidgetRef ref) async {
    ref.invalidate(backendHealthProvider);
    ref.invalidate(nearbyWashesProvider);
    await ref.read(nearbyWashesProvider.future);
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final health = ref.watch(backendHealthProvider);
    final nearbyWashes = ref.watch(nearbyWashesProvider);

    return SafeArea(
      child: RefreshIndicator(
        onRefresh: () => _refresh(ref),
        child: ListView(
          padding: const EdgeInsets.fromLTRB(18, 18, 18, 30),
          children: [
            Row(
              children: [
                Container(
                  width: 42,
                  height: 42,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    color: AppColors.primary,
                    borderRadius: BorderRadius.circular(14),
                    boxShadow: [
                      BoxShadow(
                        color: AppColors.primary.withValues(alpha: 0.24),
                        blurRadius: 22,
                        offset: const Offset(0, 8),
                      ),
                    ],
                  ),
                  child: const Text(
                    'AW',
                    style: TextStyle(
                      color: Colors.white,
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ),
                const SizedBox(width: 12),
                const Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        'Добро пожаловать',
                        style: TextStyle(color: AppColors.muted, fontSize: 12),
                      ),
                      Text(
                        'AllWashing',
                        style: TextStyle(
                          fontSize: 19,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                    ],
                  ),
                ),
                _BackendBadge(health: health),
              ],
            ),
            const SizedBox(height: 26),
            const PendingPaymentCard(),
            Container(
              padding: const EdgeInsets.all(22),
              decoration: BoxDecoration(
                gradient: const LinearGradient(
                  colors: [Color(0xFF0D2E5E), Color(0xFF1769E8)],
                  begin: Alignment.topLeft,
                  end: Alignment.bottomRight,
                ),
                borderRadius: BorderRadius.circular(26),
                boxShadow: [
                  BoxShadow(
                    color: AppColors.primary.withValues(alpha: 0.22),
                    blurRadius: 34,
                    offset: const Offset(0, 15),
                  ),
                ],
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 9,
                      vertical: 5,
                    ),
                    decoration: BoxDecoration(
                      color: Colors.white.withValues(alpha: 0.13),
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: const Text(
                      'МОЙКА ПО ПОДПИСКЕ',
                      style: TextStyle(
                        color: Color(0xFFBFD8FF),
                        fontSize: 10,
                        fontWeight: FontWeight.w800,
                        letterSpacing: 1,
                      ),
                    ),
                  ),
                  const SizedBox(height: 18),
                  const Text(
                    'Чистая машина\nв привычном ритме',
                    style: TextStyle(
                      color: Colors.white,
                      fontSize: 28,
                      height: 1.05,
                      fontWeight: FontWeight.w800,
                      letterSpacing: -0.8,
                    ),
                  ),
                  const SizedBox(height: 11),
                  Text(
                    'Выберите подходящий план и пользуйтесь мойками сети без лишних действий.',
                    style: TextStyle(
                      color: Colors.white.withValues(alpha: 0.76),
                      height: 1.45,
                    ),
                  ),
                  const SizedBox(height: 22),
                  FilledButton.tonalIcon(
                    onPressed: () => context.go('/subscription'),
                    icon: const Icon(Icons.workspace_premium_rounded),
                    label: const Text('Выбрать подписку'),
                    style: FilledButton.styleFrom(
                      minimumSize: const Size(0, 46),
                      backgroundColor: Colors.white,
                      foregroundColor: AppColors.primaryDark,
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 28),
            const Text(
              'Быстрые действия',
              style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: 13),
            Row(
              children: [
                Expanded(
                  child: _QuickAction(
                    icon: Icons.qr_code_scanner_rounded,
                    title: 'Сканировать QR',
                    subtitle: 'Открыть пост',
                    onTap: () => context.push('/qr'),
                  ),
                ),
                const SizedBox(width: 11),
                Expanded(
                  child: _QuickAction(
                    icon: Icons.local_car_wash_rounded,
                    title: 'Активная мойка',
                    subtitle: 'Баланс и пополнение',
                    onTap: () => context.push('/session/active'),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 30),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                const Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Мойки рядом',
                      style: TextStyle(
                        fontSize: 21,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                    SizedBox(height: 3),
                    Text(
                      'Демо-поиск по центру Минска',
                      style: TextStyle(color: AppColors.muted, fontSize: 12),
                    ),
                  ],
                ),
                TextButton(
                  onPressed: () => context.go('/washes'),
                  child: const Text('Все'),
                ),
              ],
            ),
            const SizedBox(height: 12),
            nearbyWashes.when(
              loading:
                  () => const Padding(
                    padding: EdgeInsets.symmetric(vertical: 28),
                    child: Center(child: CircularProgressIndicator()),
                  ),
              error:
                  (error, stackTrace) => LoadFeedback(
                    title: 'Не удалось получить мойки',
                    message:
                        'Проверьте, что Docker backend запущен и доступен приложению.',
                    showApiAddress: true,
                    onRetry: () => ref.invalidate(nearbyWashesProvider),
                  ),
              data: (washes) {
                if (washes.isEmpty) {
                  return const LoadFeedback(
                    title: 'Рядом пока нет моек',
                    message:
                        'Добавьте объект в кабинете владельца или запустите demo seed.',
                  );
                }
                return Column(
                  children: [
                    for (final wash in washes.take(3)) ...[
                      CarWashCard(carWash: wash),
                      const SizedBox(height: 11),
                    ],
                  ],
                );
              },
            ),
          ],
        ),
      ),
    );
  }
}

class _BackendBadge extends StatelessWidget {
  const _BackendBadge({required this.health});

  final AsyncValue<bool> health;

  @override
  Widget build(BuildContext context) {
    final isOnline = health.value ?? false;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 7),
      decoration: BoxDecoration(
        color: isOnline ? const Color(0xFFE8F7EF) : const Color(0xFFF2F4F7),
        borderRadius: BorderRadius.circular(12),
      ),
      child: Row(
        children: [
          Container(
            width: 7,
            height: 7,
            decoration: BoxDecoration(
              color: isOnline ? AppColors.success : AppColors.muted,
              shape: BoxShape.circle,
            ),
          ),
          const SizedBox(width: 6),
          Text(
            isOnline ? 'online' : 'offline',
            style: TextStyle(
              color: isOnline ? AppColors.success : AppColors.muted,
              fontSize: 11,
              fontWeight: FontWeight.w700,
            ),
          ),
        ],
      ),
    );
  }
}

class _QuickAction extends StatelessWidget {
  const _QuickAction({
    required this.icon,
    required this.title,
    required this.subtitle,
    required this.onTap,
  });

  final IconData icon;
  final String title;
  final String subtitle;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.white,
      borderRadius: BorderRadius.circular(20),
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(20),
        child: Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(20),
            border: Border.all(color: AppColors.border),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Icon(icon, color: AppColors.primary),
              const SizedBox(height: 15),
              Text(title, style: const TextStyle(fontWeight: FontWeight.w700)),
              const SizedBox(height: 3),
              Text(
                subtitle,
                style: const TextStyle(color: AppColors.muted, fontSize: 11),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
