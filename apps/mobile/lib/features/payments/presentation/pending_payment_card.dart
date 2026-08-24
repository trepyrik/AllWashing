import 'package:all_washing_mobile/core/theme/app_theme.dart';
import 'package:all_washing_mobile/features/payments/data/payment_repository.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

class PendingPaymentCard extends ConsumerStatefulWidget {
  const PendingPaymentCard({super.key});
  @override
  ConsumerState<PendingPaymentCard> createState() => _PendingPaymentCardState();
}

class _PendingPaymentCardState extends ConsumerState<PendingPaymentCard> {
  late Future<String?> _pending;
  @override
  void initState() {
    super.initState();
    _pending = ref.read(paymentRecoveryStoreProvider).readPendingPayment();
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<String?>(
    future: _pending,
    builder: (context, snapshot) {
      final paymentId = snapshot.data;
      if (paymentId == null) return const SizedBox.shrink();
      return Padding(
        padding: const EdgeInsets.only(bottom: 22),
        child: ListTile(
          tileColor: const Color(0xFFEAF2FF),
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(18),
          ),
          leading: const Icon(
            Icons.credit_card_rounded,
            color: AppColors.primary,
          ),
          title: const Text(
            'Платёж обрабатывается',
            style: TextStyle(fontWeight: FontWeight.w700),
          ),
          subtitle: const Text('Откройте, чтобы восстановить статус.'),
          trailing: const Icon(Icons.chevron_right_rounded),
          onTap: () => context.push('/payments/$paymentId/return'),
        ),
      );
    },
  );
}
