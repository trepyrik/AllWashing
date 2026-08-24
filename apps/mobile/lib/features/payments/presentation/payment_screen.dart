import 'package:all_washing_mobile/core/auth/auth_gate.dart';
import 'package:all_washing_mobile/core/theme/app_theme.dart';
import 'package:all_washing_mobile/features/payments/application/payment_controller.dart';
import 'package:all_washing_mobile/features/payments/data/payment_repository.dart';
import 'package:all_washing_mobile/features/payments/domain/payment_models.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

class PaymentScreen extends ConsumerWidget {
  const PaymentScreen({required this.stationId, super.key});
  final String stationId;

  @override
  Widget build(BuildContext context, WidgetRef ref) => Scaffold(
    appBar: AppBar(title: const Text('Оплата мойки')),
    body: AuthGate(
      child: PaymentCheckout(
        stationId: stationId,
        gateway: ref.read(paymentRepositoryProvider),
        launcher: ref.read(checkoutLauncherProvider),
        recoveryStore: ref.read(paymentRecoveryStoreProvider),
      ),
    ),
  );
}

class PaymentStatusScreen extends ConsumerWidget {
  const PaymentStatusScreen({required this.paymentId, super.key});
  final String paymentId;

  @override
  Widget build(BuildContext context, WidgetRef ref) => Scaffold(
    appBar: AppBar(title: const Text('Статус оплаты')),
    body: AuthGate(
      child: PaymentCheckout(
        paymentId: paymentId,
        gateway: ref.read(paymentRepositoryProvider),
        launcher: ref.read(checkoutLauncherProvider),
        recoveryStore: ref.read(paymentRecoveryStoreProvider),
      ),
    ),
  );
}

class PaymentCheckout extends StatefulWidget {
  const PaymentCheckout({
    required this.gateway,
    required this.launcher,
    required this.recoveryStore,
    this.stationId,
    this.paymentId,
    this.controller,
    super.key,
  }) : assert(stationId != null || paymentId != null || controller != null);

  final String? stationId;
  final String? paymentId;
  final PaymentGateway gateway;
  final CheckoutLauncher launcher;
  final PaymentRecoveryStore recoveryStore;
  final PaymentController? controller;

  @override
  State<PaymentCheckout> createState() => _PaymentCheckoutState();
}

class _PaymentCheckoutState extends State<PaymentCheckout>
    with WidgetsBindingObserver {
  late final PaymentController _controller;
  int? _selectedAmount;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _controller =
        widget.controller ??
        PaymentController(
          gateway: widget.gateway,
          launcher: widget.launcher,
          recoveryStore: widget.recoveryStore,
        );
    _controller.addListener(_changed);
    final paymentId = widget.paymentId;
    if (paymentId != null) {
      _controller.recover(paymentId);
    } else {
      _controller.reserve(widget.stationId!);
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && _controller.payment != null) {
      _controller.poll();
    }
  }

  void _changed() {
    final amounts = _controller.reservation?.allowedAmountsMinor;
    if (_selectedAmount == null && amounts?.isNotEmpty == true) {
      _selectedAmount = amounts!.first;
    }
    if (mounted) setState(() {});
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
    final payment = _controller.payment;
    if (payment != null) return _status(payment);
    final reservation = _controller.reservation;

    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        const Icon(
          Icons.credit_card_rounded,
          color: AppColors.primary,
          size: 52,
        ),
        const SizedBox(height: 14),
        const Text(
          'Банковская карта',
          style: TextStyle(fontSize: 25, fontWeight: FontWeight.w800),
          textAlign: TextAlign.center,
        ),
        const SizedBox(height: 8),
        const Text(
          'Visa  •  Mastercard  •  BELKART',
          textAlign: TextAlign.center,
          style: TextStyle(fontWeight: FontWeight.w700),
        ),
        const SizedBox(height: 8),
        const Text(
          'Данные карты вводятся только на защищённой странице bePaid.',
          textAlign: TextAlign.center,
          style: TextStyle(color: AppColors.muted),
        ),
        const SizedBox(height: 24),
        if (reservation != null) ...[
          const Text(
            'Сумма',
            style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 10),
          Wrap(
            spacing: 8,
            children: [
              for (final amount in reservation.allowedAmountsMinor)
                ChoiceChip(
                  label: Text(moneyLabel(amount, 'BYN')),
                  selected: _selectedAmount == amount,
                  onSelected:
                      _controller.busy
                          ? null
                          : (_) => setState(() => _selectedAmount = amount),
                ),
            ],
          ),
          const SizedBox(height: 22),
          FilledButton.icon(
            onPressed:
                _controller.busy || _selectedAmount == null
                    ? null
                    : () => _controller.pay(_selectedAmount!),
            icon: const Icon(Icons.open_in_new_rounded),
            label: Text(_controller.busy ? 'Открываем…' : 'Оплатить картой'),
          ),
        ] else if (_controller.busy)
          const Center(child: CircularProgressIndicator()),
        if (_controller.error != null) ...[
          const SizedBox(height: 12),
          Text(
            _controller.error!,
            textAlign: TextAlign.center,
            style: TextStyle(color: Theme.of(context).colorScheme.error),
          ),
          const SizedBox(height: 8),
          OutlinedButton(
            onPressed:
                _controller.busy
                    ? null
                    : () => _controller.reserve(widget.stationId!),
            child: const Text('Повторить'),
          ),
        ],
      ],
    );
  }

  Widget _status(Payment payment) {
    final success = paymentOutcome(payment.status) == PaymentOutcome.success;
    final terminal = isPaymentTerminal(payment.status);
    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        Icon(
          success ? Icons.check_circle_rounded : Icons.hourglass_top_rounded,
          size: 58,
          color: success ? AppColors.success : AppColors.primary,
        ),
        const SizedBox(height: 14),
        Text(
          paymentStatusLabel(payment.status),
          textAlign: TextAlign.center,
          style: const TextStyle(fontSize: 23, fontWeight: FontWeight.w800),
        ),
        const SizedBox(height: 8),
        Text(
          moneyLabel(payment.amountMinor, payment.currency),
          textAlign: TextAlign.center,
        ),
        if (_controller.pollingTimedOut) ...[
          const SizedBox(height: 16),
          const Text(
            'Платёж всё ещё обрабатывается. Вы можете обновить статус.',
            textAlign: TextAlign.center,
          ),
        ],
        const SizedBox(height: 22),
        if (!terminal)
          FilledButton.icon(
            onPressed: _controller.busy ? null : _controller.poll,
            icon: const Icon(Icons.refresh_rounded),
            label: Text(_controller.busy ? 'Проверяем…' : 'Обновить статус'),
          ),
      ],
    );
  }
}
