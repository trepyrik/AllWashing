import 'package:all_washing_mobile/core/config/environment.dart';
import 'package:all_washing_mobile/core/theme/app_theme.dart';
import 'package:flutter/material.dart';

class LoadFeedback extends StatelessWidget {
  const LoadFeedback({
    required this.title,
    required this.message,
    this.onRetry,
    this.showApiAddress = false,
    super.key,
  });

  final String title;
  final String message;
  final VoidCallback? onRetry;
  final bool showApiAddress;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(22),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(22),
        border: Border.all(color: AppColors.border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Icon(Icons.cloud_off_rounded, color: AppColors.primary),
          const SizedBox(height: 12),
          Text(
            title,
            style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 6),
          Text(message, style: const TextStyle(color: AppColors.muted)),
          if (showApiAddress) ...[
            const SizedBox(height: 12),
            SelectableText(
              Environment.apiBaseUrl,
              style: const TextStyle(
                color: AppColors.primary,
                fontWeight: FontWeight.w600,
              ),
            ),
          ],
          if (onRetry != null) ...[
            const SizedBox(height: 15),
            OutlinedButton.icon(
              onPressed: onRetry,
              icon: const Icon(Icons.refresh_rounded),
              label: const Text('Повторить'),
            ),
          ],
        ],
      ),
    );
  }
}
