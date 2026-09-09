import 'dart:async';

import 'package:all_washing_mobile/core/theme/app_theme.dart';
import 'package:all_washing_mobile/features/car_washes/data/car_wash_repository.dart';
import 'package:all_washing_mobile/features/car_washes/domain/car_wash_models.dart';
import 'package:all_washing_mobile/features/map/data/map_services.dart';
import 'package:all_washing_mobile/features/map/domain/map_services.dart';
import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:latlong2/latlong.dart';
import 'package:url_launcher/url_launcher.dart';

class MapScreen extends ConsumerStatefulWidget {
  const MapScreen({super.key});

  @override
  ConsumerState<MapScreen> createState() => _MapScreenState();
}

class _MapScreenState extends ConsumerState<MapScreen> {
  static const _fallback = LatLng(53.9006, 27.5590);
  final _controller = MapController();
  List<CarWash> _washes = const [];
  CarWash? _selected;
  LatLng? _position;
  RouteResult? _route;
  LocationFailure? _locationFailure;
  bool _loading = true;
  bool _routing = false;
  String _sort = 'recommended';
  String _access = 'all';
  String _source = 'all';
  String? _plan;
  String? _error;
  Timer? _viewportDebounce;
  int _viewportGeneration = 0;
  bool _mapReady = false;

  @override
  void dispose() {
    _viewportDebounce?.cancel();
    super.dispose();
  }

  @override
  void initState() {
    super.initState();
    _initialize();
  }

  Future<void> _initialize() async {
    await _locate();
    if (mounted && _mapReady) _scheduleViewportLoad(immediate: true);
  }

  void _onMapReady() {
    _mapReady = true;
    if (_position != null) _controller.move(_position!, 13);
    _scheduleViewportLoad(immediate: true);
  }

  void _onPositionChanged(MapCamera camera, bool hasGesture) {
    if (_mapReady) _scheduleViewportLoad(camera: camera);
  }

  List<_WashMarkerGroup> get _markerGroups {
    final grouped = <String, List<CarWash>>{};
    for (final wash in _washes) {
      final key =
          '${wash.latitude.toStringAsFixed(5)}:${wash.longitude.toStringAsFixed(5)}';
      grouped.putIfAbsent(key, () => <CarWash>[]).add(wash);
    }
    return [
      for (final washes in grouped.values)
        _WashMarkerGroup(
          point: LatLng(washes.first.latitude, washes.first.longitude),
          washes: washes,
        ),
    ];
  }

  void _zoomToMarkerGroup(_WashMarkerGroup group) {
    final nextZoom = (_controller.camera.zoom + 2).clamp(0, 18).toDouble();
    _controller.move(group.point, nextZoom);
  }

  LatLngBounds _paddedBounds(LatLngBounds bounds) {
    final latPadding = (bounds.north - bounds.south).abs() * 0.15;
    final lonPadding = (bounds.east - bounds.west).abs() * 0.15;
    return LatLngBounds(
      LatLng(
        (bounds.south - latPadding).clamp(-90, 90),
        (bounds.west - lonPadding).clamp(-180, 180),
      ),
      LatLng(
        (bounds.north + latPadding).clamp(-90, 90),
        (bounds.east + lonPadding).clamp(-180, 180),
      ),
    );
  }

  void _scheduleViewportLoad({MapCamera? camera, bool immediate = false}) {
    if (!_mapReady) return;
    final bounds = _paddedBounds(
      camera?.visibleBounds ?? _controller.camera.visibleBounds,
    );
    _viewportDebounce?.cancel();
    if (immediate) {
      unawaited(_loadViewport(bounds));
      return;
    }
    _viewportDebounce = Timer(
      const Duration(milliseconds: 450),
      () => unawaited(_loadViewport(bounds)),
    );
  }

