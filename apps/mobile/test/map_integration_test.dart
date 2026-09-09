import 'package:all_washing_mobile/features/car_washes/data/car_wash_repository.dart';
import 'package:all_washing_mobile/features/car_washes/domain/car_wash_models.dart';
import 'package:all_washing_mobile/features/map/data/map_services.dart';
import 'package:all_washing_mobile/features/map/domain/map_services.dart';
import 'package:all_washing_mobile/features/map/presentation/map_screen.dart';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:latlong2/latlong.dart';

const wash = CarWash(
  id: 'wash-1',
  name: 'Demo Wash',
  city: 'Minsk',
  address: 'Demo street',
  latitude: 53.91,
  longitude: 27.57,
  isOpen24Hours: true,
  minimumPriceMinor: 500,
  requiredPlan: 'PLUS',
  currentPlan: 'FREE',
  isAccessible: false,
  availableStationsCount: 2,
  stationsCount: 3,
  distanceMeters: 1200,
);

const accessibleWash = CarWash(
  id: 'wash-2',
  name: 'Included Wash',
  city: 'Minsk',
  address: 'Included street',
  latitude: 53.92,
  longitude: 27.58,
  isOpen24Hours: true,
  minimumPriceMinor: 400,
  requiredPlan: 'PLUS',
  currentPlan: 'PLUS',
  isAccessible: true,
  availableStationsCount: 1,
  stationsCount: 2,
  distanceMeters: 900,
);

const catalogWash = CarWash(
  id: 'catalog-1',
  name: 'OSM Wash',
  city: 'Минск',
  address: 'Catalog street',
  latitude: 53.93,
  longitude: 27.59,
  isOpen24Hours: false,
  minimumPriceMinor: null,
  requiredPlan: null,
  currentPlan: 'FREE',
  isAccessible: false,
  availableStationsCount: 0,
  stationsCount: 0,
  isIntegrated: false,
  source: 'openstreetmap',
  openingHours: 'Mo-Su 08:00-22:00',
  phone: '+375 29 000 00 00',
);

class FakeCarWashRepository extends CarWashRepository {
  FakeCarWashRepository({this.washes = const [wash]}) : super(Dio());

  final List<CarWash> washes;
  double? lastLatitude;
  double? lastSouth;
  double? lastNorth;
  String? lastSort;
  String? lastAccess;
  String? lastPlan;
  int mapCalls = 0;
  Duration firstMapDelay = Duration.zero;
  List<List<CarWash>> mapResponses = const [];

  @override
  Future<List<CarWash>> nearby({
    double? latitude,
    double? longitude,
    int radiusMeters = 30000,
    String sort = 'recommended',
    String access = 'all',
    String source = 'all',
    String? plan,
  }) async {
    lastLatitude = latitude;
    lastSort = sort;
    lastAccess = access;
    lastPlan = plan;
    return washes;
  }

  @override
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
    lastSouth = south;
    lastNorth = north;
    lastSort = sort;
    lastAccess = access;
    lastPlan = plan;
    final call = mapCalls;
    mapCalls += 1;
    if (call == 0 && firstMapDelay > Duration.zero) {
      await Future<void>.delayed(firstMapDelay);
    }
    final responseWashes =
        call < mapResponses.length ? mapResponses[call] : washes;
    return MapWashesResult(
      items: responseWashes,
      count: responseWashes.length,
      truncated: false,
    );
  }
}

class TestMapConfig implements MapProviderConfig {
  const TestMapConfig();
  @override
  String get attribution => 'Test attribution';
  @override
  String get tileUrl => 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
  @override
  String get userAgentPackageName => 'by.allwashing.test';
}

class FakeLocation implements LocationService {
  const FakeLocation(this.result);
  final LocationResult result;
  @override
  Future<LocationResult> currentPosition() async => result;
}

class FakeRouting implements RoutingProvider {
  bool called = false;
  @override
  Future<RouteResult> route({
    required LatLng origin,
    required LatLng destination,
  }) async {
    called = true;
    return RouteResult(
      points: [origin, const LatLng(53.905, 27.565), destination],
      distanceMeters: 2400,
      durationSeconds: 600,
    );
  }
}

class FailingRouting implements RoutingProvider {
  @override
  Future<RouteResult> route({
    required LatLng origin,
    required LatLng destination,
  }) => throw StateError('routing unavailable');
}

Widget app({
  required LocationResult location,
  RoutingProvider? routing,
  FakeCarWashRepository? repository,
}) => ProviderScope(
  overrides: [
    carWashRepositoryProvider.overrideWithValue(
      repository ?? FakeCarWashRepository(),
    ),
    mapProviderConfigProvider.overrideWithValue(const TestMapConfig()),
    locationServiceProvider.overrideWithValue(FakeLocation(location)),
    if (routing != null) routingProvider.overrideWithValue(routing),
  ],
  child: const MaterialApp(home: Scaffold(body: MapScreen())),
);

