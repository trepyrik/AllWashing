import 'package:all_washing_mobile/features/payments/application/payment_controller.dart';
import 'package:all_washing_mobile/features/payments/data/payment_repository.dart';
import 'package:all_washing_mobile/features/top_up/data/top_up_repository.dart';
import 'package:all_washing_mobile/features/top_up/domain/top_up_models.dart';
import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';

class TopUpController extends ChangeNotifier {
  TopUpController({
    required this.gateway,
    required this.launcher,
    required this.recoveryStore,
    this.delay = _delay,
    this.pollDelays = const [
      Duration(seconds: 1),
      Duration(seconds: 2),
      Duration(seconds: 3),
      Duration(seconds: 5),
      Duration(seconds: 8),
    ],
  });
  final TopUpGateway gateway;
  final CheckoutLauncher launcher;
  final TopUpRecoveryStore recoveryStore;
  final Delay delay;
  final List<Duration> pollDelays;
  WashSession? session;
  TopUpOptions? options;
  SessionTopUp? topUp;
  bool busy = false;
  bool pollingTimedOut = false;
  bool noActiveSession = false;
  bool activeTopUpConflict = false;
  String? error;
  String? _idempotencyKey;
  String? get idempotencyKey => _idempotencyKey;

  Future<void> load() async {
    if (busy) return;
    await _run(() async {
      final pending = await recoveryStore.read();
      if (pending != null) {
        session = await gateway.getSession(pending.sessionId);
        topUp = await gateway.getTopUp(pending.sessionId, pending.topUpId);
        if (isTopUpTerminal(topUp!.status)) await recoveryStore.clear();
      } else {
        session = await gateway.getActiveSession();
      }
      if (session!.canTopUp) options = await gateway.getOptions(session!.id);
    }, notFoundMeansNoSession: true);
  }

  Future<void> create(int amountMinor) async {
    final current = session;
    if (busy || current == null || !current.canTopUp || topUp != null) return;
    _idempotencyKey ??= newIdempotencyKey();
    activeTopUpConflict = false;
    await _run(() async {
      topUp = await gateway.createTopUp(
        sessionId: current.id,
        amountMinor: amountMinor,
        idempotencyKey: _idempotencyKey!,
      );
      await recoveryStore.save(PendingTopUp(current.id, topUp!.id));
      final url = topUp!.checkoutUrl;
      if (url == null || !await launcher.open(url)) {
        throw StateError('Hosted checkout could not be opened');
      }
    }, conflictMeansActiveTopUp: true);
  }

  Future<void> recover() async {
    if (busy) return;
    final pending = await recoveryStore.read();
    if (pending == null) return;
    await _run(() async {
      topUp = await gateway.getTopUp(pending.sessionId, pending.topUpId);
      session = await gateway.getSession(pending.sessionId);
      if (isTopUpTerminal(topUp!.status)) await recoveryStore.clear();
    });
  }

  Future<void> poll() async {
    pollingTimedOut = false;
    for (final wait in pollDelays) {
      await recover();
      if (topUp == null ||
          isTopUpTerminal(topUp!.status) ||
          topUp!.status == 'MANUAL_REVIEW') {
        return;
      }
      await delay(wait);
    }
    pollingTimedOut = true;
    notifyListeners();
  }

  Future<void> _run(
    Future<void> Function() operation, {
    bool notFoundMeansNoSession = false,
    bool conflictMeansActiveTopUp = false,
  }) async {
    busy = true;
    error = null;
    notifyListeners();
    try {
      await operation();
    } on DioException catch (exception) {
      if (notFoundMeansNoSession && exception.response?.statusCode == 404) {
        noActiveSession = true;
      } else if (conflictMeansActiveTopUp &&
          exception.response?.statusCode == 409) {
        activeTopUpConflict = true;
      } else {
        error = 'Не удалось связаться с сервером. Повторите попытку.';
      }
    } catch (_) {
      error = 'Не удалось связаться с сервером. Повторите попытку.';
    } finally {
      busy = false;
      notifyListeners();
    }
  }

  static Future<void> _delay(Duration duration) =>
      Future<void>.delayed(duration);
}
