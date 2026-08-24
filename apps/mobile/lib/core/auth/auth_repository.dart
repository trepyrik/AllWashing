import 'package:all_washing_mobile/core/api/api_client.dart';
import 'package:all_washing_mobile/core/auth/token_store.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

class AuthRepository {
  const AuthRepository(this._dio, this._storage);

  final Dio _dio;
  final FlutterSecureStorage _storage;

  Future<bool> hasSession() async =>
      (await _storage.read(key: accessTokenKey))?.isNotEmpty ?? false;

  Future<void> requestCode(String phone) async {
    await _dio.post<void>('/api/v1/auth/request-code', data: {'phone': phone});
  }

  Future<void> verifyCode(String phone, String code) async {
    final response = await _dio.post<Map<String, dynamic>>(
      '/api/v1/auth/verify-code',
      data: {'phone': phone, 'code': code},
    );
    final data = response.data!;
    await _storage.write(
      key: accessTokenKey,
      value: data['access_token'] as String,
    );
    await _storage.write(
      key: refreshTokenKey,
      value: data['refresh_token'] as String,
    );
  }

  Future<void> clearSession() async {
    await _storage.delete(key: accessTokenKey);
    await _storage.delete(key: refreshTokenKey);
  }

  Future<Map<String, dynamic>> getProfile() async {
    final response = await _dio.get<Map<String, dynamic>>('/api/v1/users/me');
    return response.data!;
  }

  Future<void> logout() async {
    final refreshToken = await _storage.read(key: refreshTokenKey);
    try {
      await _dio.post<void>(
        '/api/v1/auth/logout',
        data: refreshToken == null ? null : {'refresh_token': refreshToken},
      );
    } finally {
      await clearSession();
    }
  }
}

final authRepositoryProvider = Provider<AuthRepository>((ref) {
  return AuthRepository(
    ref.read(apiClientProvider),
    ref.read(secureStorageProvider),
  );
});

final authProfileProvider = FutureProvider<Map<String, dynamic>>(
  (ref) => ref.read(authRepositoryProvider).getProfile(),
);
