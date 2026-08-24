import 'package:all_washing_mobile/core/api/api_client.dart';
import 'package:all_washing_mobile/core/config/environment.dart';
import 'package:all_washing_mobile/core/auth/auth_repository.dart';
import 'package:all_washing_mobile/core/auth/token_store.dart';
import 'package:all_washing_mobile/core/theme/app_theme.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

class ProfileScreen extends ConsumerWidget {
  const ProfileScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final isOnline = ref.watch(backendHealthProvider).value ?? false;
    final profile = ref.watch(authProfileProvider);

    return SafeArea(
      child: ListView(
        padding: const EdgeInsets.fromLTRB(18, 22, 18, 30),
        children: [
          const Text(
            'Профиль',
            style: TextStyle(fontSize: 31, fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 19),
          Container(
            padding: const EdgeInsets.all(20),
            decoration: BoxDecoration(
              color: Colors.white,
              borderRadius: BorderRadius.circular(23),
              border: Border.all(color: AppColors.border),
            ),
            child: Row(
              children: [
                const CircleAvatar(
                  radius: 28,
                  backgroundColor: Color(0xFFEAF2FF),
                  child: Icon(Icons.person_rounded, color: AppColors.primary),
                ),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        profile.value?['phone'] as String? ??
                            'Клиент AllWashing',
                        style: const TextStyle(
                          fontSize: 18,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      const SizedBox(height: 4),
                      Text(
                        'Роль: ${profile.value?['role'] ?? 'CLIENT'}',
                        style: const TextStyle(
                          color: AppColors.muted,
                          fontSize: 12,
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 24),
          const Text(
            'Приложение',
            style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
          ),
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
            subtitle: 'Пока не активирована',
            onTap: () => context.go('/subscription'),
          ),
          const SizedBox(height: 22),
          const Text(
            'Подключение',
            style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 10),
          Container(
            padding: const EdgeInsets.all(17),
            decoration: BoxDecoration(
              color: Colors.white,
              borderRadius: BorderRadius.circular(20),
              border: Border.all(color: AppColors.border),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Icon(
                      isOnline
                          ? Icons.cloud_done_outlined
                          : Icons.cloud_off_outlined,
                      color: isOnline ? AppColors.success : AppColors.muted,
                    ),
                    const SizedBox(width: 9),
                    Text(
                      isOnline ? 'Backend подключён' : 'Backend недоступен',
                      style: const TextStyle(fontWeight: FontWeight.w700),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                const Text(
                  'API адрес',
                  style: TextStyle(color: AppColors.muted),
                ),
                const SizedBox(height: 4),
                const SelectableText(
                  Environment.apiBaseUrl,
                  style: TextStyle(
                    color: AppColors.primary,
                    fontWeight: FontWeight.w600,
                  ),
                ),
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
          const SizedBox(height: 14),
          const Center(
            child: Text(
              'AllWashing Mobile · 0.1.0',
              style: TextStyle(color: AppColors.muted, fontSize: 12),
            ),
          ),
        ],
      ),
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
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(19),
          ),
          leading: Icon(icon, color: AppColors.primary),
          title: Text(
            title,
            style: const TextStyle(fontWeight: FontWeight.w700),
          ),
          subtitle: Text(subtitle),
          trailing: const Icon(Icons.chevron_right_rounded),
        ),
      ),
    );
  }
}
