import 'dart:async';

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
  late int _observedSessionVersion;

  @override
  void initState() {
    super.initState();
    _observedSessionVersion = ref.read(authSessionProvider);
    _session = ref.read(authRepositoryProvider).hasSession();
  }

  void _signedIn() {
    ref.read(authSessionProvider.notifier).changed();
  }

  @override
  Widget build(BuildContext context) {
    final sessionVersion = ref.watch(authSessionProvider);
    if (sessionVersion != _observedSessionVersion) {
      _observedSessionVersion = sessionVersion;
      _session = ref.read(authRepositoryProvider).hasSession();
    }
    return FutureBuilder<bool>(
      future: _session,
      builder: (context, snapshot) {
        if (!snapshot.hasData) {
          return const Scaffold(body: Center(child: CircularProgressIndicator()));
        }
        if (snapshot.data!) return widget.child;
        return Navigator(
          onGenerateRoute: (_) => MaterialPageRoute<void>(
            builder: (_) => _AccountEntry(onSignedIn: _signedIn),
          ),
        );
      },
    );
  }
}

class _AccountEntry extends ConsumerWidget {
  const _AccountEntry({required this.onSignedIn});

  final VoidCallback onSignedIn;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return DefaultTabController(
      length: 2,
      child: Scaffold(
        body: SafeArea(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(20, 28, 20, 20),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const Text(
                  'Войти в AllWashing',
                  style: TextStyle(fontSize: 29, fontWeight: FontWeight.w800),
                ),
                const SizedBox(height: 8),
                const Text('Карта, мойки, подписки и безопасная оплата — в одном аккаунте.'),
                const SizedBox(height: 24),
                const TabBar(
                  tabs: [Tab(text: 'По телефону'), Tab(text: 'Логин и пароль')],
                ),
                const SizedBox(height: 18),
                Expanded(
                  child: TabBarView(
                    children: [
                      _PhoneLogin(onSignedIn: onSignedIn),
                      _PasswordLogin(onSignedIn: onSignedIn),
                    ],
                  ),
                ),
                const Divider(),
                TextButton(
                  onPressed: () async {
                    final signedIn = await Navigator.of(context).push<bool>(
                      MaterialPageRoute<bool>(builder: (_) => const _RegistrationScreen()),
                    );
                    if (signedIn == true) onSignedIn();
                  },
                  child: const Text('Нет аккаунта? Зарегистрироваться'),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _PhoneLogin extends ConsumerStatefulWidget {
  const _PhoneLogin({required this.onSignedIn});

  final VoidCallback onSignedIn;

  @override
  ConsumerState<_PhoneLogin> createState() => _PhoneLoginState();
}

class _PhoneLoginState extends ConsumerState<_PhoneLogin> {
  final _phone = TextEditingController(text: '+375');
  final _code = TextEditingController();
  Timer? _timer;
  int _resendSeconds = 0;
  bool _requested = false;
  bool _busy = false;
  String? _developmentCode;
  String? _error;

  @override
  void dispose() {
    _timer?.cancel();
    _phone.dispose();
    _code.dispose();
    super.dispose();
  }

  void _startTimer() {
    _timer?.cancel();
    setState(() => _resendSeconds = 60);
    _timer = Timer.periodic(const Duration(seconds: 1), (timer) {
      if (!mounted) return;
      if (_resendSeconds <= 1) {
        timer.cancel();
        setState(() => _resendSeconds = 0);
      } else {
        setState(() => _resendSeconds--);
      }
    });
  }

  Future<void> _request() async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final developmentCode = await ref
          .read(authRepositoryProvider)
          .requestCode(_phone.text.trim());
      if (mounted) {
        setState(() {
          _requested = true;
          _developmentCode = developmentCode;
        });
        _startTimer();
      }
    } catch (_) {
      if (mounted) setState(() => _error = 'Не удалось отправить код. Попробуйте позже.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _verify() async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await ref
          .read(authRepositoryProvider)
          .verifyCode(_phone.text.trim(), _code.text.trim());
      widget.onSignedIn();
    } catch (_) {
      if (mounted) setState(() => _error = 'Неверный или просроченный код.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListView(
      children: [
        TextField(
          key: const Key('login-phone'),
          controller: _phone,
          enabled: !_requested && !_busy,
          keyboardType: TextInputType.phone,
          autofillHints: const [AutofillHints.telephoneNumber],
          decoration: const InputDecoration(labelText: 'Номер телефона', hintText: '+375…'),
        ),
        if (_requested) ...[
          const SizedBox(height: 14),
          Text('Код отправлен на ${_maskPhone(_phone.text)}'),
          if (_developmentCode != null)
            Text(
              'DEV code: $_developmentCode',
              key: const Key('login-development-code'),
            ),
          const SizedBox(height: 10),
          TextField(
            key: const Key('login-phone-code'),
            controller: _code,
            keyboardType: TextInputType.number,
            autofillHints: const [AutofillHints.oneTimeCode],
            maxLength: 6,
            decoration: const InputDecoration(labelText: 'Код из SMS'),
          ),
        ],
        if (_error != null) _ErrorText(_error!),
        const SizedBox(height: 16),
        FilledButton(
          onPressed: _busy ? null : (_requested ? _verify : _request),
          child: Text(_busy ? 'Подождите…' : (_requested ? 'Войти' : 'Получить код')),
        ),
        if (_requested) ...[
          TextButton(
            onPressed: _resendSeconds == 0 && !_busy ? _request : null,
            child: Text(
              _resendSeconds == 0
                  ? 'Отправить код повторно'
                  : 'Повторить через $_resendSeconds сек.',
            ),
          ),
          TextButton(
            onPressed: _busy
                ? null
                : () => setState(() {
                    _requested = false;
                    _developmentCode = null;
                    _code.clear();
                  }),
            child: const Text('Изменить номер'),
          ),
        ],
      ],
    );
  }
}

class _PasswordLogin extends ConsumerStatefulWidget {
  const _PasswordLogin({required this.onSignedIn});

  final VoidCallback onSignedIn;

  @override
  ConsumerState<_PasswordLogin> createState() => _PasswordLoginState();
}

class _PasswordLoginState extends ConsumerState<_PasswordLogin> {
  final _login = TextEditingController();
  final _password = TextEditingController();
  bool _obscure = true;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _login.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await ref
          .read(authRepositoryProvider)
          .loginPassword(_login.text.trim(), _password.text);
      widget.onSignedIn();
    } catch (_) {
      if (mounted) setState(() => _error = 'Неверный логин или пароль.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListView(
      children: [
        TextField(
          controller: _login,
          autofillHints: const [AutofillHints.username],
          textInputAction: TextInputAction.next,
          decoration: const InputDecoration(labelText: 'Логин'),
        ),
        const SizedBox(height: 14),
        _PasswordField(
          controller: _password,
          label: 'Пароль',
          obscure: _obscure,
          onToggle: () => setState(() => _obscure = !_obscure),
        ),
        if (_error != null) _ErrorText(_error!),
        const SizedBox(height: 16),
        FilledButton(
          onPressed: _busy ? null : _submit,
          child: Text(_busy ? 'Подождите…' : 'Войти'),
        ),
        TextButton(
          onPressed: () => Navigator.of(context).push<void>(
            MaterialPageRoute<void>(builder: (_) => const _PasswordResetScreen()),
          ),
          child: const Text('Забыли пароль?'),
        ),
      ],
    );
  }
}

class _RegistrationScreen extends ConsumerStatefulWidget {
  const _RegistrationScreen();

  @override
  ConsumerState<_RegistrationScreen> createState() => _RegistrationScreenState();
}

class _RegistrationScreenState extends ConsumerState<_RegistrationScreen> {
  final _firstName = TextEditingController();
  final _lastName = TextEditingController();
  final _username = TextEditingController();
  final _phone = TextEditingController(text: '+375');
  final _email = TextEditingController();
  final _password = TextEditingController();
  final _confirm = TextEditingController();
  final _code = TextEditingController();
  int _step = 0;
  bool _terms = false;
  bool _obscure = true;
  bool _busy = false;
  String? _registrationToken;
  String? _emailChallengeId;
  String? _developmentCode;
  String? _error;

  @override
  void dispose() {
    for (final controller in [
      _firstName,
      _lastName,
      _username,
      _phone,
      _email,
      _password,
      _confirm,
      _code,
    ]) {
      controller.dispose();
    }
    super.dispose();
  }

  Future<void> _next() async {
    if (_busy) return;
    if (_step == 0 && (_password.text != _confirm.text || !_terms)) {
      setState(() => _error = 'Проверьте пароли и примите условия использования.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final auth = ref.read(authRepositoryProvider);
      if (_step == 0) {
        final developmentCode = await auth.requestRegistrationPhoneCode(
          _phone.text.trim(),
        );
        setState(() {
          _step = 1;
          _developmentCode = developmentCode;
        });
      } else if (_step == 1) {
        _registrationToken = await auth.verifyRegistrationPhone(
          _phone.text.trim(),
          _code.text.trim(),
        );
        _emailChallengeId = await auth.requestRegistrationEmail(
          _registrationToken!,
          _email.text.trim(),
        );
        _developmentCode = await auth.developmentCode(_emailChallengeId!);
        _code.clear();
        setState(() => _step = 2);
      } else {
        await auth.verifyRegistrationEmail(
          _registrationToken!,
          _emailChallengeId!,
          _code.text.trim(),
        );
        await auth.register(
          registrationToken: _registrationToken!,
          username: _username.text.trim(),
          password: _password.text,
          firstName: _firstName.text.trim(),
          lastName: _lastName.text.trim(),
        );
        if (mounted) Navigator.of(context).pop(true);
      }
    } catch (_) {
      if (mounted) setState(() => _error = 'Не удалось продолжить. Проверьте данные и код.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Создание аккаунта')),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            LinearProgressIndicator(value: (_step + 1) / 3),
            const SizedBox(height: 18),
            Text(
              ['Данные аккаунта', 'Подтверждение телефона', 'Подтверждение email'][_step],
              style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w800),
            ),
            const SizedBox(height: 18),
            if (_step == 0) ...[
              TextField(controller: _firstName, decoration: const InputDecoration(labelText: 'Имя')),
              TextField(
                controller: _lastName,
                decoration: const InputDecoration(labelText: 'Фамилия'),
              ),
              TextField(
                controller: _username,
                autofillHints: const [AutofillHints.newUsername],
                decoration: const InputDecoration(labelText: 'Логин'),
              ),
              TextField(
                controller: _phone,
                keyboardType: TextInputType.phone,
                autofillHints: const [AutofillHints.telephoneNumber],
                decoration: const InputDecoration(labelText: 'Телефон', hintText: '+375…'),
              ),
              TextField(
                controller: _email,
                keyboardType: TextInputType.emailAddress,
                autofillHints: const [AutofillHints.email],
                decoration: const InputDecoration(labelText: 'Email'),
              ),
              _PasswordField(
                controller: _password,
                label: 'Пароль (не менее 12 символов)',
                obscure: _obscure,
                newPassword: true,
                onToggle: () => setState(() => _obscure = !_obscure),
              ),
              _PasswordField(
                controller: _confirm,
                label: 'Повторите пароль',
                obscure: _obscure,
                newPassword: true,
                onToggle: () => setState(() => _obscure = !_obscure),
              ),
              CheckboxListTile(
                value: _terms,
                contentPadding: EdgeInsets.zero,
                onChanged: (value) => setState(() => _terms = value ?? false),
                title: const Text('Я принимаю условия использования'),
              ),
            ] else ...[
              Text(
                _step == 1
                    ? 'Введите код, отправленный на ${_maskPhone(_phone.text)}'
                    : 'Введите код из письма для ${_maskEmail(_email.text)}',
              ),
              if (_developmentCode != null)
                Text(
                  'DEV code: $_developmentCode',
                  key: const Key('registration-development-code'),
                ),
              const SizedBox(height: 12),
              TextField(
                controller: _code,
                keyboardType: TextInputType.number,
                autofillHints: const [AutofillHints.oneTimeCode],
                maxLength: 6,
                decoration: const InputDecoration(labelText: 'Шестизначный код'),
              ),
            ],
            if (_error != null) _ErrorText(_error!),
            const SizedBox(height: 18),
            FilledButton(
              onPressed: _busy ? null : _next,
              child: Text(_busy ? 'Подождите…' : (_step == 2 ? 'Завершить' : 'Продолжить')),
            ),
          ],
        ),
      ),
    );
  }
}

