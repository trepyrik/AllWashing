import 'dart:async';

import 'package:all_washing_mobile/features/payments/application/payment_controller.dart';
import 'package:all_washing_mobile/features/payments/data/payment_repository.dart';
import 'package:all_washing_mobile/features/payments/domain/payment_models.dart';
import 'package:all_washing_mobile/features/payments/presentation/payment_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('card checkout shows one method and supported brands', (
    tester,
  ) async {
    final gateway = FakePaymentGateway();
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: PaymentCheckout(
            stationId: 'station',
            gateway: gateway,
            launcher: FakeLauncher(),
            recoveryStore: MemoryPaymentStore(),
          ),
        ),
      ),
    );
    await tester.pump();
    expect(find.text('Оплатить картой'), findsOneWidget);
    expect(find.textContaining('Visa'), findsOneWidget);
    expect(find.textContaining('Mastercard'), findsOneWidget);
    expect(find.textContaining('BELKART'), findsOneWidget);
    expect(find.byType(TextField), findsNothing);
  });

  testWidgets(
    'double tap creates only one logical payment and opens checkout',
    (tester) async {
      final completer = Completer<Payment>();
      final gateway = FakePaymentGateway(createCompleter: completer);
      final launcher = FakeLauncher();
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: PaymentCheckout(
              stationId: 'station',
              gateway: gateway,
              launcher: launcher,
              recoveryStore: MemoryPaymentStore(),
            ),
          ),
        ),
      );
      await tester.pump();
      await tester.tap(find.text('Оплатить картой'));
      await tester.tap(find.text('Оплатить картой'));
      expect(gateway.createCalls, 1);
      completer.complete(payment('CUSTOMER_ACTION_REQUIRED'));
      await tester.pump();
      expect(launcher.opened, ['https://checkout.example/payment']);
    },
  );

  test('retry reuses idempotency key', () async {
    final gateway = FakePaymentGateway(failFirstCreate: true);
    final controller = PaymentController(
      gateway: gateway,
      launcher: FakeLauncher(),
      recoveryStore: MemoryPaymentStore(),
    );
    await controller.reserve('station');
    await controller.pay(500);
    final firstKey = controller.idempotencyKey;
    await controller.pay(500);
    expect(gateway.keys, [firstKey, firstKey]);
  });

  test('backend states map without false success', () {
    expect(paymentOutcome('AUTHORIZED'), PaymentOutcome.startingWash);
    expect(paymentOutcome('PAID'), PaymentOutcome.success);
    expect(paymentOutcome('CANCELLED'), PaymentOutcome.cancelled);
    expect(paymentOutcome('FAILED'), PaymentOutcome.failed);
    expect(paymentOutcome('MANUAL_REVIEW'), PaymentOutcome.review);
  });

  test(
    'checkout return queries backend and does not trust return flags',
    () async {
      final gateway = FakePaymentGateway(statuses: [payment('AUTHORIZED')]);
      final store = MemoryPaymentStore()..paymentId = 'payment';
      final controller = PaymentController(
        gateway: gateway,
        launcher: FakeLauncher(),
        recoveryStore: store,
        pollDelays: const [],
      );
      await controller.recover();
      expect(controller.payment!.status, 'AUTHORIZED');
      expect(
        paymentOutcome(controller.payment!.status),
        isNot(PaymentOutcome.success),
      );
    },
  );

  test('bounded polling timeout remains non-failed', () async {
    final gateway = FakePaymentGateway(
      statuses: [
        payment('AUTHORIZATION_PENDING'),
        payment('AUTHORIZATION_PENDING'),
      ],
    );
    final store = MemoryPaymentStore()..paymentId = 'payment';
    final controller = PaymentController(
      gateway: gateway,
      launcher: FakeLauncher(),
      recoveryStore: store,
      pollDelays: const [Duration.zero, Duration.zero],
      delay: (_) async {},
    );
    await controller.poll();
    expect(controller.pollingTimedOut, isTrue);
    expect(controller.payment!.status, 'AUTHORIZATION_PENDING');
  });

  test('restart recovery reads safe persisted payment id', () async {
    final gateway = FakePaymentGateway(statuses: [payment('PAID')]);
    final store = MemoryPaymentStore()..paymentId = 'payment';
    final controller = PaymentController(
      gateway: gateway,
      launcher: FakeLauncher(),
      recoveryStore: store,
    );
    await controller.recover();
    expect(controller.payment!.status, 'PAID');
    expect(store.paymentId, isNull);
  });
}

Payment payment(String status) => Payment(
  id: 'payment',
  status: status,
  amountMinor: 500,
  cardAmountMinor: 500,
  currency: 'BYN',
  checkoutUrl: 'https://checkout.example/payment',
);

class FakePaymentGateway implements PaymentGateway {
  FakePaymentGateway({
    this.createCompleter,
    this.failFirstCreate = false,
    List<Payment>? statuses,
  }) : statuses = statuses ?? [];
  final Completer<Payment>? createCompleter;
  final bool failFirstCreate;
  final List<Payment> statuses;
  int createCalls = 0;
  final List<String> keys = [];
  @override
  Future<Reservation> reserveStation(String stationId) async =>
      const Reservation(
        id: 'reservation',
        stationId: 'station',
        status: 'ACTIVE',
        allowedAmountsMinor: [500, 1000],
      );
  @override
  Future<Payment> createPayment({
    required String reservationId,
    required int amountMinor,
    required String idempotencyKey,
  }) {
    createCalls++;
    keys.add(idempotencyKey);
    if (failFirstCreate && createCalls == 1) {
      return Future.error(Exception('timeout'));
    }
    return createCompleter?.future ??
        Future.value(payment('CUSTOMER_ACTION_REQUIRED'));
  }

  @override
  Future<Payment> getPayment(String paymentId) async =>
      statuses.isEmpty
          ? payment('AUTHORIZATION_PENDING')
          : statuses.removeAt(0);
}

class FakeLauncher implements CheckoutLauncher {
  final List<String> opened = [];
  @override
  Future<bool> open(String checkoutUrl) async {
    opened.add(checkoutUrl);
    return true;
  }
}

class MemoryPaymentStore implements PaymentRecoveryStore {
  String? paymentId;
  @override
  Future<void> savePendingPayment(String paymentId) async =>
      this.paymentId = paymentId;
  @override
  Future<String?> readPendingPayment() async => paymentId;
  @override
  Future<void> clearPendingPayment() async => paymentId = null;
}
