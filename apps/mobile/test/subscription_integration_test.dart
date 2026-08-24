import 'package:all_washing_mobile/features/payments/data/payment_repository.dart';
import 'package:all_washing_mobile/features/subscriptions/data/subscription_repository.dart';
import 'package:all_washing_mobile/features/subscriptions/domain/subscription_models.dart';
import 'package:all_washing_mobile/features/subscriptions/presentation/subscription_screen.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

const free = SubscriptionPlan(
  id: 'free',
  code: 'FREE',
  name: 'Free',
  description: 'Configured entry network',
  priceMinor: 0,
  currency: 'BYN',
  durationDays: 30,
  isActive: true,
  isCurrent: true,
  isPurchasable: false,
  includedWashCount: 2,
);

const plus = SubscriptionPlan(
  id: 'plus',
  code: 'PLUS',
  name: 'Plus',
  description: 'Expanded network',
  priceMinor: 2990,
  currency: 'BYN',
  durationDays: 30,
  isActive: true,
  isCurrent: false,
  isPurchasable: true,
  includedWashCount: 5,
);

class FakeSubscriptions extends SubscriptionRepository {
  FakeSubscriptions({this.finalStatus = 'ACTIVE'}) : super(Dio());
  final String finalStatus;
  int purchases = 0;
  String? selectedPlan;

  @override
  Future<List<SubscriptionPlan>> catalog() async => [free, plus];

  @override
  Future<CurrentSubscription> current() async =>
      const CurrentSubscription(code: 'FREE', name: 'Free');

  @override
  Future<SubscriptionPurchase> purchase(
    String planId,
    String idempotencyKey,
  ) async {
    purchases++;
    selectedPlan = planId;
    return const SubscriptionPurchase(
      orderId: 'order',
      paymentId: 'payment',
      status: 'PAYMENT_PENDING',
      paymentStatus: 'CUSTOMER_ACTION_REQUIRED',
      amountMinor: 2990,
      currency: 'BYN',
      checkoutUrl: 'https://checkout.example.test/hosted',
    );
  }

  @override
  Future<SubscriptionPurchase> getPurchase(String orderId) async =>
      SubscriptionPurchase(
        orderId: 'order',
        paymentId: 'payment',
        status: finalStatus,
        paymentStatus: finalStatus == 'ACTIVE' ? 'PAID' : 'FAILED',
        amountMinor: 2990,
        currency: 'BYN',
      );
}

class FakeLauncher implements CheckoutLauncher {
  String? opened;
  @override
  Future<bool> open(String checkoutUrl) async {
    opened = checkoutUrl;
    return true;
  }
}

void main() {
  testWidgets('catalog is server-backed and upgrade opens hosted checkout', (
    tester,
  ) async {
    final repository = FakeSubscriptions();
    final launcher = FakeLauncher();
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          subscriptionRepositoryProvider.overrideWithValue(repository),
          checkoutLauncherProvider.overrideWithValue(launcher),
        ],
        child: const MaterialApp(home: Scaffold(body: SubscriptionScreen())),
      ),
    );
    await tester.pump();
    expect(find.text('Free'), findsWidgets);
    expect(find.textContaining('29.90 BYN / 30 дн.'), findsOneWidget);
    await tester.tap(find.text('Plus'));
    await tester.pump();
    await tester.tap(find.text('Перейти к защищённой оплате'));
    await tester.pump();
    expect(repository.purchases, 1);
    expect(repository.selectedPlan, 'plus');
    expect(launcher.opened, 'https://checkout.example.test/hosted');
    expect(find.textContaining('CUSTOMER_ACTION_REQUIRED'), findsOneWidget);
  });

  testWidgets('polling activates plan only after backend reports PAID', (
    tester,
  ) async {
    final repository = FakeSubscriptions();
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          subscriptionRepositoryProvider.overrideWithValue(repository),
          checkoutLauncherProvider.overrideWithValue(FakeLauncher()),
        ],
        child: const MaterialApp(home: Scaffold(body: SubscriptionScreen())),
      ),
    );
    await tester.pump();
    await tester.tap(find.text('Plus'));
    await tester.pump();
    await tester.tap(find.text('Перейти к защищённой оплате'));
    await tester.pump();
    await tester.tap(find.text('Обновить статус'));
    await tester.pump();
    expect(find.textContaining('заказ: ACTIVE'), findsOneWidget);
  });

  testWidgets('failed purchase remains failed and never appears active', (
    tester,
  ) async {
    final repository = FakeSubscriptions(finalStatus: 'FAILED');
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          subscriptionRepositoryProvider.overrideWithValue(repository),
          checkoutLauncherProvider.overrideWithValue(FakeLauncher()),
        ],
        child: const MaterialApp(home: Scaffold(body: SubscriptionScreen())),
      ),
    );
    await tester.pump();
    await tester.tap(find.text('Plus'));
    await tester.pump();
    await tester.tap(find.text('Перейти к защищённой оплате'));
    await tester.pump();
    await tester.tap(find.text('Обновить статус'));
    await tester.pump();
    expect(find.textContaining('заказ: FAILED'), findsOneWidget);
    expect(find.textContaining('заказ: ACTIVE'), findsNothing);
  });
}
