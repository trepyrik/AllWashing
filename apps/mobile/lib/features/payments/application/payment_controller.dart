import 'dart:math';

import 'package:all_washing_mobile/features/payments/data/payment_repository.dart';
import 'package:all_washing_mobile/features/payments/domain/payment_models.dart';
import 'package:flutter/foundation.dart';

typedef Delay = Future<void> Function(Duration duration);

String newIdempotencyKey([Random? source]) {
  final random = source ?? Random.secure();
  final bytes = List<int>.generate(16, (_) => random.nextInt(256));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  String hex(int value) => value.toRadixString(16).padLeft(2, '0');
  final value = bytes.map(hex).join();
  return '${value.substring(0, 8)}-${value.substring(8, 12)}-${value.substring(12, 16)}-${value.substring(16, 20)}-${value.substring(20)}';
}

class PaymentController extends ChangeNotifier {
  PaymentController({
    required this.gateway,
    required this.launcher,
    required this.recoveryStore,
    this.delay = _delay,
    this.pollDelays = const [
      Duration(seconds: 1),
      Duration(seconds: 2),
      Duration(seconds: 3),
      Duration(seconds: 5),
      Duration(seconds: 8),
    ],
  });

  final PaymentGateway gateway;
  final CheckoutLauncher launcher;
  final PaymentRecoveryStore recoveryStore;
  final Delay delay;
  final List<Duration> pollDelays;

  Reservation? reservation;
  Payment? payment;
  bool busy = false;
  bool pollingTimedOut = false;
  String? error;
  String? _idempotencyKey;

  String? get idempotencyKey => _idempotencyKey;

  Future<void> reserve(String stationId) async {
    if (busy || reservation != null) return;
    await _run(
      () async => reservation = await gateway.reserveStation(stationId),
    );
  }

  Future<void> pay(int amountMinor) async {
    final currentReservation = reservation;
    if (busy || currentReservation == null) return;
    _idempotencyKey ??= newIdempotencyKey();
    await _run(() async {
      payment = await gateway.createPayment(
        reservationId: currentReservation.id,
        amountMinor: amountMinor,
        idempotencyKey: _idempotencyKey!,
      );
      await recoveryStore.savePendingPayment(payment!.id);
      final checkoutUrl = payment!.checkoutUrl;
      if (checkoutUrl == null || !await launcher.open(checkoutUrl)) {
        throw StateError('Hosted checkout could not be opened');
      }
    });
  }

  Future<void> recover([String? paymentId]) async {
    if (busy) return;
    final id =
        paymentId ?? payment?.id ?? await recoveryStore.readPendingPayment();
    if (id == null) return;
    await _run(() async => payment = await gateway.getPayment(id));
    if (payment != null && isPaymentTerminal(payment!.status)) {
      await recoveryStore.clearPendingPayment();
    }
  }

  Future<void> poll() async {
    final id = payment?.id ?? await recoveryStore.readPendingPayment();
    if (id == null || busy) return;
    pollingTimedOut = false;
    for (final wait in pollDelays) {
      await recover(id);
      final current = payment;
      if (current == null ||
          isPaymentTerminal(current.status) ||
          current.status == 'MANUAL_REVIEW') {
        return;
      }
      await delay(wait);
    }
    pollingTimedOut = true;
    notifyListeners();
  }

  Future<void> _run(Future<void> Function() operation) async {
    busy = true;
    error = null;
    notifyListeners();
    try {
      await operation();
    } catch (_) {
      error = 'Не удалось связаться с сервером. Повторите попытку.';
    } finally {
      busy = false;
      notifyListeners();
    }
  }

  static Future<void> _delay(Duration duration) =>
      Future<void>.delayed(duration);
}
