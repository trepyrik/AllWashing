import 'package:all_washing_mobile/core/theme/app_theme.dart';
import 'package:all_washing_mobile/core/widgets/load_feedback.dart';
import 'package:all_washing_mobile/features/car_washes/data/car_wash_repository.dart';
import 'package:all_washing_mobile/features/car_washes/domain/car_wash_models.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

class CarWashDetailScreen extends ConsumerWidget {
  const CarWashDetailScreen({required this.carWashId, super.key});

  final String carWashId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final wash = ref.watch(carWashByIdProvider(carWashId));

    return Scaffold(
      appBar: AppBar(title: const Text('Мойка')),
      body: wash.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error:
            (error, stackTrace) => Padding(
              padding: const EdgeInsets.all(18),
              child: LoadFeedback(
                title: 'Не удалось открыть мойку',
                message: 'Проверьте соединение с backend и повторите попытку.',
                showApiAddress: true,
                onRetry: () => ref.invalidate(carWashByIdProvider(carWashId)),
              ),
            ),
        data: (item) => _CarWashDetails(carWash: item),
      ),
    );
  }
}

class _CarWashDetails extends StatelessWidget {
  const _CarWashDetails({required this.carWash});

  final CarWash carWash;

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: ListView(
        padding: const EdgeInsets.fromLTRB(18, 10, 18, 30),
        children: [
          Container(
            height: 175,
            decoration: BoxDecoration(
              gradient: const LinearGradient(
                colors: [Color(0xFF0D346B), Color(0xFF2374EB)],
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
              ),
              borderRadius: BorderRadius.circular(25),
            ),
            child: const Center(
              child: Icon(
                Icons.local_car_wash_rounded,
                color: Colors.white,
                size: 79,
              ),
            ),
          ),
          const SizedBox(height: 22),
          Text(
            carWash.name,
            style: const TextStyle(fontSize: 27, fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 6),
          Text(
            '${carWash.city}, ${carWash.address}',
            style: const TextStyle(color: AppColors.muted, fontSize: 15),
          ),
          const SizedBox(height: 17),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              if (carWash.isOpen24Hours)
                const Chip(
                  avatar: Icon(Icons.schedule_rounded, size: 17),
                  label: Text('Работает 24/7'),
                ),
              if (carWash.minimumPriceMinor != null)
                Chip(
                  avatar: const Icon(Icons.payments_outlined, size: 17),
                  label: Text('от ${carWash.minimumPriceLabel}'),
                ),
            ],
          ),
          if (carWash.isCatalogOnly) ...[
            const SizedBox(height: 14),
            _CatalogMetadata(carWash: carWash),
          ],
          const SizedBox(height: 25),
          if (carWash.isCatalogOnly)
            Container(
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(
                color: const Color(0xFFF0F4F9),
                borderRadius: BorderRadius.circular(16),
              ),
              child: const Text(
                'Каталог OpenStreetMap. Эта мойка не подключена к оборудованию и оплате AllWashing.',
                style: TextStyle(fontWeight: FontWeight.w700),
              ),
            )
          else
            Container(
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(
                color:
                    carWash.isAccessible
                        ? const Color(0xFFE7F8EF)
                        : const Color(0xFFFFF4E5),
                borderRadius: BorderRadius.circular(16),
              ),
              child: Text(
                carWash.isAccessible
                    ? 'Доступно в вашем плане ${carWash.currentPlan}'
                    : 'Эта мойка требует план ${carWash.requiredPlan}',
                style: const TextStyle(fontWeight: FontWeight.w700),
              ),
            ),
          const SizedBox(height: 14),
          if (carWash.isIntegrated &&
              carWash.isAccessible &&
              carWash.stations.isNotEmpty) ...[
            const Text(
              'Выберите пост',
              style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: 8),
            for (final station in carWash.stations)
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: CircleAvatar(child: Text('${station.number}')),
                title: Text(station.name ?? 'Пост ${station.number}'),
                subtitle: Text(
                  station.isAvailable ? 'Свободен' : 'Сейчас недоступен',
                ),
                trailing: const Icon(Icons.chevron_right_rounded),
                enabled:
                    station.isAvailable &&
                    station.activeTariffVersionId != null,
                onTap:
                    station.isAvailable && station.activeTariffVersionId != null
                        ? () => context.push('/station/${station.id}/payment')
                        : null,
              ),
            const SizedBox(height: 10),
          ],
          if (carWash.isIntegrated && carWash.programs.isNotEmpty) ...[
            const Text(
              'Программы и тарифы',
              style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: 8),
            for (final program in carWash.programs)
              ListTile(
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.water_drop_outlined),
                title: Text(program.name),
                subtitle: Text(program.code),
                trailing: Text(program.priceLabel),
              ),
            const SizedBox(height: 10),
          ],
          if (carWash.isIntegrated)
            Container(
              padding: const EdgeInsets.all(19),
              decoration: BoxDecoration(
                color: Colors.white,
                borderRadius: BorderRadius.circular(21),
                border: Border.all(color: AppColors.border),
              ),
              child: const Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Как начать мойку',
                    style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
                  ),
                  SizedBox(height: 11),
                  Text(
                    'На месте откройте QR-код выбранного поста. Приложение покажет актуальный тариф и доступные программы.',
                    style: TextStyle(color: AppColors.muted, height: 1.5),
                  ),
                ],
              ),
            ),
          const SizedBox(height: 22),
          if (carWash.isIntegrated && carWash.isAccessible)
            FilledButton.icon(
              onPressed: () => context.push('/qr'),
              icon: const Icon(Icons.qr_code_scanner_rounded),
              label: const Text('Открыть QR поста'),
            ),
          const SizedBox(height: 10),
          OutlinedButton.icon(
            onPressed:
                () =>
                    carWash.isAccessible
                        ? context.go('/map')
                        : context.go('/subscription'),
            icon: Icon(
              carWash.isIntegrated && carWash.isAccessible
                  ? Icons.map_outlined
                  : Icons.workspace_premium_outlined,
            ),
            label: Text(
              carWash.isCatalogOnly || carWash.isAccessible
                  ? 'Вернуться на карту'
                  : 'Повысить план',
            ),
            style: OutlinedButton.styleFrom(
              minimumSize: const Size.fromHeight(51),
            ),
          ),
        ],
      ),
    );
  }
}

class _CatalogMetadata extends StatelessWidget {
  const _CatalogMetadata({required this.carWash});

  final CarWash carWash;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      const Text(
        'Данные каталога',
        style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
      ),
      const SizedBox(height: 8),
      if (carWash.openingHours != null)
        ListTile(
          contentPadding: EdgeInsets.zero,
          leading: const Icon(Icons.schedule_rounded),
          title: const Text('Часы работы'),
          subtitle: Text(carWash.openingHours!),
        ),
      if (carWash.phone != null)
        ListTile(
          contentPadding: EdgeInsets.zero,
          leading: const Icon(Icons.phone_outlined),
          title: const Text('Телефон'),
          subtitle: Text(carWash.phone!),
        ),
      if (carWash.website != null)
        ListTile(
          contentPadding: EdgeInsets.zero,
          leading: const Icon(Icons.language_rounded),
          title: const Text('Сайт'),
          subtitle: Text(carWash.website!),
        ),
    ],
  );
}
