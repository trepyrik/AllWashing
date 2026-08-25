import 'dart:async';

import 'package:all_washing_mobile/core/auth/auth_gate.dart';
import 'package:all_washing_mobile/core/auth/auth_repository.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';

class FakeAuthRepository extends AuthRepository {
  FakeAuthRepository({this.pendingRequest})
    : super(Dio(), const FlutterSecureStorage());

  final Completer<void>? pendingRequest;
  int requestCount = 0;
  String? requestedPhone;

  @override
  Future<bool> hasSession() async => false;

  @override
  Future<void> requestCode(String phone) {
    requestCount++;
    requestedPhone = phone;
    return pendingRequest?.future ?? Future<void>.value();
  }
}

Widget testApp(FakeAuthRepository repository) => ProviderScope(
  overrides: [authRepositoryProvider.overrideWithValue(repository)],
  child: MaterialApp(
    builder:
        (context, child) => AuthGate(child: child ?? const SizedBox.shrink()),
    home: const Scaffold(body: Text('Authenticated application')),
  ),
);

void main() {
  testWidgets('unauthenticated login is a complete Material screen', (
    tester,
  ) async {
    await tester.pumpWidget(testApp(FakeAuthRepository()));
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.byType(Scaffold), findsOneWidget);
    expect(find.byType(TextField), findsOneWidget);
    expect(find.text('Номер телефона'), findsOneWidget);
    expect(find.text('Получить код'), findsOneWidget);
    expect(find.text('По телефону'), findsOneWidget);
    expect(find.text('Логин и пароль'), findsOneWidget);
    await tester.tap(find.byKey(const Key('login-phone')));
    await tester.pump();
    expect(tester.takeException(), isNull);
  });

  testWidgets('phone submission requests OTP once while request is pending', (
    tester,
  ) async {
    final pendingRequest = Completer<void>();
    final repository = FakeAuthRepository(pendingRequest: pendingRequest);
    await tester.pumpWidget(testApp(repository));
    await tester.pumpAndSettle();

    await tester.enterText(
      find.byKey(const Key('login-phone')),
      '+375 29 111-11-11',
    );
    await tester.tap(find.text('Получить код'));
    await tester.pump();
    expect(repository.requestCount, 1);
    expect(repository.requestedPhone, '+375 29 111-11-11');

    await tester.tap(find.text('Подождите…'));
    await tester.pump();
    expect(repository.requestCount, 1);

    pendingRequest.complete();
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(find.byType(TextField), findsNWidgets(2));
    expect(find.text('Войти'), findsOneWidget);
  });

  testWidgets('password tab exposes recovery and registration', (tester) async {
    await tester.pumpWidget(testApp(FakeAuthRepository()));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Логин и пароль'));
    await tester.pumpAndSettle();

    expect(find.text('Логин'), findsOneWidget);
    expect(find.text('Пароль'), findsOneWidget);
    expect(find.text('Забыли пароль?'), findsOneWidget);
    expect(find.text('Нет аккаунта? Зарегистрироваться'), findsOneWidget);
  });
}
