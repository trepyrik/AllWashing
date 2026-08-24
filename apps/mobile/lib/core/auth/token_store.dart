import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

const accessTokenKey = 'allwashing.access_token';
const refreshTokenKey = 'allwashing.refresh_token';

final secureStorageProvider = Provider<FlutterSecureStorage>((ref) {
  return const FlutterSecureStorage();
});

class BearerTokenInterceptor extends Interceptor {
  BearerTokenInterceptor(this._storage);
  final FlutterSecureStorage _storage;

  @override
  void onRequest(RequestOptions options, RequestInterceptorHandler handler) async {
    final token = await _storage.read(key: accessTokenKey);
    if (token?.isNotEmpty ?? false) options.headers['Authorization'] = 'Bearer $token';
    handler.next(options);
  }
}
