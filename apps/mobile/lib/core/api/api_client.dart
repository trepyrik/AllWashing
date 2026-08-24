import 'package:all_washing_mobile/core/config/environment.dart';
import 'package:all_washing_mobile/core/auth/token_store.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

final apiClientProvider = Provider<Dio>((ref) {
  final dio = Dio(
    BaseOptions(
      baseUrl: Environment.apiBaseUrl,
      connectTimeout: const Duration(seconds: 8),
      receiveTimeout: const Duration(seconds: 12),
      headers: const {'Accept': 'application/json'},
    ),
  );
  dio.interceptors.add(
    BearerTokenInterceptor(
      ref.read(secureStorageProvider),
      dio,
      () => ref.read(authSessionProvider.notifier).changed(),
    ),
  );
  return dio;
});

final backendHealthProvider = FutureProvider<bool>((ref) async {
  try {
    final response = await ref.read(apiClientProvider).get<dynamic>('/health');
    return response.statusCode == 200;
  } on DioException {
    return false;
  }
});
