import 'package:all_washing_mobile/features/car_washes/domain/car_wash_models.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('CarWash parses backend response', () {
    final wash = CarWash.fromJson({
      'id': 'demo-id',
      'name': 'AllWashing Demo Minsk',
      'city': 'Минск',
      'address': 'проспект Независимости, 1',
      'latitude': 53.9006,
      'longitude': 27.559,
      'is_open_24_7': true,
      'minimum_price_minor': 500,
      'distance_meters': 1250,
    });

    expect(wash.name, 'AllWashing Demo Minsk');
    expect(wash.minimumPriceLabel, '5.00 BYN');
    expect(wash.distanceLabel, '1.3 км');
    expect(wash.isOpen24Hours, isTrue);
  });

  test('QrDetails parses station and tariff programs', () {
    final details = QrDetails.fromJson({
      'qr_version': 1,
      'car_wash': {
        'id': 'demo-id',
        'name': 'AllWashing Demo Minsk',
        'city': 'Минск',
        'address': 'проспект Независимости, 1',
        'latitude': 53.9006,
        'longitude': 27.559,
        'is_open_24_7': true,
        'minimum_price_minor': 500,
      },
      'station': {
        'id': 'station-id',
        'number': 1,
        'name': 'Пост 1',
        'status': 'AVAILABLE',
      },
      'tariff': {
        'rates': [
          {
            'program_id': 'water-id',
            'program_code': 'WATER',
            'program_name': 'Вода',
            'price_minor_per_minute': 180,
          },
        ],
      },
    });

    expect(details.station.isAvailable, isTrue);
    expect(details.programs.single.priceLabel, '1.80 BYN / мин');
  });
}
