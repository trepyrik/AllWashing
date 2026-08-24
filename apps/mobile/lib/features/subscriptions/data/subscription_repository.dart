import 'package:all_washing_mobile/core/api/api_client.dart';
import 'package:all_washing_mobile/features/subscriptions/domain/subscription_models.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

class SubscriptionRepository {
  const SubscriptionRepository(this._dio);
  final Dio _dio;

  Future<List<SubscriptionPlan>> catalog() async {
    final response = await _dio.get<List<dynamic>>(
      '/api/v1/subscriptions/plans',
    );
    return (response.data ?? const [])
        .map((item) => SubscriptionPlan.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  Future<CurrentSubscription> current() async {
    final response = await _dio.get<Map<String, dynamic>>(
      '/api/v1/subscriptions/me',
    );
    return CurrentSubscription.fromJson(response.data!);
  }

  Future<SubscriptionPurchase> purchase(
    String planId,
    String idempotencyKey,
  ) async {
    final response = await _dio.post<Map<String, dynamic>>(
      '/api/v1/subscriptions/purchases',
      data: {'plan_id': planId},
      options: Options(headers: {'Idempotency-Key': idempotencyKey}),
    );
    return SubscriptionPurchase.fromJson(response.data!);
  }

  Future<SubscriptionPurchase> getPurchase(String orderId) async {
    final response = await _dio.get<Map<String, dynamic>>(
      '/api/v1/subscriptions/purchases/$orderId',
    );
    return SubscriptionPurchase.fromJson(response.data!);
  }
}

final subscriptionRepositoryProvider = Provider<SubscriptionRepository>(
  (ref) => SubscriptionRepository(ref.read(apiClientProvider)),
);

final subscriptionCatalogProvider = FutureProvider<List<SubscriptionPlan>>(
  (ref) => ref.read(subscriptionRepositoryProvider).catalog(),
);

final currentSubscriptionProvider = FutureProvider<CurrentSubscription>(
  (ref) => ref.read(subscriptionRepositoryProvider).current(),
);