void main() {
  testWidgets('map renders nearby locked wash marker', (tester) async {
    await tester.pumpWidget(
      app(location: const LocationResult.failure(LocationFailure.denied)),
    );
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.byType(MapScreen), findsOneWidget);
    expect(find.byIcon(Icons.lock_rounded), findsOneWidget);
  });

  testWidgets('location denial keeps manual map available', (tester) async {
    await tester.pumpWidget(
      app(location: const LocationResult.failure(LocationFailure.denied)),
    );
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(find.byTooltip('Моё местоположение'));
    await tester.pump();
    expect(find.textContaining('ручной просмотр'), findsOneWidget);
    expect(find.byType(MapScreen), findsOneWidget);
  });

  testWidgets('location granted reloads the visible viewport', (tester) async {
    final repository = FakeCarWashRepository();
    await tester.pumpWidget(
      app(
        location: const LocationResult.position(LatLng(53.9, 27.56)),
        repository: repository,
      ),
    );
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(find.byTooltip('Моё местоположение'));
    await tester.pump(const Duration(milliseconds: 100));
    expect(repository.lastSouth, lessThan(53.9));
    expect(repository.lastNorth, greaterThan(53.9));
    expect(find.byIcon(Icons.my_location_rounded), findsNWidgets(2));
  });

  testWidgets('rapid viewport changes keep the latest marker set', (
    tester,
  ) async {
    final first =
        FakeCarWashRepository(washes: const [wash])
          ..firstMapDelay = const Duration(milliseconds: 800)
          ..mapResponses = const [
            [wash],
            [catalogWash],
            [catalogWash],
          ];
    await tester.pumpWidget(
      app(
        location: const LocationResult.failure(LocationFailure.denied),
        repository: first,
      ),
    );
    await tester.pump(const Duration(milliseconds: 50));
    await tester.drag(find.byType(FlutterMap), const Offset(140, 0));
    await tester.pump(const Duration(milliseconds: 500));
    expect(first.mapCalls, greaterThanOrEqualTo(2));
    expect(find.byIcon(Icons.local_car_wash_rounded), findsOneWidget);
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.byIcon(Icons.local_car_wash_rounded), findsOneWidget);
  });

  testWidgets('marker selection requests real route geometry', (tester) async {
    final routing = FakeRouting();
    await tester.pumpWidget(
      app(
        location: const LocationResult.position(LatLng(53.9, 27.56)),
        routing: routing,
      ),
    );
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(find.byIcon(Icons.lock_rounded));
    await tester.pump();
    expect(find.text('Demo Wash'), findsOneWidget);
    await tester.tap(find.text('Построить маршрут'));
    await tester.pump(const Duration(milliseconds: 100));
    expect(routing.called, isTrue);
    expect(find.textContaining('2.4 км'), findsOneWidget);
    expect(find.textContaining('10 мин'), findsOneWidget);
  });

  testWidgets('route failure keeps manual browsing available', (tester) async {
    await tester.pumpWidget(
      app(
        location: const LocationResult.position(LatLng(53.9, 27.56)),
        routing: FailingRouting(),
      ),
    );
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(find.byIcon(Icons.lock_rounded));
    await tester.pump();
    await tester.tap(find.text('Построить маршрут'));
    await tester.pump(const Duration(milliseconds: 100));
    expect(
      find.text('Не удалось построить маршрут. Попробуйте ещё раз.'),
      findsOneWidget,
    );
    expect(find.text('Demo Wash'), findsOneWidget);
  });

  testWidgets('sort and current-plan filter are sent to backend', (
    tester,
  ) async {
    final repository = FakeCarWashRepository();
    await tester.pumpWidget(
      app(
        location: const LocationResult.failure(LocationFailure.denied),
        repository: repository,
      ),
    );
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(find.text('Рекомендуемые'));
    await tester.pump();
    await tester.tap(find.text('Ближайшие').last);
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(find.text('В моём плане'));
    await tester.pump(const Duration(milliseconds: 100));
    expect(repository.lastSort, 'nearest');
    expect(repository.lastAccess, 'mine');
  });

  testWidgets('accessible PLUS wash exposes station selection', (tester) async {
    await tester.pumpWidget(
      app(
        location: const LocationResult.failure(LocationFailure.denied),
        repository: FakeCarWashRepository(washes: const [accessibleWash]),
      ),
    );
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(find.byIcon(Icons.location_on_rounded));
    await tester.pump();
    expect(find.text('Доступно в плане PLUS'), findsOneWidget);
    expect(find.text('Выбрать пост'), findsOneWidget);
    expect(find.text('Повысить план'), findsNothing);
  });

  testWidgets('catalog wash exposes routing without reservation actions', (
    tester,
  ) async {
    await tester.pumpWidget(
      app(
        location: const LocationResult.failure(LocationFailure.denied),
        repository: FakeCarWashRepository(washes: const [catalogWash]),
      ),
    );
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(find.byIcon(Icons.local_car_wash_rounded));
    await tester.pump();
    expect(find.textContaining('Каталог OpenStreetMap'), findsOneWidget);
    expect(find.text('Построить маршрут'), findsOneWidget);
    expect(find.text('В навигатор'), findsOneWidget);
    expect(find.text('Выбрать пост'), findsNothing);
    expect(find.text('Повысить план'), findsNothing);
  });
}
