import 'package:all_washing_mobile/core/auth/auth_gate.dart';
import 'package:all_washing_mobile/core/theme/app_theme.dart';
import 'package:all_washing_mobile/features/payments/data/payment_repository.dart';
import 'package:all_washing_mobile/features/payments/domain/payment_models.dart';
import 'package:all_washing_mobile/features/top_up/application/top_up_controller.dart';
import 'package:all_washing_mobile/features/top_up/data/top_up_repository.dart';
import 'package:all_washing_mobile/features/top_up/domain/top_up_models.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

class ActiveSessionScreen extends ConsumerWidget {
  const ActiveSessionScreen({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) => Scaffold(
    appBar: AppBar(title: const Text('Активная мойка')),
    body: AuthGate(
      child: ActiveSessionContent(
        gateway: ref.read(topUpRepositoryProvider),
        launcher: ref.read(checkoutLauncherProvider),
        recoveryStore: ref.read(topUpRecoveryStoreProvider),
      ),
    ),
  );
}

class ActiveSessionContent extends StatefulWidget {
  const ActiveSessionContent({
    required this.gateway,
    required this.launcher,
    required this.recoveryStore,
    this.controller,
    super.key,
  });
  final TopUpGateway gateway;
  final CheckoutLauncher launcher;
  final TopUpRecoveryStore recoveryStore;
  final TopUpController? controller;
  @override
  State<ActiveSessionContent> createState() => _ActiveSessionContentState();
}

class _ActiveSessionContentState extends State<ActiveSessionContent>
    with WidgetsBindingObserver {
  late final TopUpController _controller;
  int? _amount;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _controller =
        widget.controller ??
        TopUpController(
          gateway: widget.gateway,
          launcher: widget.launcher,
          recoveryStore: widget.recoveryStore,
        );
    _controller.addListener(_changed);
    _controller.load();
  }

  void _changed() {
    if (_amount == null &&
        _controller.options?.amountsMinor.isNotEmpty == true) {
      _amount = _controller.options!.amountsMinor.first;
    }
    if (mounted) setState(() {});
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && _controller.topUp != null) {
      _controller.poll();
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _controller.removeListener(_changed);
    if (widget.controller == null) _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_controller.busy && _controller.session == null) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_controller.noActiveSession) {
      return _message(
        Icons.local_car_wash_outlined,
        'Нет активной мойки',
        'Начните мойку, чтобы пополнить её баланс.',
      );
    }
    if (_controller.error != null && _controller.session == null) {
      return _message(
        Icons.cloud_off_outlined,
        'Не удалось загрузить мойку',
        _controller.error!,
      );
    }
    final session = _controller.session;
    if (session == null) return const SizedBox.shrink();
    final topUp = _controller.topUp;
    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        Text(
          'Пост ${session.station.number}',
          style: const TextStyle(fontSize: 25, fontWeight: FontWeight.w800),
        ),
        const SizedBox(height: 6),
        Text(
          'Остаток: ${moneyLabel(session.remainingCreditMinor, session.currency)}',
          style: const TextStyle(fontSize: 18),
        ),
        const SizedBox(height: 22),
        if (topUp != null)
          _topUpStatus(topUp)
        else ...[
          const Text(
            'Пополнить',
            style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 6),
          const Text(
            'Банковская карта · Visa · Mastercard · BELKART',
            style: TextStyle(color: AppColors.muted),
          ),
          const SizedBox(height: 14),
          if (_controller.options != null)
            Wrap(
              spacing: 8,
              children: [
                for (final amount in _controller.options!.amountsMinor)
                  ChoiceChip(
                    label: Text(
                      moneyLabel(amount, _controller.options!.currency),
                    ),
                    selected: _amount == amount,
                    onSelected:
                        _controller.busy
                            ? null
                            : (_) => setState(() => _amount = amount),
                  ),
              ],
            ),
          const SizedBox(height: 18),
          FilledButton.icon(
            onPressed:
                !session.canTopUp ||
                        _controller.busy ||
                        _controller.activeTopUpConflict ||
                        _amount == null
                    ? null
                    : () => _controller.create(_amount!),
            icon: const Icon(Icons.add_card_rounded),
            label: Text(_controller.busy ? 'Открываем…' : 'Пополнить картой'),
          ),
          if (!session.canTopUp)
            const Padding(
              padding: EdgeInsets.only(top: 10),
              child: Text('Завершённую или неактивную мойку пополнить нельзя.'),
            ),
          if (_controller.activeTopUpConflict)
            const Padding(
              padding: EdgeInsets.only(top: 10),
              child: Text(
                'Для этой мойки уже обрабатывается пополнение. Обновите статус.',
              ),
            ),
        ],
      ],
    );
  }

  Widget _topUpStatus(SessionTopUp topUp) {
    final terminal = isTopUpTerminal(topUp.status);
    final success = topUpOutcome(topUp.status) == TopUpOutcome.success;
    return Column(
      children: [
        Icon(
          success ? Icons.check_circle_rounded : Icons.hourglass_top_rounded,
          size: 54,
          color: success ? AppColors.success : AppColors.primary,
        ),
        const SizedBox(height: 12),
        Text(
          topUpStatusLabel(topUp.status),
          textAlign: TextAlign.center,
          style: const TextStyle(fontSize: 21, fontWeight: FontWeight.w800),
        ),
        if (_controller.pollingTimedOut)
          const Padding(
            padding: EdgeInsets.only(top: 12),
            child: Text(
              'Пополнение всё ещё обрабатывается. Вы можете обновить статус.',
              textAlign: TextAlign.center,
            ),
          ),
        if (!terminal)
          Padding(
            padding: const EdgeInsets.only(top: 18),
            child: FilledButton.icon(
              onPressed: _controller.busy ? null : _controller.poll,
              icon: const Icon(Icons.refresh_rounded),
              label: const Text('Обновить статус'),
            ),
          ),
      ],
    );
  }

  Widget _message(IconData icon, String title, String message) => Center(
    child: Padding(
      padding: const EdgeInsets.all(24),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 52, color: AppColors.muted),
          const SizedBox(height: 12),
          Text(
            title,
            style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w800),
          ),
          const SizedBox(height: 6),
          Text(message, textAlign: TextAlign.center),
        ],
      ),
    ),
  );
}
