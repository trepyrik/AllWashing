import 'dart:async';

import 'package:all_washing_mobile/features/car_washes/domain/car_wash_models.dart';
import 'package:all_washing_mobile/features/payments/data/payment_repository.dart';
import 'package:all_washing_mobile/features/top_up/application/top_up_controller.dart';
import 'package:all_washing_mobile/features/top_up/data/top_up_repository.dart';
import 'package:all_washing_mobile/features/top_up/domain/top_up_models.dart';
import 'package:all_washing_mobile/features/top_up/presentation/active_session_screen.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('active session renders backend options and Top up', (
    tester,
  ) async {
    final gateway = FakeTopUpGateway();
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ActiveSessionContent(
            gateway: gateway,
            launcher: TestLauncher(),
            recoveryStore: MemoryTopUpStore(),
          ),
        ),
      ),
    );
    await tester.pump();
    expect(find.text('Пополнить'), findsOneWidget);
    expect(find.text('5 BYN'), findsOneWidget);
    expect(find.text('10 BYN'), findsOneWidget);
    expect(find.text('Пополнить картой'), findsOneWidget);
  });

  testWidgets('completed session cannot top up', (tester) async {
    final gateway = FakeTopUpGateway(sessionStatus: 'COMPLETED');
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ActiveSessionContent(
            gateway: gateway,
            launcher: TestLauncher(),
            recoveryStore: MemoryTopUpStore(),
          ),
        ),
      ),
    );
    await tester.pump();
    expect(
      tester
          .widget<FilledButton>(
            find.widgetWithText(FilledButton, 'Пополнить картой'),
          )
          .onPressed,
      isNull,
    );
  });

  test(
    'repeated tap creates once, uses stable key, and launches checkout',
    () async {
      final completer = Completer<SessionTopUp>();
      final gateway = FakeTopUpGateway(createCompleter: completer);
      final launcher = TestLauncher();
      final controller = TopUpController(
        gateway: gateway,
        launcher: launcher,
        recoveryStore: MemoryTopUpStore(),
      );
      await controller.load();
      final first = controller.create(500);
      await controller.create(500);
      expect(gateway.createCalls, 1);
      completer.complete(topUp('CUSTOMER_ACTION_REQUIRED'));
      await first;
      expect(launcher.opened, ['https://checkout.example/top-up']);
      expect(controller.idempotencyKey, gateway.keys.single);
    },
  );

  test('top-up state mapping requires SETTLED for success', () {
    expect(topUpOutcome('AUTHORIZED'), TopUpOutcome.addingCredit);
    expect(topUpOutcome('SETTLED'), TopUpOutcome.success);
    expect(topUpOutcome('CANCELLED'), TopUpOutcome.cancelled);
    expect(topUpOutcome('MANUAL_REVIEW'), TopUpOutcome.review);
  });

  test('resume recovers top-up and refreshed session credit', () async {
    final gateway = FakeTopUpGateway(statuses: [topUp('SETTLED')]);
    final store =
        MemoryTopUpStore()..pending = const PendingTopUp('session', 'top-up');
    final controller = TopUpController(
      gateway: gateway,
      launcher: TestLauncher(),
      recoveryStore: store,
    );
    await controller.load();
    expect(controller.topUp!.status, 'SETTLED');
    expect(store.pending, isNull);
  });
}

WashSession session(String status) => WashSession(
  id: 'session',
  status: status,
  station: const WashStation(id: 'station', number: 1, status: 'BUSY'),
  remainingCreditMinor: 700,
  currency: 'BYN',
);
SessionTopUp topUp(String status) => SessionTopUp(
  id: 'top-up',
  paymentId: 'payment',
  status: status,
  amountMinor: 500,
  currency: 'BYN',
  checkoutUrl: 'https://checkout.example/top-up',
);

class FakeTopUpGateway implements TopUpGateway {
  FakeTopUpGateway({
    this.sessionStatus = 'ACTIVE',
    this.createCompleter,
    List<SessionTopUp>? statuses,
  }) : statuses = statuses ?? [];
  final String sessionStatus;
  final Completer<SessionTopUp>? createCompleter;
  final List<SessionTopUp> statuses;
  int createCalls = 0;
  final List<String> keys = [];
  @override
  Future<WashSession> getActiveSession() async => session(sessionStatus);
  @override
  Future<WashSession> getSession(String sessionId) async =>
      session(sessionStatus);
  @override
  Future<TopUpOptions> getOptions(String sessionId) async =>
      const TopUpOptions(currency: 'BYN', amountsMinor: [500, 1000]);
  @override
  Future<SessionTopUp> createTopUp({
    required String sessionId,
    required int amountMinor,
    required String idempotencyKey,
  }) {
    createCalls++;
    keys.add(idempotencyKey);
    return createCompleter?.future ??
        Future.value(topUp('CUSTOMER_ACTION_REQUIRED'));
  }

  @override
  Future<SessionTopUp> getTopUp(String sessionId, String topUpId) async =>
      statuses.isEmpty ? topUp('AUTHORIZED') : statuses.removeAt(0);
}

class TestLauncher implements CheckoutLauncher {
  final List<String> opened = [];
  @override
  Future<bool> open(String checkoutUrl) async {
    opened.add(checkoutUrl);
    return true;
  }
}

class MemoryTopUpStore implements TopUpRecoveryStore {
  PendingTopUp? pending;
  @override
  Future<void> save(PendingTopUp pending) async => this.pending = pending;
  @override
  Future<PendingTopUp?> read() async => pending;
  @override
  Future<void> clear() async => pending = null;
}