class _PasswordResetScreen extends ConsumerStatefulWidget {
  const _PasswordResetScreen();

  @override
  ConsumerState<_PasswordResetScreen> createState() => _PasswordResetScreenState();
}

class _PasswordResetScreenState extends ConsumerState<_PasswordResetScreen> {
  final _identifier = TextEditingController();
  final _code = TextEditingController();
  final _password = TextEditingController();
  int _step = 0;
  bool _busy = false;
  bool _obscure = true;
  String? _requestId;
  String? _resetToken;
  String? _developmentCode;
  String? _error;

  @override
  void dispose() {
    _identifier.dispose();
    _code.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _next() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final auth = ref.read(authRepositoryProvider);
      if (_step == 0) {
        _requestId = await auth.requestPasswordReset(_identifier.text.trim());
        final developmentCode = await auth.developmentCode(_requestId!);
        if (!mounted) return;
        setState(() {
          _developmentCode = developmentCode;
          if (developmentCode != null) _code.text = developmentCode;
          _step = 1;
        });
      } else if (_step == 1) {
        _resetToken = await auth.verifyPasswordReset(_requestId!, _code.text.trim());
        setState(() => _step = 2);
      } else {
        await auth.completePasswordReset(_resetToken!, _password.text);
        if (mounted) Navigator.of(context).pop();
      }
    } catch (_) {
      if (mounted) setState(() => _error = 'Не удалось восстановить пароль. Проверьте данные.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Восстановление пароля')),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          const Text(
            'Мы не сообщаем, существует ли аккаунт. Код придёт в подтверждённый канал.',
          ),
          const SizedBox(height: 18),
          if (_step == 0)
            TextField(
              controller: _identifier,
              autofillHints: const [AutofillHints.username],
              decoration: const InputDecoration(labelText: 'Логин, email или телефон'),
            )
          else if (_step == 1)
            Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (_developmentCode != null)
                  Text(
                    'DEV code: $_developmentCode',
                    key: const Key('password-reset-development-code'),
                  ),
                TextField(
                  controller: _code,
                  keyboardType: TextInputType.number,
                  autofillHints: const [AutofillHints.oneTimeCode],
                  maxLength: 6,
                  decoration: const InputDecoration(labelText: 'Код подтверждения'),
                ),
              ],
            )
          else
            _PasswordField(
              controller: _password,
              label: 'Новый пароль',
              obscure: _obscure,
              newPassword: true,
              onToggle: () => setState(() => _obscure = !_obscure),
            ),
          if (_error != null) _ErrorText(_error!),
          const SizedBox(height: 18),
          FilledButton(
            onPressed: _busy ? null : _next,
            child: Text(_busy ? 'Подождите…' : (_step == 2 ? 'Сохранить пароль' : 'Продолжить')),
          ),
        ],
      ),
    );
  }
}

