class CarWash {
  const CarWash({
    required this.id,
    required this.name,
    required this.city,
    required this.address,
    required this.latitude,
    required this.longitude,
    required this.isOpen24Hours,
    required this.minimumPriceMinor,
    this.requiredPlan,
    required this.currentPlan,
    required this.isAccessible,
    required this.availableStationsCount,
    required this.stationsCount,
    this.stations = const [],
    this.programs = const [],
    this.distanceMeters,
    this.source = 'allwashing',
    this.isIntegrated = true,
    this.openingHours,
    this.phone,
    this.website,
    this.operator,
    this.brand,
    this.selfService,
  });

  factory CarWash.fromJson(Map<String, dynamic> json) {
    return CarWash(
      id: json['id'] as String,
      name: json['name'] as String,
      city: json['city'] as String,
      address: json['address'] as String,
      latitude: (json['latitude'] as num).toDouble(),
      longitude: (json['longitude'] as num).toDouble(),
      isOpen24Hours: json['is_open_24_7'] as bool? ?? false,
      minimumPriceMinor: (json['minimum_price_minor'] as num?)?.toInt(),
      distanceMeters: (json['distance_meters'] as num?)?.toInt(),
      requiredPlan: json['required_plan'] as String?,
      currentPlan: json['current_plan'] as String? ?? 'FREE',
      isAccessible: json['is_accessible'] as bool? ?? false,
      availableStationsCount:
          (json['available_stations_count'] as num?)?.toInt() ?? 0,
      stationsCount: (json['stations_count'] as num?)?.toInt() ?? 0,
      source: json['source'] as String? ?? 'allwashing',
      isIntegrated: json['is_integrated'] as bool? ?? true,
      openingHours: json['opening_hours'] as String?,
      phone: json['phone'] as String?,
      website: json['website'] as String?,
      operator: json['operator'] as String?,
      brand: json['brand'] as String?,
      selfService: json['self_service'] as String?,
      stations:
          (json['stations'] as List<dynamic>? ?? const [])
              .map((item) => WashStation.fromJson(item as Map<String, dynamic>))
              .toList(),
      programs:
          (json['programs'] as List<dynamic>? ?? const [])
              .map((item) => WashProgram.fromJson(item as Map<String, dynamic>))
              .toList(),
    );
  }

  final String id;
  final String name;
  final String city;
  final String address;
  final double latitude;
  final double longitude;
  final bool isOpen24Hours;
  final int? minimumPriceMinor;
  final int? distanceMeters;
  final String? requiredPlan;
  final String currentPlan;
  final bool isAccessible;
  final int availableStationsCount;
  final int stationsCount;
  final String source;
  final bool isIntegrated;
  final String? openingHours;
  final String? phone;
  final String? website;
  final String? operator;
  final String? brand;
  final String? selfService;
  final List<WashStation> stations;
  final List<WashProgram> programs;

  String get minimumPriceLabel {
    final price = minimumPriceMinor;
    if (price == null) return 'Цена не указана';
    return '${(price / 100).toStringAsFixed(2)} BYN';
  }

  bool get isCatalogOnly => !isIntegrated;

  String get distanceLabel {
    final distance = distanceMeters;
    if (distance == null) return 'Минск';
    if (distance < 1000) return '$distance м';
    return '${(distance / 1000).toStringAsFixed(1)} км';
  }
}

class WashStation {
  const WashStation({
    required this.id,
    required this.number,
    required this.status,
    this.name,
    this.activeTariffVersionId,
    this.supportsAddCredit = false,
  });

  factory WashStation.fromJson(Map<String, dynamic> json) {
    return WashStation(
      id: json['id'] as String,
      number: (json['number'] as num).toInt(),
      name: json['name'] as String?,
      status: json['status'] as String,
      activeTariffVersionId: json['active_tariff_version_id'] as String?,
      supportsAddCredit: json['supports_add_credit'] as bool? ?? false,
    );
  }

  final String id;
  final int number;
  final String? name;
  final String status;
  final String? activeTariffVersionId;
  final bool supportsAddCredit;

  bool get isAvailable => status == 'AVAILABLE';
}

class WashProgram {
  const WashProgram({
    required this.id,
    required this.code,
    required this.name,
    required this.priceMinorPerMinute,
  });

  factory WashProgram.fromJson(Map<String, dynamic> json) {
    return WashProgram(
      id: json['program_id'] as String,
      code: json['program_code'] as String,
      name: json['program_name'] as String,
      priceMinorPerMinute: (json['price_minor_per_minute'] as num).toInt(),
    );
  }

  final String id;
  final String code;
  final String name;
  final int priceMinorPerMinute;

  String get priceLabel =>
      '${(priceMinorPerMinute / 100).toStringAsFixed(2)} BYN / мин';
}

class QrDetails {
  const QrDetails({
    required this.version,
    required this.carWash,
    required this.station,
    required this.programs,
  });

  factory QrDetails.fromJson(Map<String, dynamic> json) {
    final tariff = json['tariff'] as Map<String, dynamic>?;
    final rawRates = tariff?['rates'] as List<dynamic>? ?? const [];

    return QrDetails(
      version: (json['qr_version'] as num).toInt(),
      carWash: CarWash.fromJson(json['car_wash'] as Map<String, dynamic>),
      station: WashStation.fromJson(json['station'] as Map<String, dynamic>),
      programs:
          rawRates
              .map((rate) => WashProgram.fromJson(rate as Map<String, dynamic>))
              .toList(),
    );
  }

  final int version;
  final CarWash carWash;
  final WashStation station;
  final List<WashProgram> programs;
}
