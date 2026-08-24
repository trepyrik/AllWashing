enum PaymentOutcome {
  waiting,
  checking,
  startingWash,
  completing,
  success,
  cancelled,
  failed,
  review,
  refunding,
  refunded,
}

PaymentOutcome paymentOutcome(String status) => switch (status) {
  'CREATED' ||
  'CHECKOUT_PENDING' ||
  'CUSTOMER_ACTION_REQUIRED' => PaymentOutcome.waiting,
  'AUTHORIZATION_PENDING' => PaymentOutcome.checking,
  'AUTHORIZED' || 'EQUIPMENT_START_PENDING' => PaymentOutcome.startingWash,
  'EQUIPMENT_STARTED' || 'CAPTURE_PENDING' => PaymentOutcome.completing,
  'PAID' => PaymentOutcome.success,
  'CANCEL_PENDING' || 'CANCELLED' => PaymentOutcome.cancelled,
  'FAILED' => PaymentOutcome.failed,
  'MANUAL_REVIEW' => PaymentOutcome.review,
  'REFUND_PENDING' || 'PARTIALLY_REFUNDED' => PaymentOutcome.refunding,
  'REFUNDED' => PaymentOutcome.refunded,
  _ => PaymentOutcome.checking,
};

String paymentStatusLabel(String status) => switch (paymentOutcome(status)) {
  PaymentOutcome.waiting => 'Ожидаем оплату',
  PaymentOutcome.checking => 'Проверяем оплату',
  PaymentOutcome.startingWash => 'Оплата подтверждена, запускаем мойку',
  PaymentOutcome.completing => 'Мойка запущена, завершаем оплату',
  PaymentOutcome.success => 'Оплата прошла успешно',
  PaymentOutcome.cancelled => 'Оплата отменена',
  PaymentOutcome.failed => 'Оплата не прошла',
  PaymentOutcome.review => 'Оплата проверяется',
  PaymentOutcome.refunding => 'Возврат обрабатывается',
  PaymentOutcome.refunded => 'Средства возвращены',
};

bool isPaymentTerminal(String status) =>
    const {'PAID', 'CANCELLED', 'FAILED', 'REFUNDED'}.contains(status);

class Reservation {
  const Reservation({
    required this.id,
    required this.stationId,
    required this.status,
    required this.allowedAmountsMinor,
  });

  factory Reservation.fromJson(Map<String, dynamic> json) => Reservation(
    id: json['reservation_id'] as String,
    stationId: json['station_id'] as String,
    status: json['status'] as String,
    allowedAmountsMinor: (json['allowed_payment_amounts_minor']
            as List<dynamic>)
        .map((value) => (value as num).toInt())
        .toList(growable: false),
  );

  final String id;
  final String stationId;
  final String status;
  final List<int> allowedAmountsMinor;
}

class Payment {
  const Payment({
    required this.id,
    required this.status,
    required this.amountMinor,
    required this.cardAmountMinor,
    required this.currency,
    this.checkoutUrl,
    this.failureReason,
  });

  factory Payment.fromJson(Map<String, dynamic> json) => Payment(
    id: json['payment_id'] as String,
    status: json['status'] as String,
    amountMinor: (json['amount_minor'] as num).toInt(),
    cardAmountMinor: (json['card_amount_minor'] as num).toInt(),
    currency: json['currency'] as String,
    checkoutUrl: json['checkout_url'] as String?,
    failureReason: json['failure_reason'] as String?,
  );

  final String id;
  final String status;
  final int amountMinor;
  final int cardAmountMinor;
  final String currency;
  final String? checkoutUrl;
  final String? failureReason;
}

String moneyLabel(int amountMinor, String currency) {
  final whole = amountMinor ~/ 100;
  final fraction = (amountMinor % 100).toString().padLeft(2, '0');
  return fraction == '00' ? '$whole $currency' : '$whole,$fraction $currency';
}
