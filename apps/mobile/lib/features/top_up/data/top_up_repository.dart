import 'package:all_washing_mobile/core/api/api_client.dart';
import 'package:all_washing_mobile/core/auth/token_store.dart';
import 'package:all_washing_mobile/features/top_up/domain/top_up_models.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

abstract interface class TopUpGateway {
  Future<WashSession> getActiveSession();
  Future<WashSession> getSession(String sessionId);
  Future<TopUpOptions> getOptions(String sessionId);
  Future<SessionTopUp> createTopUp({
    required String sessionId,
    required int amountMinor,
    required String idempotencyKey,
  });
  Future<SessionTopUp> getTopUp(String sessionId, String topUpId);
}

class TopUpRepository implements TopUpGateway {
  const TopUpRepository(this._dio);
  final Dio _dio;

  @override
  Future<WashSession> getActiveSession() async => WashSession.fromJson(
    (await _dio.get<Map<String, dynamic>>(
      '/api/v1/wash-sessions/active',
    )).data!,
  );
  @override
  Future<WashSession> getSession(String sessionId) async =>
      WashSession.fromJson(
        (await _dio.get<Map<String, dynamic>>(
          '/api/v1/wash-sessions/$sessionId',
        )).data!,
      );
  @override
  Future<TopUpOptions> getOptions(String sessionId) async =>
      TopUpOptions.fromJson(
        (await _dio.get<Map<String, dynamic>>(
          '/api/v1/wash-sessions/$sessionId/top-up-options',
        )).data!,
      );
  @override
  Future<SessionTopUp> createTopUp({
    required String sessionId,
    required int amountMinor,
    required String idempotencyKey,
  }) async {
    final response = await _dio.post<Map<String, dynamic>>(
      '/api/v1/wash-sessions/$sessionId/top-ups',
      data: {'amount_minor': amountMinor},
      options: Options(headers: {'Idempotency-Key': idempotencyKey}),
    );
    return SessionTopUp.fromJson(response.data!);
  }

  @override
  Future<SessionTopUp> getTopUp(String sessionId, String topUpId) async =>
      SessionTopUp.fromJson(
        (await _dio.get<Map<String, dynamic>>(
          '/api/v1/wash-sessions/$sessionId/top-ups/$topUpId',
        )).data!,
      );
}

final topUpRepositoryProvider = Provider<TopUpGateway>(
  (ref) => TopUpRepository(ref.read(apiClientProvider)),
);

class PendingTopUp {
  const PendingTopUp(this.sessionId, this.topUpId);
  final String sessionId;
  final String topUpId;
}

abstract interface class TopUpRecoveryStore {
  Future<void> save(PendingTopUp pending);
  Future<PendingTopUp?> read();
  Future<void> clear();
}

class SecureTopUpRecoveryStore implements TopUpRecoveryStore {
  const SecureTopUpRecoveryStore(this._storage);
  static const _sessionKey = 'allwashing.pending_top_up_session_id';
  static const _topUpKey = 'allwashing.pending_top_up_id';
  final FlutterSecureStorage _storage;
  @override
  Future<void> save(PendingTopUp pending) async {
    await _storage.write(key: _sessionKey, value: pending.sessionId);
    await _storage.write(key: _topUpKey, value: pending.topUpId);
  }

  @override
  Future<PendingTopUp?> read() async {
    final sessionId = await _storage.read(key: _sessionKey);
    final topUpId = await _storage.read(key: _topUpKey);
    return sessionId == null || topUpId == null
        ? null
        : PendingTopUp(sessionId, topUpId);
  }

  @override
  Future<void> clear() async {
    await _storage.delete(key: _sessionKey);
    await _storage.delete(key: _topUpKey);
  }
}

final topUpRecoveryStoreProvider = Provider<TopUpRecoveryStore>(
  (ref) => SecureTopUpRecoveryStore(ref.read(secureStorageProvider)),
);
