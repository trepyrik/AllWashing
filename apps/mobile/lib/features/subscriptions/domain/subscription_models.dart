class SubscriptionPlan {
  const SubscriptionPlan({
    required this.id,
    required this.code,
    required this.name,
    required this.description,
    required this.priceMinor,
    required this.currency,
    required this.durationDays,
    required this.isActive,
    required this.isCurrent,
    required this.isPurchasable,
    required this.includedWashCount,
  });

  factory SubscriptionPlan.fromJson(Map<String, dynamic> json) =>
      SubscriptionPlan(
        id: json['id'] as String,
        code: json['code'] as String,
        name: json['name'] as String,
        description: json['description'] as String,
        priceMinor: (json['price_minor'] as num).toInt(),
        currency: json['currency'] as String,
        durationDays: (json['duration_days'] as num).toInt(),
        isActive: json['is_active'] as bool,
        isCurrent: json['is_current'] as bool,
        isPurchasable: json['is_purchasable'] as bool,
        includedWashCount: (json['included_wash_count'] as num).toInt(),
      );

  final String id;
  final String code;
  final String name;
  final String description;
  final int priceMinor;
  final String currency;
  final int durationDays;
  final bool isActive;
  final bool isCurrent;
  final bool isPurchasable;
  final int includedWashCount;

  String get priceLabel =>
      priceMinor == 0
          ? 'Бесплатно'
          : '${(priceMinor / 100).toStringAsFixed(2)} $currency / $durationDays дн.';
}

class CurrentSubscription {
  const CurrentSubscription({
    required this.code,
    required this.name,
    this.expiresAt,
  });

  factory CurrentSubscription.fromJson(Map<String, dynamic> json) =>
      CurrentSubscription(
        code: json['code'] as String,
        name: json['name'] as String,
        expiresAt:
            json['expires_at'] == null
                ? null
                : DateTime.parse(json['expires_at'] as String),
      );

  final String code;
  final String name;
  final DateTime? expiresAt;
}

class SubscriptionPurchase {
  const SubscriptionPurchase({
    required this.orderId,
    required this.paymentId,
    required this.status,
    required this.paymentStatus,
    required this.amountMinor,
    required this.currency,
    this.checkoutUrl,
  });

  factory SubscriptionPurchase.fromJson(Map<String, dynamic> json) =>
      SubscriptionPurchase(
        orderId: json['order_id'] as String,
        paymentId: json['payment_id'] as String,
        status: json['status'] as String,
        paymentStatus: json['payment_status'] as String,
        amountMinor: (json['amount_minor'] as num).toInt(),
        currency: json['currency'] as String,
        checkoutUrl: json['checkout_url'] as String?,
      );

  final String orderId;
  final String paymentId;
  final String status;
  final String paymentStatus;
  final int amountMinor;
  final String currency;
  final String? checkoutUrl;
}
