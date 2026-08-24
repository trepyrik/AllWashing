import 'package:all_washing_mobile/core/api/api_client.dart';
import 'package:all_washing_mobile/core/auth/token_store.dart';
import 'package:all_washing_mobile/core/config/environment.dart';
import 'package:all_washing_mobile/features/payments/domain/payment_models.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:url_launcher/url_launcher.dart';

abstract interface class PaymentGateway {
  Future<Reservation> reserveStation(String stationId);
  Future<Payment> createPayment({
    required String reservationId,
    required int amountMinor,
    required String idempotencyKey,
  });
  Future<Payment> getPayment(String paymentId);
}

class PaymentRepository implements PaymentGateway {
  const PaymentRepository(this._dio);
  final Dio _dio;

  @override
  Future<Reservation> reserveStation(String stationId) async {
    final response = await _dio.post<Map<String, dynamic>>(
      '/api/v1/stations/$stationId/reservations',
    );
    return Reservation.fromJson(response.data!);
  }

  @override
  Future<Payment> createPayment({
    required String reservationId,
    required int amountMinor,
    required String idempotencyKey,
  }) async {
    final response = await _dio.post<Map<String, dynamic>>(
      '/api/v1/payments',
      data: {
        'reservation_id': reservationId,
        'amount_minor': amountMinor,
        'bonus_amount_minor': 0,
        'payment_method': 'BANK_CARD',
        'save_card': false,
      },
      options: Options(headers: {'Idempotency-Key': idempotencyKey}),
    );
    return Payment.fromJson(response.data!);
  }

  @override
  Future<Payment> getPayment(String paymentId) async {
    final response = await _dio.get<Map<String, dynamic>>(
      '/api/v1/payments/$paymentId',
    );
    return Payment.fromJson(response.data!);
  }
}

final paymentRepositoryProvider = Provider<PaymentGateway>(
  (ref) => PaymentRepository(ref.read(apiClientProvider)),
);

abstract interface class CheckoutLauncher {
  Future<bool> open(String checkoutUrl);
}

class ExternalCheckoutLauncher implements CheckoutLauncher {
  const ExternalCheckoutLauncher();
  @override
  Future<bool> open(String checkoutUrl) {
    final checkoutUri = Uri.parse(checkoutUrl);
    final resolvedUri =
        checkoutUri.hasScheme
            ? checkoutUri
            : Uri.parse(Environment.apiBaseUrl).resolveUri(checkoutUri);
    return launchUrl(resolvedUri, mode: LaunchMode.externalApplication);
  }
}

final checkoutLauncherProvider = Provider<CheckoutLauncher>(
  (ref) => const ExternalCheckoutLauncher(),
);

abstract interface class PaymentRecoveryStore {
  Future<void> savePendingPayment(String paymentId);
  Future<String?> readPendingPayment();
  Future<void> clearPendingPayment();
}

class SecurePaymentRecoveryStore implements PaymentRecoveryStore {
  const SecurePaymentRecoveryStore(this._storage);
  static const _key = 'allwashing.pending_payment_id';
  final FlutterSecureStorage _storage;

  @override
  Future<void> savePendingPayment(String paymentId) =>
      _storage.write(key: _key, value: paymentId);
  @override
  Future<String?> readPendingPayment() => _storage.read(key: _key);
  @override
  Future<void> clearPendingPayment() => _storage.delete(key: _key);
}

final paymentRecoveryStoreProvider = Provider<PaymentRecoveryStore>((ref) {
  return SecurePaymentRecoveryStore(ref.read(secureStorageProvider));
});
