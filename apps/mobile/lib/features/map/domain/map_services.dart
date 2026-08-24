import 'package:latlong2/latlong.dart';

abstract interface class MapProviderConfig {
  String get tileUrl;
  String get attribution;
  String get userAgentPackageName;
}

class RouteResult {
  const RouteResult({
    required this.points,
    required this.distanceMeters,
    required this.durationSeconds,
  });
  final List<LatLng> points;
  final double distanceMeters;
  final double durationSeconds;
}

abstract interface class RoutingProvider {
  Future<RouteResult> route({
    required LatLng origin,
    required LatLng destination,
  });
}

enum LocationFailure { denied, deniedForever, serviceDisabled, unavailable }

class LocationResult {
  const LocationResult.position(this.position) : failure = null;
  const LocationResult.failure(this.failure) : position = null;
  final LatLng? position;
  final LocationFailure? failure;
}

abstract interface class LocationService {
  Future<LocationResult> currentPosition();
}
