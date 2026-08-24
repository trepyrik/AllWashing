import 'package:all_washing_mobile/features/car_washes/domain/car_wash_models.dart';

enum TopUpOutcome {
  waiting,
  addingCredit,
  completing,
  success,
  cancelled,
  failed,
  review,
}

TopUpOutcome topUpOutcome(String status) => switch (status) {
  'CREATED' ||
  'PAYMENT_PENDING' ||
  'CUSTOMER_ACTION_REQUIRED' => TopUpOutcome.waiting,
  'AUTHORIZED' || 'CREDIT_PENDING' => TopUpOutcome.addingCredit,
  'CREDIT_APPLIED' || 'CAPTURE_PENDING' => TopUpOutcome.completing,
  'SETTLED' => TopUpOutcome.success,
  'CANCEL_PENDING' || 'CANCELLED' => TopUpOutcome.cancelled,
  'FAILED' => TopUpOutcome.failed,
  'MANUAL_REVIEW' => TopUpOutcome.review,
  _ => TopUpOutcome.waiting,
};

String topUpStatusLabel(String status) => switch (topUpOutcome(status)) {
  TopUpOutcome.waiting => 'Завершите оплату картой',
  TopUpOutcome.addingCredit => 'Добавляем средства',
  TopUpOutcome.completing => 'Средства добавлены, завершаем оплату',
  TopUpOutcome.success => 'Средства успешно добавлены',
  TopUpOutcome.cancelled => 'Пополнение отменено',
  TopUpOutcome.failed => 'Пополнение не выполнено',
  TopUpOutcome.review => 'Пополнение проверяется',
};

bool isTopUpTerminal(String status) =>
    const {'SETTLED', 'CANCELLED', 'FAILED'}.contains(status);

class WashSession {
  const WashSession({
    required this.id,
    required this.status,
    required this.station,
    required this.remainingCreditMinor,
    required this.currency,
  });
  factory WashSession.fromJson(Map<String, dynamic> json) => WashSession(
    id: json['session_id'] as String,
    status: json['status'] as String,
    station: WashStation.fromJson(json['station'] as Map<String, dynamic>),
    remainingCreditMinor: (json['remaining_credit_minor'] as num).toInt(),
    currency: json['currency'] as String,
  );
  final String id;
  final String status;
  final WashStation station;
  final int remainingCreditMinor;
  final String currency;
  bool get canTopUp => const {'STARTED', 'ACTIVE', 'PAUSED'}.contains(status);
}

class TopUpOptions {
  const TopUpOptions({required this.currency, required this.amountsMinor});
  factory TopUpOptions.fromJson(Map<String, dynamic> json) => TopUpOptions(
    currency: json['currency'] as String,
    amountsMinor: (json['amounts_minor'] as List<dynamic>)
        .map((value) => (value as num).toInt())
        .toList(growable: false),
  );
  final String currency;
  final List<int> amountsMinor;
}

class SessionTopUp {
  const SessionTopUp({
    required this.id,
    required this.paymentId,
    required this.status,
    required this.amountMinor,
    required this.currency,
    this.checkoutUrl,
  });
  factory SessionTopUp.fromJson(Map<String, dynamic> json) => SessionTopUp(
    id: json['id'] as String,
    paymentId: json['payment_id'] as String,
    status: json['status'] as String,
    amountMinor: (json['amount_minor'] as num).toInt(),
    currency: json['currency'] as String,
    checkoutUrl: json['checkout_url'] as String?,
  );
  final String id;
  final String paymentId;
  final String status;
  final int amountMinor;
  final String currency;
  final String? checkoutUrl;
}