  Future<void> _loadViewport(LatLngBounds bounds) async {
    if (!mounted) return;
    final generation = ++_viewportGeneration;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final result = await ref
          .read(carWashRepositoryProvider)
          .mapWashes(
            south: bounds.south,
            west: bounds.west,
            north: bounds.north,
            east: bounds.east,
            source: _source,
            access: _access,
            sort: _sort,
            plan: _plan,
            zoom: _controller.camera.zoom,
          );
      if (!mounted || generation != _viewportGeneration) return;
      final selectedId = _selected?.id;
      _washes = result.items;
      if (selectedId != null) {
        CarWash? retained;
        for (final wash in _washes) {
          if (wash.id == selectedId) {
            retained = wash;
            break;
          }
        }
        _selected = retained;
      }
      if (result.truncated) {
        _error = 'Слишком плотный участок карты: приблизьте масштаб.';
      }
    } catch (_) {
      if (mounted && generation == _viewportGeneration) {
        _error = 'Не удалось загрузить мойки. Проверьте подключение к backend.';
      }
    } finally {
      if (mounted && generation == _viewportGeneration) {
        setState(() => _loading = false);
      }
    }
  }

  Future<bool> _locate() async {
    final result = await ref.read(locationServiceProvider).currentPosition();
    if (!mounted) return false;
    setState(() {
      _position = result.position;
      _locationFailure = result.failure;
    });
    if (result.position != null) {
      _controller.move(result.position!, 13);
    }
    return result.position != null;
  }

  Future<void> _buildRoute() async {
    final wash = _selected;
    if (wash == null) return;
    if (_position == null) {
      await _locate();
      if (_position == null) {
        if (mounted) {
          setState(
            () =>
                _error =
                    'Разрешите доступ к геопозиции, чтобы построить маршрут.',
          );
        }
        return;
      }
    }
    setState(() {
      _routing = true;
      _error = null;
    });
    try {
      final route = await ref
          .read(routingProvider)
          .route(
            origin: _position!,
            destination: LatLng(wash.latitude, wash.longitude),
          );
      _route = route;
      _controller.fitCamera(
        CameraFit.bounds(
          bounds: LatLngBounds.fromPoints([
            _position!,
            LatLng(wash.latitude, wash.longitude),
            ...route.points,
          ]),
          padding: const EdgeInsets.all(48),
        ),
      );
    } catch (_) {
      _error = 'Не удалось построить маршрут. Попробуйте ещё раз.';
    } finally {
      if (mounted) setState(() => _routing = false);
    }
  }

  Future<void> _openNavigator() async {
    final wash = _selected;
    if (wash == null) return;
    final uri = Uri.https('www.google.com', '/maps/dir/', {
      'api': '1',
      'destination': '${wash.latitude},${wash.longitude}',
    });
    if (!await launchUrl(uri, mode: LaunchMode.externalApplication) &&
        mounted) {
      setState(
        () => _error = 'Внешний навигатор недоступен на этом устройстве.',
      );
    }
  }

  String? get _locationMessage => switch (_locationFailure) {
    LocationFailure.denied =>
      'Доступ к геопозиции отклонён. Можно продолжить ручной просмотр.',
    LocationFailure.deniedForever =>
      'Геопозиция запрещена в настройках браузера или устройства.',
    LocationFailure.serviceDisabled =>
      'Служба геопозиции выключена. Карта работает в ручном режиме.',
    LocationFailure.unavailable =>
      'Не удалось определить позицию. Карта работает в ручном режиме.',
    null => null,
  };

  @override
  Widget build(BuildContext context) {
    final provider = ref.watch(mapProviderConfigProvider);
    return SafeArea(
      child: Stack(
        children: [
          FlutterMap(
            mapController: _controller,
            options: MapOptions(
              initialCenter: _fallback,
              initialZoom: 12,
              onMapReady: _onMapReady,
              onPositionChanged: _onPositionChanged,
            ),
            children: [
              TileLayer(
                urlTemplate: provider.tileUrl,
                userAgentPackageName: provider.userAgentPackageName,
              ),
              if (_route != null)
                PolylineLayer(
                  polylines: [
                    Polyline(
                      points: _route!.points,
                      strokeWidth: 5,
                      color: AppColors.primary,
                    ),
                  ],
                ),
              MarkerLayer(
                markers: [
                  if (_position != null)
                    Marker(
                      point: _position!,
                      width: 36,
                      height: 36,
                      child: const Icon(
                        Icons.my_location_rounded,
                        color: AppColors.primary,
                        size: 30,
                      ),
                    ),
                  for (final group in _markerGroups)
                    Marker(
                      point: group.point,
                      width: group.hasMultiple ? 62 : 52,
                      height: group.hasMultiple ? 62 : 52,
                      child: Semantics(
                        button: true,
                        label: group.label,
                        child: GestureDetector(
                          onTap:
                              () =>
                                  group.hasMultiple
                                      ? _zoomToMarkerGroup(group)
                                      : setState(() {
                                        _selected = group.washes.single;
                                        _route = null;
                                      }),
                          child:
                              group.hasMultiple
                                  ? _clusterMarker(group.washes.length)
                                  : _washMarker(
                                    group.washes.single,
                                    selected:
                                        _selected?.id == group.washes.single.id,
                                  ),
                        ),
                      ),
                    ),
                ],
              ),
              RichAttributionWidget(
                attributions: [TextSourceAttribution(provider.attribution)],
              ),
            ],
          ),
          Positioned(
            left: 12,
            right: 12,
            top: 12,
            child: _FilterBar(
              sort: _sort,
              access: _access,
              source: _source,
              plan: _plan,
              onChanged: (sort, access, source, plan) {
                setState(() {
                  _sort = sort;
                  _access = access;
                  _source = source;
                  _plan = plan;
                });
                _scheduleViewportLoad(immediate: true);
              },
            ),
          ),
          Positioned(
            right: 14,
            top: 82,
            child: FloatingActionButton.small(
              heroTag: 'locate',
              onPressed: _locate,
              tooltip: 'Моё местоположение',
              child: const Icon(Icons.my_location_rounded),
            ),
          ),
          if (_loading) const Center(child: CircularProgressIndicator()),
          if (_error != null || _locationMessage != null)
            Positioned(
              left: 14,
              right: 70,
              top: 82,
              child: Material(
                color: Colors.white,
                borderRadius: BorderRadius.circular(12),
                child: Padding(
                  padding: const EdgeInsets.all(10),
                  child: Text(
                    _error ?? _locationMessage!,
                    style: const TextStyle(fontSize: 12),
                  ),
                ),
              ),
            ),
          if (_selected != null)
            Positioned(
              left: 12,
              right: 12,
              bottom: 12,
              child: _washCard(_selected!),
            ),
        ],
      ),
    );
  }

  Widget _washCard(CarWash wash) => Card(
    child: Padding(
      padding: const EdgeInsets.all(14),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            wash.name,
            style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800),
          ),
          Text('${wash.address} · ${wash.distanceLabel}'),
          if (wash.isCatalogOnly) ...[
            const Text(
              'Каталог OpenStreetMap · не подключена к AllWashing',
              style: TextStyle(color: AppColors.muted),
            ),
            if (wash.openingHours != null)
              Text('Часы работы: ${wash.openingHours}'),
            if (wash.phone != null) Text('Телефон: ${wash.phone}'),
            if (wash.website != null) Text('Сайт: ${wash.website}'),
          ] else ...[
            Text(
              '${wash.availableStationsCount}/${wash.stationsCount} постов свободно · от ${wash.minimumPriceLabel}',
            ),
            Text(
              wash.isAccessible
                  ? 'Доступно в плане ${wash.currentPlan}'
                  : 'Требуется ${wash.requiredPlan}',
              style: TextStyle(
                color: wash.isAccessible ? AppColors.success : AppColors.muted,
              ),
            ),
          ],
          if (_route != null)
            Text(
              '${(_route!.distanceMeters / 1000).toStringAsFixed(1)} км · ${(_route!.durationSeconds / 60).round()} мин',
              style: const TextStyle(fontWeight: FontWeight.w700),
            ),
          Wrap(
            spacing: 8,
            children: [
              TextButton(
                onPressed: () => context.push('/wash/${wash.id}'),
                child: const Text('Подробнее'),
              ),
              TextButton(
                onPressed: _routing ? null : _buildRoute,
                child: Text(_routing ? 'Строим…' : 'Построить маршрут'),
              ),
              TextButton(
                onPressed: _openNavigator,
                child: const Text('В навигатор'),
              ),
              if (wash.isIntegrated && wash.isAccessible)
                TextButton(
                  onPressed: () => context.push('/wash/${wash.id}'),
                  child: const Text('Выбрать пост'),
                )
              else if (wash.isIntegrated)
                TextButton(
                  onPressed: () => context.go('/subscription'),
                  child: const Text('Повысить план'),
                ),
            ],
          ),
        ],
      ),
    ),
  );
  Widget _washMarker(CarWash wash, {required bool selected}) {
    if (wash.isCatalogOnly) {
      return Icon(
        Icons.local_car_wash_rounded,
        size: selected ? 45 : 39,
        color: Colors.blueGrey,
      );
    }
    final badge = wash.requiredPlan == 'FREE' ? null : wash.requiredPlan;
    return Stack(
      alignment: Alignment.center,
      clipBehavior: Clip.none,
      children: [
        Icon(
          wash.isAccessible ? Icons.location_on_rounded : Icons.location_on,
          size: selected ? 48 : 42,
          color: wash.isAccessible ? AppColors.primary : AppColors.muted,
        ),
        if (!wash.isAccessible)
          const Positioned(
            top: 3,
            child: Icon(Icons.lock_rounded, size: 16, color: Colors.white),
          ),
        if (badge != null)
          Positioned(
            right: -8,
            top: -4,
            child: DecoratedBox(
              decoration: BoxDecoration(
                color: badge == 'MAX' ? Colors.deepPurple : Colors.orange,
                borderRadius: BorderRadius.circular(8),
                border: Border.all(color: Colors.white, width: 1.5),
              ),
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 1),
                child: Text(
                  badge,
                  style: const TextStyle(
                    color: Colors.white,
                    fontSize: 9,
                    fontWeight: FontWeight.w800,
                  ),
                ),
              ),
            ),
          ),
      ],
    );
  }

  Widget _clusterMarker(int count) => DecoratedBox(
    decoration: BoxDecoration(
      color: AppColors.primary,
      shape: BoxShape.circle,
      border: Border.all(color: Colors.white, width: 2),
    ),
    child: Center(
      child: Text(
        '$count',
        style: const TextStyle(
          color: Colors.white,
          fontSize: 12,
          fontWeight: FontWeight.w800,
        ),
      ),
    ),
  );
}

