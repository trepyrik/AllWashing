import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

const accessTokenKey = 'allwashing.access_token';
const refreshTokenKey = 'allwashing.refresh_token';

final secureStorageProvider = Provider<FlutterSecureStorage>((ref) {
  return const FlutterSecureStorage();
});

class AuthSessionNotifier extends Notifier<int> {
  @override
  int build() => 0;

  void changed() => state++;
}

final authSessionProvider = NotifierProvider<AuthSessionNotifier, int>(
  AuthSessionNotifier.new,
);

class BearerTokenInterceptor extends Interceptor {
  BearerTokenInterceptor(this._storage, this._dio, this._onSessionExpired);
  final FlutterSecureStorage _storage;
  final Dio _dio;
  final VoidCallback _onSessionExpired;
  Future<String?>? _refreshing;

  @override
  void onRequest(
    RequestOptions options,
    RequestInterceptorHandler handler,
  ) async {
    final token = await _storage.read(key: accessTokenKey);
    if (token?.isNotEmpty ?? false) {
      options.headers['Authorization'] = 'Bearer $token';
    }
    handler.next(options);
  }

  @override
  void onError(DioException err, ErrorInterceptorHandler handler) async {
    final request = err.requestOptions;
    final isAuthRequest = request.path.contains('/api/v1/auth/');
    if (err.response?.statusCode != 401 ||
        isAuthRequest ||
        request.extra['retried'] == true) {
      handler.next(err);
      return;
    }
    _refreshing ??= _refreshAccessToken();
    final accessToken = await _refreshing;
    _refreshing = null;
    if (accessToken == null) {
      await _storage.delete(key: accessTokenKey);
      await _storage.delete(key: refreshTokenKey);
      _onSessionExpired();
      handler.next(err);
      return;
    }
    request.extra['retried'] = true;
    request.headers['Authorization'] = 'Bearer $accessToken';
    try {
      handler.resolve(await _dio.fetch<dynamic>(request));
    } on DioException catch (retryError) {
      handler.next(retryError);
    }
  }

  Future<String?> _refreshAccessToken() async {
    final refreshToken = await _storage.read(key: refreshTokenKey);
    if (refreshToken == null || refreshToken.isEmpty) return null;
    final raw = Dio(_dio.options);
    try {
      final response = await raw.post<Map<String, dynamic>>(
        '/api/v1/auth/refresh',
        data: {'refresh_token': refreshToken},
      );
      final data = response.data!;
      final accessToken = data['access_token'] as String;
      await _storage.write(key: accessTokenKey, value: accessToken);
      await _storage.write(
        key: refreshTokenKey,
        value: data['refresh_token'] as String,
      );
      return accessToken;
    } on DioException {
      return null;
    }
  }
}
