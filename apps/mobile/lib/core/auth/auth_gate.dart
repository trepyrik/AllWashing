import 'package:all_washing_mobile/core/auth/auth_repository.dart';
import 'package:all_washing_mobile/core/auth/token_store.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

class AuthGate extends ConsumerStatefulWidget {
  const AuthGate({required this.child, super.key});

  final Widget child;

  @override
  ConsumerState<AuthGate> createState() => _AuthGateState();
}

class _AuthGateState extends ConsumerState<AuthGate> {
  late Future<bool> _session;

  @override
  void initState() {
    super.initState();
    _session = ref.read(authRepositoryProvider).hasSession();
  }

  @override
  Widget build(BuildContext context) {
    ref.watch(authSessionProvider);
    return FutureBuilder<bool>(
      future: _session,
      builder: (context, snapshot) {
        if (!snapshot.hasData) {
          return const Scaffold(
            body: Center(child: CircularProgressIndicator()),
          );
        }
        if (snapshot.data!) return widget.child;
        return Navigator(
          onGenerateRoute:
              (_) => MaterialPageRoute<void>(
                builder:
                    (_) => Scaffold(
                      body: SafeArea(
                        child: _OtpSignIn(
                          onSignedIn: () {
                            ref.read(authSessionProvider.notifier).changed();
                            setState(() => _session = Future.value(true));
                          },
                        ),
                      ),
                    ),
              ),
        );
      },
    );
  }
}

class _OtpSignIn extends ConsumerStatefulWidget {
  const _OtpSignIn({required this.onSignedIn});

  final VoidCallback onSignedIn;

  @override
  ConsumerState<_OtpSignIn> createState() => _OtpSignInState();
}

class _OtpSignInState extends ConsumerState<_OtpSignIn> {
  final _phone = TextEditingController();
  final _code = TextEditingController();
  bool _codeRequested = false;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _phone.dispose();
    _code.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final auth = ref.read(authRepositoryProvider);
      if (!_codeRequested) {
        await auth.requestCode(_phone.text.trim());
        if (mounted) setState(() => _codeRequested = true);
      } else {
        await auth.verifyCode(_phone.text.trim(), _code.text.trim());
        widget.onSignedIn();
      }
    } catch (_) {
      if (mounted) {
        setState(
          () => _error = 'Не удалось выполнить вход. Попробуйте ещё раз.',
        );
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        const Text(
          'Войдите в AllWashing',
          style: TextStyle(fontSize: 24, fontWeight: FontWeight.w800),
        ),
        const SizedBox(height: 8),
        const Text(
          'Карта, подписки и оплата доступны после входа по номеру телефона.',
        ),
        const SizedBox(height: 20),
        TextField(
          controller: _phone,
          enabled: !_codeRequested && !_busy,
          keyboardType: TextInputType.phone,
          decoration: const InputDecoration(labelText: 'Номер телефона'),
        ),
        if (_codeRequested) ...[
          const SizedBox(height: 12),
          TextField(
            controller: _code,
            enabled: !_busy,
            keyboardType: TextInputType.number,
            maxLength: 6,
            decoration: const InputDecoration(labelText: 'Код из SMS'),
          ),
        ],
        if (_error != null) ...[
          const SizedBox(height: 8),
          Text(
            _error!,
            style: TextStyle(color: Theme.of(context).colorScheme.error),
          ),
        ],
        const SizedBox(height: 16),
        FilledButton(
          onPressed: _busy ? null : _submit,
          child: Text(
            _busy ? 'Подождите…' : (_codeRequested ? 'Войти' : 'Получить код'),
          ),
        ),
      ],
    );
  }
}
