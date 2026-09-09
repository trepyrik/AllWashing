import 'package:all_washing_mobile/core/api/api_client.dart';
import 'package:all_washing_mobile/features/car_washes/domain/car_wash_models.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

class MapWashesResult {
  const MapWashesResult({
    required this.items,
    required this.count,
    required this.truncated,
  });

  factory MapWashesResult.fromJson(Map<String, dynamic> json) {
    return MapWashesResult(
      items:
          (json['items'] as List<dynamic>? ?? const [])
              .map((item) => CarWash.fromJson(item as Map<String, dynamic>))
              .toList(),
      count: (json['count'] as num?)?.toInt() ?? 0,
      truncated: json['truncated'] as bool? ?? false,
    );
  }

  final List<CarWash> items;
  final int count;
  final bool truncated;
}

class CarWashRepository {
  const CarWashRepository(this._dio);

  final Dio _dio;

  Future<List<CarWash>> nearby({
    double? latitude,
    double? longitude,
    int radiusMeters = 30000,
    String sort = 'recommended',
    String access = 'all',
    String source = 'all',
    String? plan,
  }) async {
    final response = await _dio.get<List<dynamic>>(
      '/api/v1/car-washes/nearby',
      queryParameters: <String, dynamic>{
        if (latitude != null) 'lat': latitude,
        if (longitude != null) 'lon': longitude,
        'radius': radiusMeters,
        'sort': sort,
        'access': access,
        'source': source,
        if (plan != null) 'plan': plan,
      },
    );

    return (response.data ?? const [])
        .map((item) => CarWash.fromJson(item as Map<String, dynamic>))
        .toList();
  }

  Future<CarWash> getById(String id) async {
    final response = await _dio.get<Map<String, dynamic>>(
      '/api/v1/car-washes/$id',
    );
    return CarWash.fromJson(response.data!);
  }

  Future<MapWashesResult> mapWashes({
    required double south,
    required double west,
    required double north,
    required double east,
    String source = 'all',
    String access = 'all',
    String sort = 'recommended',
    String? plan,
    bool availableOnly = false,
    double? zoom,
  }) async {
    final response = await _dio.get<Map<String, dynamic>>(
      '/api/v1/car-washes/map',
      queryParameters: <String, dynamic>{
        'south': south,
        'west': west,
        'north': north,
        'east': east,
        'source': source,
        'access': access,
        'sort': sort,
        'available_only': availableOnly,
        if (plan != null) 'plan': plan,
        if (zoom != null) 'zoom': zoom,
      },
    );
    return MapWashesResult.fromJson(response.data!);
  }

  Future<QrDetails> resolveQr(String token) async {
    final response = await _dio.get<Map<String, dynamic>>('/api/v1/qr/$token');
    return QrDetails.fromJson(response.data!);
  }
}

final carWashRepositoryProvider = Provider<CarWashRepository>((ref) {
  return CarWashRepository(ref.read(apiClientProvider));
});

final nearbyWashesProvider = FutureProvider<List<CarWash>>((ref) async {
  return ref.read(carWashRepositoryProvider).nearby();
});

final carWashByIdProvider = FutureProvider.family<CarWash, String>((ref, id) {
  return ref.read(carWashRepositoryProvider).getById(id);
});

final qrDetailsProvider = FutureProvider.family<QrDetails, String>((
  ref,
  token,
) {
  return ref.read(carWashRepositoryProvider).resolveQr(token);
});
