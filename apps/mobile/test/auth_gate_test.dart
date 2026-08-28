import 'dart:async';

import 'package:all_washing_mobile/core/auth/auth_gate.dart';
import 'package:all_washing_mobile/core/auth/auth_repository.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

class FakeAuthRepository extends AuthRepository {
  FakeAuthRepository({this.pendingRequest, this.developmentCodeValue})
    : super(Dio(), const FlutterSecureStorage());

  final Completer<String?>? pendingRequest;
  final String? developmentCodeValue;
  int requestCount = 0;
  String? requestedPhone;
  int registrationCount = 0;
  int passwordLoginCount = 0;
  int passwordResetCount = 0;
  bool session = false;

  @override
  Future<bool> hasSession() async => session;

  @override
  Future<String?> requestCode(String phone) {
    requestCount++;
    requestedPhone = phone;
    return pendingRequest?.future ?? Future<String?>.value(developmentCodeValue);
  }

  @override
  Future<String?> requestRegistrationPhoneCode(String phone) async {
    requestedPhone = phone;
    return '111111';
  }

  @override
  Future<String> verifyRegistrationPhone(String phone, String code) async =>
      'registration-token';

  @override
  Future<String> requestRegistrationEmail(
    String registrationToken,
    String email,
  ) async => 'email-challenge';

  @override
  Future<String?> developmentCode(String challengeId) async => '222222';

  @override
  Future<void> verifyRegistrationEmail(
    String registrationToken,
    String challengeId,
    String code,
  ) async {}

  @override
  Future<void> register({
    required String registrationToken,
    required String username,
    required String password,
    required String firstName,
    required String lastName,
  }) async {
    registrationCount++;
    session = true;
  }

  @override
  Future<void> loginPassword(String login, String password) async {
    passwordLoginCount++;
    session = true;
  }

  @override
  Future<void> logout() async => session = false;

  @override
  Future<String> requestPasswordReset(String identifier) async {
    passwordResetCount++;
    return 'password-reset-request';
  }
}

Widget testApp(FakeAuthRepository repository) => ProviderScope(
  overrides: [authRepositoryProvider.overrideWithValue(repository)],
  child: const MaterialApp(
    home: AuthGate(
      child: Scaffold(body: Text('Authenticated application')),
    ),
  ),
);

void main() {
  testWidgets('production router shell provides auth-flow navigation', (
    tester,
  ) async {
    final repository = FakeAuthRepository();
    final router = GoRouter(
      routes: [
        GoRoute(
          path: '/',
          builder: (_, _) => const Scaffold(
            body: Text('Authenticated application'),
          ),
        ),
      ],
    );
    addTearDown(router.dispose);

    await tester.pumpWidget(
      ProviderScope(
        overrides: [authRepositoryProvider.overrideWithValue(repository)],
        child: MaterialApp.router(
          routerConfig: router,
          builder: (context, child) =>
              AuthGate(child: child ?? const SizedBox.shrink()),
        ),
      ),
    );
    await tester.pumpAndSettle();

    await tester.tap(find.text('Нет аккаунта? Зарегистрироваться'));
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.text('Создание аккаунта'), findsOneWidget);
  });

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
    final pendingRequest = Completer<String?>();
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

  testWidgets('development code is shown only when returned by backend helper', (
    tester,
  ) async {
    await tester.pumpWidget(
      testApp(FakeAuthRepository(developmentCodeValue: '123456')),
    );
    await tester.pumpAndSettle();

    await tester.tap(find.text('Получить код'));
    await tester.pump();
    await tester.pump();

    expect(find.byKey(const Key('login-development-code')), findsOneWidget);
    expect(find.text('DEV code: 123456'), findsOneWidget);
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

  testWidgets('password reset exposes and prefills a development code', (
    tester,
  ) async {
    final repository = FakeAuthRepository();
    await tester.pumpWidget(testApp(repository));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Логин и пароль'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Забыли пароль?'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'customer');
    await tester.tap(find.text('Продолжить'));
    await tester.pumpAndSettle();

    expect(repository.passwordResetCount, 1);
    expect(find.text('DEV code: 222222'), findsOneWidget);
    expect(
      tester.widget<TextField>(find.byType(TextField)).controller!.text,
      '222222',
    );
  });

  testWidgets('password login submits and enters authenticated application', (
    tester,
  ) async {
    final repository = FakeAuthRepository();
    await tester.pumpWidget(testApp(repository));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Логин и пароль'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField).at(0), 'customer');
    await tester.enterText(find.byType(TextField).at(1), 'correct horse battery staple');
    await tester.tap(find.text('Войти'));
    await tester.pumpAndSettle();

    expect(repository.passwordLoginCount, 1);
    expect(find.text('Authenticated application'), findsOneWidget);
  });

  testWidgets('registration verifies phone and email before account creation', (
    tester,
  ) async {
    final repository = FakeAuthRepository();
    await tester.pumpWidget(testApp(repository));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Нет аккаунта? Зарегистрироваться'));
    await tester.pumpAndSettle();
    final fields = find.byType(TextField);
    await tester.enterText(fields.at(0), 'Ada');
    await tester.enterText(fields.at(1), 'Lovelace');
    await tester.enterText(fields.at(2), 'ada_lovelace');
    await tester.enterText(fields.at(3), '+375291234567');
    await tester.enterText(fields.at(4), 'ada@example.test');
    await tester.enterText(fields.at(5), 'correct horse battery staple');
    await tester.enterText(fields.at(6), 'correct horse battery staple');
    await tester.drag(find.byType(ListView), const Offset(0, -800));
    await tester.pumpAndSettle();
    await tester.tap(find.byType(Checkbox));
    await tester.tap(find.text('Продолжить'));
    await tester.pumpAndSettle();

    expect(find.text('DEV code: 111111'), findsOneWidget);
    await tester.enterText(find.byType(TextField), '111111');
    await tester.tap(find.text('Продолжить'));
    await tester.pumpAndSettle();

    expect(find.text('DEV code: 222222'), findsOneWidget);
    await tester.enterText(find.byType(TextField), '222222');
    await tester.tap(find.text('Завершить'));
    await tester.pumpAndSettle();

    expect(repository.registrationCount, 1);
    expect(find.text('Authenticated application'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
