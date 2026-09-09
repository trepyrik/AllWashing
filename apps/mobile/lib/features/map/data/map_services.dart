import 'package:all_washing_mobile/core/config/environment.dart';
import 'package:all_washing_mobile/features/map/domain/map_services.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:geolocator/geolocator.dart';
import 'package:latlong2/latlong.dart';

class OpenStreetMapProvider implements MapProviderConfig {
  const OpenStreetMapProvider();
  @override
  String get tileUrl => Environment.mapTileUrl;
  @override
  String get attribution => '© OpenStreetMap contributors';
  @override
  String get userAgentPackageName => 'by.allwashing.mobile';
}

class OsrmDevelopmentRoutingProvider implements RoutingProvider {
  OsrmDevelopmentRoutingProvider(this._dio);
  final Dio _dio;

  @override
  Future<RouteResult> route({
    required LatLng origin,
    required LatLng destination,
  }) async {
    final response = await _dio.get<Map<String, dynamic>>(
      '${Environment.routingBaseUrl}/route/v1/driving/'
      '${origin.longitude},${origin.latitude};${destination.longitude},${destination.latitude}',
      queryParameters: {
        'overview': 'full',
        'geometries': 'geojson',
        'steps': false,
      },
    );
    final routes = response.data?['routes'] as List<dynamic>? ?? const [];
    if (routes.isEmpty) throw StateError('No route');
    final route = routes.first as Map<String, dynamic>;
    final geometry = route['geometry'] as Map<String, dynamic>;
    final coordinates = geometry['coordinates'] as List<dynamic>;
    if (coordinates.length < 2) throw StateError('Invalid route geometry');
    return RouteResult(
      points:
          coordinates.map((raw) {
            final point = raw as List<dynamic>;
            return LatLng(
              (point[1] as num).toDouble(),
              (point[0] as num).toDouble(),
            );
          }).toList(),
      distanceMeters: (route['distance'] as num).toDouble(),
      durationSeconds: (route['duration'] as num).toDouble(),
    );
  }
}

class GeolocatorLocationService implements LocationService {
  const GeolocatorLocationService();

  @override
  Future<LocationResult> currentPosition() async {
    if (!await Geolocator.isLocationServiceEnabled()) {
      return const LocationResult.failure(LocationFailure.serviceDisabled);
    }
    var permission = await Geolocator.checkPermission();
    if (permission == LocationPermission.denied) {
      permission = await Geolocator.requestPermission();
    }
    if (permission == LocationPermission.deniedForever) {
      return const LocationResult.failure(LocationFailure.deniedForever);
    }
    if (permission == LocationPermission.denied) {
      return const LocationResult.failure(LocationFailure.denied);
    }
    try {
      final position = await Geolocator.getCurrentPosition(
        locationSettings: const LocationSettings(
          accuracy: LocationAccuracy.high,
        ),
      );
      return LocationResult.position(
        LatLng(position.latitude, position.longitude),
      );
    } catch (_) {
      return const LocationResult.failure(LocationFailure.unavailable);
    }
  }
}

final mapProviderConfigProvider = Provider<MapProviderConfig>(
  (_) => const OpenStreetMapProvider(),
);
final routingProvider = Provider<RoutingProvider>(
  (_) => OsrmDevelopmentRoutingProvider(
    Dio(
      BaseOptions(
        headers: const {'Accept': 'application/json'},
        connectTimeout: const Duration(seconds: 12),
        receiveTimeout: const Duration(seconds: 20),
      ),
    ),
  ),
);
final locationServiceProvider = Provider<LocationService>(
  (_) => const GeolocatorLocationService(),
);
