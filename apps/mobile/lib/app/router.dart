import 'package:all_washing_mobile/features/car_washes/presentation/car_wash_detail_screen.dart';
import 'package:all_washing_mobile/features/car_washes/presentation/washes_screen.dart';
import 'package:all_washing_mobile/features/home/presentation/home_screen.dart';
import 'package:all_washing_mobile/features/payments/presentation/payment_screen.dart';
import 'package:all_washing_mobile/features/profile/presentation/profile_screen.dart';
import 'package:all_washing_mobile/features/qr/presentation/qr_screen.dart';
import 'package:all_washing_mobile/features/shell/presentation/app_shell.dart';
import 'package:all_washing_mobile/features/subscriptions/presentation/subscription_screen.dart';
import 'package:all_washing_mobile/features/top_up/presentation/active_session_screen.dart';
import 'package:go_router/go_router.dart';

final appRouter = GoRouter(
  initialLocation: '/home',
  routes: [
    GoRoute(path: '/', redirect: (context, state) => '/home'),
    ShellRoute(
      builder: (context, state, child) => AppShell(child: child),
      routes: [
        GoRoute(path: '/home', builder: (context, state) => const HomeScreen()),
        GoRoute(path: '/washes', builder: (context, state) => const WashesScreen()),
        GoRoute(
          path: '/subscription',
          builder: (context, state) => const SubscriptionScreen(),
        ),
        GoRoute(path: '/profile', builder: (context, state) => const ProfileScreen()),
      ],
    ),
    GoRoute(
      path: '/wash/:id',
      builder: (context, state) => CarWashDetailScreen(
        carWashId: state.pathParameters['id']!,
      ),
    ),
    GoRoute(path: '/qr', builder: (context, state) => const QrEntryScreen()),
    GoRoute(path: '/session/active', builder: (context, state) => const ActiveSessionScreen()),
    GoRoute(
      path: '/station/:id/payment',
      builder: (context, state) => PaymentScreen(stationId: state.pathParameters['id']!),
    ),
    GoRoute(
      path: '/payments/:id/return',
      builder: (context, state) => PaymentStatusScreen(paymentId: state.pathParameters['id']!),
    ),
    GoRoute(
      path: '/q/:token',
      builder: (context, state) => QrDetailsScreen(
        token: state.pathParameters['token']!,
      ),
    ),
  ],
);
