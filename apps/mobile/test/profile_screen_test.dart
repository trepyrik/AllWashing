import 'package:all_washing_mobile/core/api/api_client.dart';
import 'package:all_washing_mobile/core/auth/auth_repository.dart';
import 'package:all_washing_mobile/features/profile/presentation/profile_screen.dart';
import 'package:all_washing_mobile/features/subscriptions/data/subscription_repository.dart';
import 'package:all_washing_mobile/features/subscriptions/domain/subscription_models.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';

class ProfileAuthRepository extends AuthRepository {
  ProfileAuthRepository() : super(Dio(), const FlutterSecureStorage());

  int logoutCount = 0;

  @override
  Future<Map<String, dynamic>> getProfile() async => {
    'username': 'ada_lovelace',
    'first_name': 'Ada',
    'last_name': 'Lovelace',
    'phone': '+375291234567',
    'email': 'ada@example.test',
    'phone_verified_at': '2026-08-25T00:00:00Z',
    'email_verified_at': '2026-08-25T00:00:00Z',
  };

  @override
  Future<void> logout() async {
    logoutCount++;
  }
}

class ProfileSubscriptionRepository extends SubscriptionRepository {
  ProfileSubscriptionRepository() : super(Dio());

  @override
  Future<CurrentSubscription> current() async =>
      const CurrentSubscription(code: 'FREE', name: 'Free');
}

void main() {
  testWidgets('profile shows verified account and logout reaches repository', (
    tester,
  ) async {
    final auth = ProfileAuthRepository();
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          authRepositoryProvider.overrideWithValue(auth),
          subscriptionRepositoryProvider.overrideWithValue(
            ProfileSubscriptionRepository(),
          ),
          backendHealthProvider.overrideWith((ref) async => true),
        ],
        child: const MaterialApp(home: Scaffold(body: ProfileScreen())),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Ada Lovelace'), findsOneWidget);
    expect(find.text('@ada_lovelace'), findsOneWidget);
    expect(find.text('Подписка: FREE'), findsOneWidget);
    expect(find.text('+375291234567'), findsOneWidget);
    expect(find.text('ada@example.test'), findsOneWidget);

    await tester.drag(find.byType(ListView), const Offset(0, -1000));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Выйти'));
    await tester.pumpAndSettle();

    expect(auth.logoutCount, 1);
    expect(tester.takeException(), isNull);
  });
}
