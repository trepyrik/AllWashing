import 'package:all_washing_mobile/features/car_washes/presentation/car_wash_detail_screen.dart';
import 'package:all_washing_mobile/features/car_washes/presentation/washes_screen.dart';
import 'package:all_washing_mobile/features/map/presentation/map_screen.dart';
import 'package:all_washing_mobile/features/payments/presentation/payment_screen.dart';
import 'package:all_washing_mobile/features/profile/presentation/account_management_screens.dart';
import 'package:all_washing_mobile/features/profile/presentation/profile_screen.dart';
import 'package:all_washing_mobile/features/qr/presentation/qr_screen.dart';
import 'package:all_washing_mobile/features/shell/presentation/app_shell.dart';
import 'package:all_washing_mobile/features/subscriptions/presentation/subscription_screen.dart';
import 'package:all_washing_mobile/features/top_up/presentation/active_session_screen.dart';
import 'package:go_router/go_router.dart';

final appRouter = GoRouter(
  initialLocation: '/map',
  routes: [
    GoRoute(path: '/', redirect: (context, state) => '/map'),
    GoRoute(path: '/home', redirect: (context, state) => '/map'),
    ShellRoute(
      builder: (context, state, child) => AppShell(child: child),
      routes: [
        GoRoute(path: '/map', builder: (context, state) => const MapScreen()),
        GoRoute(
          path: '/washes',
          builder: (context, state) => const WashesScreen(),
        ),
        GoRoute(
          path: '/subscription',
          builder: (context, state) => const SubscriptionScreen(),
        ),
        GoRoute(
          path: '/profile',
          builder: (context, state) => const ProfileScreen(),
        ),
      ],
    ),
    GoRoute(
      path: '/wash/:id',
      builder:
          (context, state) =>
              CarWashDetailScreen(carWashId: state.pathParameters['id']!),
    ),
    GoRoute(path: '/qr', builder: (context, state) => const QrEntryScreen()),
    GoRoute(
      path: '/session/active',
      builder: (context, state) => const ActiveSessionScreen(),
    ),
    GoRoute(
      path: '/station/:id/payment',
      builder:
          (context, state) =>
              PaymentScreen(stationId: state.pathParameters['id']!),
    ),
    GoRoute(
      path: '/payments/:id/return',
      builder:
          (context, state) =>
              PaymentStatusScreen(paymentId: state.pathParameters['id']!),
    ),
    GoRoute(
      path: '/profile/edit',
      builder: (context, state) => const EditProfileScreen(),
    ),
    GoRoute(
      path: '/profile/change-phone',
      builder: (context, state) => const ContactChangeScreen(email: false),
    ),
    GoRoute(
      path: '/profile/change-email',
      builder: (context, state) => const ContactChangeScreen(email: true),
    ),
    GoRoute(
      path: '/profile/change-password',
      builder: (context, state) => const ChangePasswordScreen(),
    ),
    GoRoute(
      path: '/profile/payment-methods',
      builder: (context, state) => const PaymentMethodsScreen(),
    ),
    GoRoute(
      path: '/q/:token',
      builder:
          (context, state) =>
              QrDetailsScreen(token: state.pathParameters['token']!),
    ),
  ],
);
