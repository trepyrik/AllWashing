import 'package:all_washing_mobile/core/theme/app_theme.dart';
import 'package:flutter/material.dart';

class SubscriptionScreen extends StatefulWidget {
  const SubscriptionScreen({super.key});

  @override
  State<SubscriptionScreen> createState() => _SubscriptionScreenState();
}

class _SubscriptionScreenState extends State<SubscriptionScreen> {
  static const _plans = [
    _SubscriptionPlan(
      id: 'start',
      name: 'Start',
      price: '19,90',
      washes: '2 мойки в месяц',
      description: 'Для редких поездок и спокойного ритма.',
    ),
    _SubscriptionPlan(
      id: 'plus',
      name: 'Plus',
      price: '39,90',
      washes: '6 моек в месяц',
      description: 'Самый удобный план для регулярного ухода.',
      recommended: true,
    ),
    _SubscriptionPlan(
      id: 'max',
      name: 'Max',
      price: '59,90',
      washes: '12 моек в месяц',
      description: 'Для тех, кто хочет держать машину чистой всегда.',
    ),
  ];

  String _selectedPlan = 'plus';

  void _showPrototypeMessage() {
    final plan = _plans.firstWhere((item) => item.id == _selectedPlan);
    showModalBottomSheet<void>(
      context: context,
      showDragHandle: true,
      backgroundColor: Colors.white,
      builder: (context) => Padding(
        padding: EdgeInsets.fromLTRB(
          22,
          8,
          22,
          MediaQuery.paddingOf(context).bottom + 24,
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Icon(Icons.check_circle_rounded, color: AppColors.success, size: 42),
            const SizedBox(height: 14),
            Text(
              'План ${plan.name} выбран',
              style: const TextStyle(fontSize: 25, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: 8),
            const Text(
              'Это интерактивный прототип. Реальную активацию подписки и оплату подключим отдельным этапом.',
              style: TextStyle(color: AppColors.muted, height: 1.5),
            ),
            const SizedBox(height: 22),
            FilledButton(
              onPressed: () => Navigator.pop(context),
              child: const Text('Понятно'),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: ListView(
        padding: const EdgeInsets.fromLTRB(18, 22, 18, 30),
        children: [
          const Text(
            'Подписка',
            style: TextStyle(fontSize: 31, fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 5),
          const Text(
            'Мойтесь в своём ритме без лишних платежей.',
            style: TextStyle(color: AppColors.muted, height: 1.45),
          ),
          const SizedBox(height: 22),
          Container(
            padding: const EdgeInsets.all(19),
            decoration: BoxDecoration(
              color: const Color(0xFFEAF2FF),
              borderRadius: BorderRadius.circular(20),
            ),
            child: const Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(Icons.info_outline_rounded, color: AppColors.primary),
                SizedBox(width: 12),
                Expanded(
                  child: Text(
                    'Тарифы пока демонстрационные. Backend подписок и реальную оплату добавим позже.',
                    style: TextStyle(color: AppColors.primaryDark, height: 1.45),
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 20),
          for (final plan in _plans) ...[
            _PlanCard(
              plan: plan,
              selected: plan.id == _selectedPlan,
              onTap: () => setState(() => _selectedPlan = plan.id),
            ),
            const SizedBox(height: 12),
          ],
          const SizedBox(height: 11),
          FilledButton(
            onPressed: _showPrototypeMessage,
            child: const Text('Продолжить'),
          ),
          const SizedBox(height: 17),
          const Center(
            child: Text(
              'Оплата сейчас не списывается',
              style: TextStyle(color: AppColors.muted, fontSize: 12),
            ),
          ),
        ],
      ),
    );
  }
}

class _SubscriptionPlan {
  const _SubscriptionPlan({
    required this.id,
    required this.name,
    required this.price,
    required this.washes,
    required this.description,
    this.recommended = false,
  });

  final String id;
  final String name;
  final String price;
  final String washes;
  final String description;
  final bool recommended;
}

class _PlanCard extends StatelessWidget {
  const _PlanCard({required this.plan, required this.selected, required this.onTap});

  final _SubscriptionPlan plan;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.white,
      borderRadius: BorderRadius.circular(22),
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(22),
        child: Container(
          padding: const EdgeInsets.all(19),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(22),
            border: Border.all(
              color: selected ? AppColors.primary : AppColors.border,
              width: selected ? 1.7 : 1,
            ),
          ),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Icon(
                selected
                    ? Icons.radio_button_checked_rounded
                    : Icons.radio_button_off_rounded,
                color: selected ? AppColors.primary : AppColors.muted,
              ),
              const SizedBox(width: 13),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Text(
                          plan.name,
                          style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800),
                        ),
                        if (plan.recommended) ...[
                          const SizedBox(width: 8),
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 4),
                            decoration: BoxDecoration(
                              color: const Color(0xFFE7F8EF),
                              borderRadius: BorderRadius.circular(9),
                            ),
                            child: const Text(
                              'Популярный',
                              style: TextStyle(
                                color: AppColors.success,
                                fontSize: 9,
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                          ),
                        ],
                      ],
                    ),
                    const SizedBox(height: 8),
                    Text(plan.washes, style: const TextStyle(fontWeight: FontWeight.w700)),
                    const SizedBox(height: 5),
                    Text(
                      plan.description,
                      style: const TextStyle(color: AppColors.muted, height: 1.4),
                    ),
                    const SizedBox(height: 14),
                    Text.rich(
                      TextSpan(
                        children: [
                          TextSpan(
                            text: plan.price,
                            style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w800),
                          ),
                          const TextSpan(
                            text: ' BYN / месяц',
                            style: TextStyle(color: AppColors.muted),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
