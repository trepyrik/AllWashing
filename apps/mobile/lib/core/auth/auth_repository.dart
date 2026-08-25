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

  Future<String?> requestCode(String phone) async {
    final response = await _dio.post<Map<String, dynamic>>(
      '/api/v1/auth/request-code',
      data: {'phone': phone},
    );
    return _developmentCode(response.data!['challenge_id'] as String);
  }

  Future<void> verifyCode(String phone, String code) async {
    final response = await _dio.post<Map<String, dynamic>>(
      '/api/v1/auth/verify-code',
      data: {'phone': phone, 'code': code},
    );
    await _storeTokens(response.data!);
  }

  Future<void> loginPassword(String login, String password) async {
    final response = await _dio.post<Map<String, dynamic>>(
      '/api/v1/auth/login/password',
      data: {'login': login, 'password': password},
    );
    await _storeTokens(response.data!);
  }

  Future<void> _storeTokens(Map<String, dynamic> data) async {
    await _storage.write(
      key: accessTokenKey,
      value: data['access_token'] as String,
    );
    await _storage.write(
      key: refreshTokenKey,
      value: data['refresh_token'] as String,
    );
  }

  Future<String?> requestRegistrationPhoneCode(String phone) async {
    final response = await _dio.post<Map<String, dynamic>>(
      '/api/v1/auth/registration/phone/request-code',
      data: {'phone': phone},
    );
    return _developmentCode(response.data!['challenge_id'] as String);
  }

  Future<String> verifyRegistrationPhone(String phone, String code) async {
    final response = await _dio.post<Map<String, dynamic>>(
      '/api/v1/auth/registration/phone/verify',
      data: {'phone': phone, 'code': code},
    );
    return response.data!['registration_token'] as String;
  }

  Future<String> requestRegistrationEmail(
    String registrationToken,
    String email,
  ) async {
    final response = await _dio.post<Map<String, dynamic>>(
      '/api/v1/auth/registration/email/request-verification',
      data: {'registration_token': registrationToken, 'email': email},
    );
    return response.data!['challenge_id'] as String;
  }

  Future<String?> developmentCode(String challengeId) =>
      _developmentCode(challengeId);

  Future<String?> _developmentCode(String challengeId) async {
    if (!developmentAuthDiagnostics) return null;
    final response = await _dio.get<Map<String, dynamic>>(
      '/api/v1/dev/auth/challenges/$challengeId',
    );
    return response.data!['code'] as String;
  }

  Future<void> verifyRegistrationEmail(
    String registrationToken,
    String challengeId,
    String code,
  ) async {
    await _dio.post<void>(
      '/api/v1/auth/registration/email/verify',
      data: {
        'registration_token': registrationToken,
        'challenge_id': challengeId,
        'code': code,
      },
    );
  }

  Future<void> register({
    required String registrationToken,
    required String username,
    required String password,
    required String firstName,
    required String lastName,
  }) async {
    final response = await _dio.post<Map<String, dynamic>>(
      '/api/v1/auth/register',
      data: {
        'registration_token': registrationToken,
        'username': username,
        'password': password,
        'first_name': firstName,
        'last_name': lastName,
        'terms_accepted': true,
      },
    );
    await _storeTokens(response.data!);
  }

  Future<String> requestPasswordReset(String identifier) async {
    final response = await _dio.post<Map<String, dynamic>>(
      '/api/v1/auth/password/reset/request',
      data: {'identifier': identifier},
    );
    return response.data!['request_id'] as String;
  }

  Future<String> verifyPasswordReset(String requestId, String code) async {
    final response = await _dio.post<Map<String, dynamic>>(
      '/api/v1/auth/password/reset/verify',
      data: {'request_id': requestId, 'code': code},
    );
    return response.data!['reset_token'] as String;
  }

  Future<void> completePasswordReset(
    String resetToken,
    String newPassword,
  ) async {
    await _dio.post<void>(
      '/api/v1/auth/password/reset/complete',
      data: {'reset_token': resetToken, 'new_password': newPassword},
    );
  }

  Future<Map<String, dynamic>> updateProfile({
    required String firstName,
    required String lastName,
  }) async {
    final response = await _dio.patch<Map<String, dynamic>>(
      '/api/v1/users/me',
      data: {'first_name': firstName, 'last_name': lastName},
    );
    return response.data!;
  }

  Future<String> requestEmailChange(String email) async {
    final response = await _dio.post<Map<String, dynamic>>(
      '/api/v1/users/me/email/request-change',
      data: {'email': email},
    );
    return response.data!['challenge_id'] as String;
  }

  Future<void> verifyEmailChange(String challengeId, String code) async {
    await _dio.post<void>(
      '/api/v1/users/me/email/verify-change',
      data: {'challenge_id': challengeId, 'code': code},
    );
  }

  Future<String> requestPhoneChange(String phone) async {
    final response = await _dio.post<Map<String, dynamic>>(
      '/api/v1/users/me/phone/request-change',
      data: {'phone': phone},
    );
    return response.data!['challenge_id'] as String;
  }

  Future<void> verifyPhoneChange(String challengeId, String code) async {
    await _dio.post<void>(
      '/api/v1/users/me/phone/verify-change',
      data: {'challenge_id': challengeId, 'code': code},
    );
  }

  Future<void> changePassword(String currentPassword, String newPassword) async {
    final response = await _dio.post<Map<String, dynamic>>(
      '/api/v1/auth/password/change',
      data: {
        'current_password': currentPassword,
        'new_password': newPassword,
      },
    );
    await _storeTokens(response.data!);
  }

  Future<Map<String, dynamic>> getPaymentMethodCapability() async {
    final response = await _dio.get<Map<String, dynamic>>(
      '/api/v1/payment-methods/capability',
    );
    return response.data!;
  }

  Future<List<Map<String, dynamic>>> getPaymentMethods() async {
    final response = await _dio.get<List<dynamic>>('/api/v1/payment-methods');
    return response.data!.cast<Map<String, dynamic>>();
  }

  Future<void> setDefaultPaymentMethod(String id) async {
    await _dio.put<void>('/api/v1/payment-methods/$id/default');
  }

  Future<void> unlinkPaymentMethod(String id) async {
    await _dio.delete<void>('/api/v1/payment-methods/$id');
  }

  Future<String?> beginCardLink() async {
    final response = await _dio.post<Map<String, dynamic>>(
      '/api/v1/payment-methods/link',
    );
    return response.data?['checkout_url'] as String?;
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

const developmentAuthDiagnostics = bool.fromEnvironment(
  'DEV_AUTH_DIAGNOSTICS',
  defaultValue: false,
);

final authRepositoryProvider = Provider<AuthRepository>((ref) {
  return AuthRepository(
    ref.read(apiClientProvider),
    ref.read(secureStorageProvider),
  );
});

final authProfileProvider = FutureProvider<Map<String, dynamic>>(
  (ref) => ref.read(authRepositoryProvider).getProfile(),
);