class _PasswordField extends StatelessWidget {
  const _PasswordField({
    required this.controller,
    required this.label,
    required this.obscure,
    required this.onToggle,
    this.newPassword = false,
  });

  final TextEditingController controller;
  final String label;
  final bool obscure;
  final VoidCallback onToggle;
  final bool newPassword;

  @override
  Widget build(BuildContext context) {
    return TextField(
      controller: controller,
      obscureText: obscure,
      enableSuggestions: false,
      autocorrect: false,
      autofillHints: [newPassword ? AutofillHints.newPassword : AutofillHints.password],
      decoration: InputDecoration(
        labelText: label,
        suffixIcon: IconButton(
          onPressed: onToggle,
          icon: Icon(obscure ? Icons.visibility_outlined : Icons.visibility_off_outlined),
        ),
      ),
    );
  }
}

class _ErrorText extends StatelessWidget {
  const _ErrorText(this.message);

  final String message;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(top: 12),
      child: Text(message, style: TextStyle(color: Theme.of(context).colorScheme.error)),
    );
  }
}

String _maskPhone(String value) {
  final digits = value.replaceAll(RegExp(r'\D'), '');
  if (digits.length < 4) return value;
  return '+${digits.substring(0, 3)} •• ••• ${digits.substring(digits.length - 4)}';
}

String _maskEmail(String value) {
  final parts = value.split('@');
  if (parts.length != 2 || parts.first.isEmpty) return value;
  return '${parts.first.substring(0, 1)}•••@${parts.last}';
}
