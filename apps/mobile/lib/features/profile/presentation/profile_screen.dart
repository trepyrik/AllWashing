import 'package:all_washing_mobile/core/api/api_client.dart';
import 'package:all_washing_mobile/core/auth/auth_repository.dart';
import 'package:all_washing_mobile/core/auth/token_store.dart';
import 'package:all_washing_mobile/core/config/environment.dart';
import 'package:all_washing_mobile/core/theme/app_theme.dart';
import 'package:all_washing_mobile/features/subscriptions/data/subscription_repository.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

class ProfileScreen extends ConsumerWidget {
  const ProfileScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final isOnline = ref.watch(backendHealthProvider).value ?? false;
    final profile = ref.watch(authProfileProvider).value;
    final subscription = ref.watch(currentSubscriptionProvider).value;
    final firstName = profile?['first_name'] as String? ?? '';
    final lastName = profile?['last_name'] as String? ?? '';
    final displayName = '$firstName $lastName'.trim();

    return SafeArea(
      child: RefreshIndicator(
        onRefresh: () async {
          ref.invalidate(authProfileProvider);
          ref.invalidate(currentSubscriptionProvider);
          await ref.read(authProfileProvider.future);
        },
        child: ListView(
          padding: const EdgeInsets.fromLTRB(18, 22, 18, 30),
          children: [
            const Text('Профиль', style: TextStyle(fontSize: 31, fontWeight: FontWeight.w800)),
            const SizedBox(height: 19),
            Container(
              padding: const EdgeInsets.all(20),
              decoration: BoxDecoration(
                color: Colors.white,
                borderRadius: BorderRadius.circular(23),
                border: Border.all(color: AppColors.border),
              ),
              child: Column(
                children: [
                  Row(
                    children: [
                      const CircleAvatar(
                        radius: 30,
                        backgroundColor: Color(0xFFEAF2FF),
                        child: Icon(Icons.person_rounded, color: AppColors.primary, size: 32),
                      ),
                      const SizedBox(width: 14),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              displayName.isEmpty ? 'Клиент AllWashing' : displayName,
                              style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
                            ),
                            const SizedBox(height: 3),
                            Text(
                              profile?['username'] == null ? 'Логин не настроен' : '@${profile!['username']}',
                              style: const TextStyle(color: AppColors.muted),
                            ),
                            Text(
                              'Подписка: ${subscription?.code ?? 'FREE'}',
                              style: const TextStyle(color: AppColors.primary, fontWeight: FontWeight.w700),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                  const Divider(height: 28),
                  _VerifiedLine(
                    icon: Icons.phone_outlined,
                    value: profile?['phone'] as String? ?? 'Телефон не указан',
                    verified: profile?['phone_verified_at'] != null,
                  ),
                  const SizedBox(height: 10),
                  _VerifiedLine(
                    icon: Icons.email_outlined,
                    value: profile?['email'] as String? ?? 'Email не указан',
                    verified: profile?['email_verified_at'] != null,
                  ),
                ],
              ),
            ),
            const SizedBox(height: 24),
            const Text('Аккаунт', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
            const SizedBox(height: 10),
            _ProfileTile(
              icon: Icons.edit_outlined,
              title: 'Редактировать профиль',
              subtitle: 'Имя и фамилия',
              onTap: () => context.push('/profile/edit'),
            ),
            _ProfileTile(
              icon: Icons.phone_android_outlined,
              title: 'Изменить телефон',
              subtitle: 'Новый номер потребуется подтвердить',
              onTap: () => context.push('/profile/change-phone'),
            ),
            _ProfileTile(
              icon: Icons.alternate_email,
              title: 'Изменить email',
              subtitle: 'Старый email действует до подтверждения',
              onTap: () => context.push('/profile/change-email'),
            ),
            _ProfileTile(
              icon: Icons.lock_outline,
              title: 'Изменить пароль',
              subtitle: 'Остальные сеансы будут завершены',
              onTap: () => context.push('/profile/change-password'),
            ),
            _ProfileTile(
              icon: Icons.credit_card_outlined,
              title: 'Способы оплаты',
              subtitle: 'Сохранённые карты и основная карта',
              onTap: () => context.push('/profile/payment-methods'),
            ),
            const SizedBox(height: 18),
            const Text('Приложение', style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
            const SizedBox(height: 10),
            _ProfileTile(
              icon: Icons.qr_code_scanner_rounded,
              title: 'Открыть QR поста',
              subtitle: 'Проверить текущую мойку и тариф',
              onTap: () => context.push('/qr'),
            ),
            _ProfileTile(
              icon: Icons.workspace_premium_outlined,
              title: 'Моя подписка',
              subtitle: subscription?.name ?? 'FREE',
              onTap: () => context.go('/subscription'),
            ),
            const SizedBox(height: 18),
            Container(
              padding: const EdgeInsets.all(17),
              decoration: BoxDecoration(
                color: Colors.white,
                borderRadius: BorderRadius.circular(20),
                border: Border.all(color: AppColors.border),
              ),
              child: Row(
                children: [
                  Icon(
                    isOnline ? Icons.cloud_done_outlined : Icons.cloud_off_outlined,
                    color: isOnline ? AppColors.success : AppColors.muted,
                  ),
                  const SizedBox(width: 9),
                  Expanded(
                    child: Text(
                      isOnline ? 'Backend подключён' : 'Backend недоступен',
                      style: const TextStyle(fontWeight: FontWeight.w700),
                    ),
                  ),
                  const Tooltip(message: Environment.apiBaseUrl, child: Icon(Icons.info_outline)),
                ],
              ),
            ),
            const SizedBox(height: 20),
            OutlinedButton.icon(
              onPressed: () async {
                await ref.read(authRepositoryProvider).logout();
                ref.invalidate(authProfileProvider);
                ref.read(authSessionProvider.notifier).changed();
              },
              icon: const Icon(Icons.logout_rounded),
              label: const Text('Выйти'),
            ),
          ],
        ),
      ),
    );
  }
}

class _VerifiedLine extends StatelessWidget {
  const _VerifiedLine({required this.icon, required this.value, required this.verified});

  final IconData icon;
  final String value;
  final bool verified;

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Icon(icon, color: AppColors.muted),
        const SizedBox(width: 10),
        Expanded(child: Text(value)),
        Icon(
          verified ? Icons.verified_rounded : Icons.error_outline,
          color: verified ? AppColors.success : AppColors.muted,
          size: 19,
        ),
      ],
    );
  }
}

class _ProfileTile extends StatelessWidget {
  const _ProfileTile({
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
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Material(
        color: Colors.white,
        borderRadius: BorderRadius.circular(19),
        child: ListTile(
          onTap: onTap,
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(19)),
          leading: Icon(icon, color: AppColors.primary),
          title: Text(title, style: const TextStyle(fontWeight: FontWeight.w700)),
          subtitle: Text(subtitle),
          trailing: const Icon(Icons.chevron_right_rounded),
        ),
      ),
    );
  }
}
