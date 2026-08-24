import 'package:all_washing_mobile/core/theme/app_theme.dart';
import 'package:all_washing_mobile/core/widgets/load_feedback.dart';
import 'package:all_washing_mobile/features/car_washes/data/car_wash_repository.dart';
import 'package:all_washing_mobile/features/car_washes/domain/car_wash_models.dart';
import 'package:all_washing_mobile/features/car_washes/presentation/car_wash_card.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

class WashesScreen extends ConsumerStatefulWidget {
  const WashesScreen({super.key});

  @override
  ConsumerState<WashesScreen> createState() => _WashesScreenState();
}

class _WashesScreenState extends ConsumerState<WashesScreen> {
  final _searchController = TextEditingController();
  String _query = '';

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  List<CarWash> _filter(List<CarWash> washes) {
    final query = _query.trim().toLowerCase();
    if (query.isEmpty) return washes;
    return washes.where((wash) {
      return wash.name.toLowerCase().contains(query) ||
          wash.address.toLowerCase().contains(query) ||
          wash.city.toLowerCase().contains(query);
    }).toList();
  }

  @override
  Widget build(BuildContext context) {
    final washes = ref.watch(nearbyWashesProvider);

    return SafeArea(
      child: RefreshIndicator(
        onRefresh: () async {
          ref.invalidate(nearbyWashesProvider);
          await ref.read(nearbyWashesProvider.future);
        },
        child: ListView(
          padding: const EdgeInsets.fromLTRB(18, 22, 18, 30),
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                const Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      'Мойки',
                      style: TextStyle(
                        fontSize: 30,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                    SizedBox(height: 4),
                    Text(
                      'Доступные объекты сети',
                      style: TextStyle(color: AppColors.muted),
                    ),
                  ],
                ),
                IconButton.filledTonal(
                  onPressed: () => context.push('/qr'),
                  icon: const Icon(Icons.qr_code_scanner_rounded),
                  tooltip: 'Сканировать QR',
                ),
              ],
            ),
            const SizedBox(height: 22),
            TextField(
              controller: _searchController,
              onChanged: (value) => setState(() => _query = value),
              decoration: const InputDecoration(
                hintText: 'Название, адрес или город',
                prefixIcon: Icon(Icons.search_rounded),
              ),
            ),
            const SizedBox(height: 18),
            washes.when(
              loading:
                  () => const Padding(
                    padding: EdgeInsets.symmetric(vertical: 70),
                    child: Center(child: CircularProgressIndicator()),
                  ),
              error:
                  (error, stackTrace) => LoadFeedback(
                    title: 'Мойки не загрузились',
                    message: 'Проверьте адрес backend и соединение с Docker.',
                    showApiAddress: true,
                    onRetry: () => ref.invalidate(nearbyWashesProvider),
                  ),
              data: (items) {
                final filtered = _filter(items);
                if (filtered.isEmpty) {
                  return const LoadFeedback(
                    title: 'Ничего не найдено',
                    message: 'Измените запрос или очистите строку поиска.',
                  );
                }
                return Column(
                  children: [
                    for (final wash in filtered) ...[
                      CarWashCard(carWash: wash),
                      const SizedBox(height: 12),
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
