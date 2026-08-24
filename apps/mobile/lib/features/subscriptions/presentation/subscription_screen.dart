import 'dart:async';

import 'package:all_washing_mobile/core/theme/app_theme.dart';
import 'package:all_washing_mobile/core/widgets/load_feedback.dart';
import 'package:all_washing_mobile/features/payments/application/payment_controller.dart';
import 'package:all_washing_mobile/features/payments/data/payment_repository.dart';
import 'package:all_washing_mobile/features/subscriptions/data/subscription_repository.dart';
import 'package:all_washing_mobile/features/subscriptions/domain/subscription_models.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

class SubscriptionScreen extends ConsumerStatefulWidget {
  const SubscriptionScreen({super.key});

  @override
  ConsumerState<SubscriptionScreen> createState() => _SubscriptionScreenState();
}

class _SubscriptionScreenState extends ConsumerState<SubscriptionScreen>
    with WidgetsBindingObserver {
  String? _selectedPlanId;
  String? _idempotencyKey;
  SubscriptionPurchase? _purchase;
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && _purchase != null) _poll();
  }

  Future<void> _purchasePlan(SubscriptionPlan plan) async {
    if (_busy || plan.isCurrent || !plan.isPurchasable) return;
    setState(() {
      _busy = true;
      _error = null;
      _idempotencyKey ??= newIdempotencyKey();
    });
    try {
      final purchase = await ref
          .read(subscriptionRepositoryProvider)
          .purchase(plan.id, _idempotencyKey!);
      _purchase = purchase;
      final rawUrl = purchase.checkoutUrl;
      if (rawUrl == null) throw StateError('Checkout URL is missing');
      if (!await ref.read(checkoutLauncherProvider).open(rawUrl)) {
        throw StateError('Checkout could not be opened');
      }
    } catch (_) {
      _error =
          'Не удалось открыть защищённую страницу оплаты. Повторите попытку.';
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _poll() async {
    final orderId = _purchase?.orderId;
    if (orderId == null || _busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      for (var attempt = 0; attempt < 6; attempt++) {
        _purchase = await ref
            .read(subscriptionRepositoryProvider)
            .getPurchase(orderId);
        if ({'ACTIVE', 'FAILED', 'MANUAL_REVIEW'}.contains(_purchase!.status)) {
          break;
        }
        await Future<void>.delayed(Duration(seconds: attempt + 1));
      }
      if (_purchase?.status == 'ACTIVE') {
        _idempotencyKey = null;
        ref.invalidate(subscriptionCatalogProvider);
        ref.invalidate(currentSubscriptionProvider);
      }
    } catch (_) {
      _error =
          'Статус пока недоступен. Успех показывается только после подтверждения сервера.';
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final plans = ref.watch(subscriptionCatalogProvider);
    final current = ref.watch(currentSubscriptionProvider);
    return SafeArea(
      child: RefreshIndicator(
        onRefresh: () async {
          ref.invalidate(subscriptionCatalogProvider);
          ref.invalidate(currentSubscriptionProvider);
          await ref.read(subscriptionCatalogProvider.future);
        },
        child: ListView(
          padding: const EdgeInsets.fromLTRB(18, 22, 18, 30),
          children: [
            const Text(
              'Подписки',
              style: TextStyle(fontSize: 31, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: 5),
            Text(
              current.when(
                data: (value) => 'Текущий план: ${value.name}',
                loading: () => 'Загружаем текущий план…',
                error: (_, _) => 'Текущий план временно недоступен',
              ),
              style: const TextStyle(color: AppColors.muted),
            ),
            const SizedBox(height: 20),
            plans.when(
              loading: () => const Center(child: CircularProgressIndicator()),
              error:
                  (_, _) => LoadFeedback(
                    title: 'Не удалось загрузить планы',
                    message: 'Проверьте соединение и повторите попытку.',
                    onRetry: () => ref.invalidate(subscriptionCatalogProvider),
                  ),
              data: _plans,
            ),
          ],
        ),
      ),
    );
  }

  Widget _plans(List<SubscriptionPlan> items) {
    if (items.isEmpty) {
      return const LoadFeedback(
        title: 'Планы не настроены',
        message: 'Обратитесь в поддержку.',
      );
    }
    final currentId =
        items.where((item) => item.isCurrent).firstOrNull?.id ?? items.first.id;
    final selectedId = _selectedPlanId ?? currentId;
    final selected = items.firstWhere((item) => item.id == selectedId);
    final canPurchase = selected.isPurchasable && !selected.isCurrent;
    return Column(
      children: [
        for (final plan in items) ...[
          _PlanCard(
            plan: plan,
            selected: selectedId == plan.id,
            onTap:
                () => setState(() {
                  _selectedPlanId = plan.id;
                  _idempotencyKey = null;
                }),
          ),
          const SizedBox(height: 12),
        ],
        if (_error != null)
          Text(
            _error!,
            style: TextStyle(color: Theme.of(context).colorScheme.error),
          ),
        if (_purchase != null) ...[
          const SizedBox(height: 10),
          Text(
            'Платёж: ${_purchase!.paymentStatus} · заказ: ${_purchase!.status}',
            style: const TextStyle(color: AppColors.muted),
          ),
          if (_purchase!.status == 'PAYMENT_PENDING')
            TextButton.icon(
              onPressed: _busy ? null : _poll,
              icon: const Icon(Icons.refresh_rounded),
              label: const Text('Обновить статус'),
            ),
        ],
        const SizedBox(height: 18),
        FilledButton(
          onPressed:
              _busy || !canPurchase ? null : () => _purchasePlan(selected),
          child: Text(
            _busy
                ? 'Проверяем…'
                : (selected.isCurrent
                    ? 'Текущий план'
                    : 'Перейти к защищённой оплате'),
          ),
        ),
        if (!canPurchase && !selected.isCurrent && selected.code != 'FREE')
          const Padding(
            padding: EdgeInsets.only(top: 8),
            child: Text(
              'Покупка пока не настроена администратором.',
              style: TextStyle(color: AppColors.muted, fontSize: 12),
            ),
          ),
        const SizedBox(height: 10),
        const Text(
          'Цена и срок определяются сервером. Карта вводится только на странице провайдера.',
          textAlign: TextAlign.center,
          style: TextStyle(color: AppColors.muted, fontSize: 12),
        ),
      ],
    );
  }
}

class _PlanCard extends StatelessWidget {
  const _PlanCard({
    required this.plan,
    required this.selected,
    required this.onTap,
  });
  final SubscriptionPlan plan;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Material(
    color: Colors.white,
    borderRadius: BorderRadius.circular(22),
    child: InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(22),
      child: Container(
        padding: const EdgeInsets.all(18),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(22),
          border: Border.all(
            color: selected ? AppColors.primary : AppColors.border,
            width: 1.5,
          ),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(
              plan.isCurrent
                  ? Icons.check_circle_rounded
                  : (selected
                      ? Icons.radio_button_checked
                      : Icons.radio_button_off),
              color: plan.isCurrent ? AppColors.success : AppColors.primary,
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    plan.name,
                    style: const TextStyle(
                      fontSize: 20,
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                  Text(
                    plan.description,
                    style: const TextStyle(color: AppColors.muted),
                  ),
                  const SizedBox(height: 8),
                  Text(
                    '${plan.includedWashCount} моек · ${plan.priceLabel}',
                    style: const TextStyle(fontWeight: FontWeight.w700),
                  ),
                  if (plan.isCurrent)
                    const Text(
                      'Текущий план',
                      style: TextStyle(color: AppColors.success),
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