class _WashMarkerGroup {
  const _WashMarkerGroup({required this.point, required this.washes});

  final LatLng point;
  final List<CarWash> washes;

  bool get hasMultiple => washes.length > 1;
  String get label =>
      hasMultiple ? '${washes.length} моек' : washes.single.name;
}

class _FilterBar extends StatelessWidget {
  const _FilterBar({
    required this.sort,
    required this.access,
    required this.source,
    required this.plan,
    required this.onChanged,
  });
  final String sort;
  final String access;
  final String source;
  final String? plan;
  final void Function(String, String, String, String?) onChanged;

  @override
  Widget build(BuildContext context) => Material(
    color: Colors.white,
    borderRadius: BorderRadius.circular(14),
    child: SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      padding: const EdgeInsets.symmetric(horizontal: 8),
      child: Row(
        children: [
          DropdownButton<String>(
            value: sort,
            underline: const SizedBox.shrink(),
            items: const [
              DropdownMenuItem(
                value: 'recommended',
                child: Text('Рекомендуемые'),
              ),
              DropdownMenuItem(value: 'nearest', child: Text('Ближайшие')),
              DropdownMenuItem(value: 'access', child: Text('По доступности')),
              DropdownMenuItem(value: 'price', child: Text('Цена')),
            ],
            onChanged: (value) => onChanged(value!, access, source, plan),
          ),
          const SizedBox(width: 10),
          FilterChip(
            label: const Text('В моём плане'),
            selected: access == 'mine',
            onSelected:
                (selected) =>
                    onChanged(sort, selected ? 'mine' : 'all', source, plan),
          ),
          const SizedBox(width: 6),
          FilterChip(
            label: const Text('Все мойки'),
            selected: source == 'all',
            onSelected: (_) => onChanged(sort, access, 'all', plan),
          ),
          FilterChip(
            label: const Text('AllWashing'),
            selected: source == 'integrated',
            onSelected: (_) => onChanged(sort, access, 'integrated', plan),
          ),
          FilterChip(
            label: const Text('Обычные автомойки'),
            selected: source == 'catalog',
            onSelected: (_) => onChanged(sort, access, 'catalog', plan),
          ),
          const SizedBox(width: 6),
          DropdownButton<String?>(
            value: plan,
            underline: const SizedBox.shrink(),
            hint: const Text('Все планы'),
            items: const [
              DropdownMenuItem<String?>(value: null, child: Text('Все планы')),
              DropdownMenuItem(value: 'FREE', child: Text('FREE')),
              DropdownMenuItem(value: 'PLUS', child: Text('PLUS')),
              DropdownMenuItem(value: 'MAX', child: Text('MAX')),
            ],
            onChanged: (value) => onChanged(sort, access, source, value),
          ),
        ],
      ),
    ),
  );
}
