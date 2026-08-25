import 'package:all_washing_mobile/core/auth/auth_repository.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:url_launcher/url_launcher.dart';

class EditProfileScreen extends ConsumerStatefulWidget {
  const EditProfileScreen({super.key});

  @override
  ConsumerState<EditProfileScreen> createState() => _EditProfileScreenState();
}

class _EditProfileScreenState extends ConsumerState<EditProfileScreen> {
  final _firstName = TextEditingController();
  final _lastName = TextEditingController();
  bool _loaded = false;
  bool _busy = false;

  @override
  void dispose() {
    _firstName.dispose();
    _lastName.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final profile = ref.watch(authProfileProvider);
    if (!_loaded && profile.value != null) {
      _firstName.text = profile.value!['first_name'] as String? ?? '';
      _lastName.text = profile.value!['last_name'] as String? ?? '';
      _loaded = true;
    }
    return Scaffold(
      appBar: AppBar(title: const Text('Редактировать профиль')),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          TextField(controller: _firstName, decoration: const InputDecoration(labelText: 'Имя')),
          const SizedBox(height: 12),
          TextField(controller: _lastName, decoration: const InputDecoration(labelText: 'Фамилия')),
          const SizedBox(height: 20),
          FilledButton(
            onPressed: _busy
                ? null
                : () async {
                    setState(() => _busy = true);
                    try {
                      await ref.read(authRepositoryProvider).updateProfile(
                            firstName: _firstName.text.trim(),
                            lastName: _lastName.text.trim(),
                          );
                      ref.invalidate(authProfileProvider);
                      if (context.mounted) context.pop();
                    } finally {
                      if (mounted) setState(() => _busy = false);
                    }
                  },
            child: Text(_busy ? 'Сохранение…' : 'Сохранить'),
          ),
        ],
      ),
    );
  }
}

class ContactChangeScreen extends ConsumerStatefulWidget {
  const ContactChangeScreen({required this.email, super.key});

  final bool email;

  @override
  ConsumerState<ContactChangeScreen> createState() => _ContactChangeScreenState();
}

class _ContactChangeScreenState extends ConsumerState<ContactChangeScreen> {
  final _value = TextEditingController();
  final _code = TextEditingController();
  String? _challengeId;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _value.dispose();
    _code.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final auth = ref.read(authRepositoryProvider);
      if (_challengeId == null) {
        _challengeId = widget.email
            ? await auth.requestEmailChange(_value.text.trim())
            : await auth.requestPhoneChange(_value.text.trim());
        setState(() {});
      } else {
        if (widget.email) {
          await auth.verifyEmailChange(_challengeId!, _code.text.trim());
        } else {
          await auth.verifyPhoneChange(_challengeId!, _code.text.trim());
        }
        ref.invalidate(authProfileProvider);
        if (mounted) context.pop();
      }
    } catch (_) {
      if (mounted) setState(() => _error = 'Не удалось подтвердить изменение.');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final label = widget.email ? 'Новый email' : 'Новый телефон';
    return Scaffold(
      appBar: AppBar(title: Text(widget.email ? 'Изменить email' : 'Изменить телефон')),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          if (_challengeId == null)
            TextField(
              controller: _value,
              keyboardType: widget.email ? TextInputType.emailAddress : TextInputType.phone,
              autofillHints: [
                widget.email ? AutofillHints.email : AutofillHints.telephoneNumber,
              ],
              decoration: InputDecoration(labelText: label),
            )
          else ...[
            const Text('Текущее значение останется активным до подтверждения нового.'),
            const SizedBox(height: 12),
            TextField(
              controller: _code,
              keyboardType: TextInputType.number,
              autofillHints: const [AutofillHints.oneTimeCode],
              maxLength: 6,
              decoration: const InputDecoration(labelText: 'Код подтверждения'),
            ),
          ],
          if (_error != null) ...[
            const SizedBox(height: 10),
            Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ],
          const SizedBox(height: 20),
          FilledButton(
            onPressed: _busy ? null : _submit,
            child: Text(_busy ? 'Подождите…' : (_challengeId == null ? 'Отправить код' : 'Подтвердить')),
          ),
        ],
      ),
    );
  }
}

class ChangePasswordScreen extends ConsumerStatefulWidget {
  const ChangePasswordScreen({super.key});

  @override
  ConsumerState<ChangePasswordScreen> createState() => _ChangePasswordScreenState();
}

class _ChangePasswordScreenState extends ConsumerState<ChangePasswordScreen> {
  final _current = TextEditingController();
  final _next = TextEditingController();
  bool _obscure = true;
  bool _busy = false;

  @override
  void dispose() {
    _current.dispose();
    _next.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    InputDecoration decoration(String label) => InputDecoration(
          labelText: label,
          suffixIcon: IconButton(
            onPressed: () => setState(() => _obscure = !_obscure),
            icon: Icon(_obscure ? Icons.visibility_outlined : Icons.visibility_off_outlined),
          ),
        );
    return Scaffold(
      appBar: AppBar(title: const Text('Изменить пароль')),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          TextField(
            controller: _current,
            obscureText: _obscure,
            autofillHints: const [AutofillHints.password],
            decoration: decoration('Текущий пароль'),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _next,
            obscureText: _obscure,
            autofillHints: const [AutofillHints.newPassword],
            decoration: decoration('Новый пароль (не менее 12 символов)'),
          ),
          const SizedBox(height: 20),
          FilledButton(
            onPressed: _busy
                ? null
                : () async {
                    setState(() => _busy = true);
                    try {
                      await ref
                          .read(authRepositoryProvider)
                          .changePassword(_current.text, _next.text);
                      if (context.mounted) context.pop();
                    } finally {
                      if (mounted) setState(() => _busy = false);
                    }
                  },
            child: Text(_busy ? 'Сохранение…' : 'Изменить пароль'),
          ),
        ],
      ),
    );
  }
}

class PaymentMethodsScreen extends ConsumerStatefulWidget {
  const PaymentMethodsScreen({super.key});

  @override
  ConsumerState<PaymentMethodsScreen> createState() => _PaymentMethodsScreenState();
}

class _PaymentMethodsScreenState extends ConsumerState<PaymentMethodsScreen> {
  late Future<(Map<String, dynamic>, List<Map<String, dynamic>>)> _data;

  @override
  void initState() {
    super.initState();
    _reload();
  }

  void _reload() {
    final repository = ref.read(authRepositoryProvider);
    _data = () async {
      final capability = await repository.getPaymentMethodCapability();
      final methods = await repository.getPaymentMethods();
      return (capability, methods);
    }();
  }

  Future<void> _refresh() async {
    setState(_reload);
    await _data;
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Способы оплаты')),
      body: FutureBuilder<(Map<String, dynamic>, List<Map<String, dynamic>>)>(
        future: _data,
        builder: (context, snapshot) {
          if (!snapshot.hasData) {
            return const Center(child: CircularProgressIndicator());
          }
          final capability = snapshot.data!.$1;
          final methods = snapshot.data!.$2;
          final available = capability['status'] == 'AVAILABLE';
          return RefreshIndicator(
            onRefresh: _refresh,
            child: ListView(
              padding: const EdgeInsets.all(20),
              children: [
                if (!available)
                  const Card(
                    child: Padding(
                      padding: EdgeInsets.all(16),
                      child: Text(
                        'Сохранение карты пока недоступно. '
                        'Вы можете безопасно оплачивать через bePaid.',
                      ),
                    ),
                  ),
                for (final method in methods)
                  Card(
                    child: ListTile(
                      leading: const Icon(Icons.credit_card),
                      title: Text('${method['brand']} •••• ${method['last4']}'),
                      subtitle: method['is_default'] == true ? const Text('Основная') : null,
                      trailing: PopupMenuButton<String>(
                        onSelected: (value) async {
                          final id = method['id'] as String;
                          if (value == 'default') {
                            await ref.read(authRepositoryProvider).setDefaultPaymentMethod(id);
                          } else {
                            await ref.read(authRepositoryProvider).unlinkPaymentMethod(id);
                          }
                          await _refresh();
                        },
                        itemBuilder: (_) => const [
                          PopupMenuItem(value: 'default', child: Text('Сделать основной')),
                          PopupMenuItem(value: 'delete', child: Text('Удалить')),
                        ],
                      ),
                    ),
                  ),
                const SizedBox(height: 12),
                FilledButton.icon(
                  onPressed: available
                      ? () async {
                          final rawUrl = await ref.read(authRepositoryProvider).beginCardLink();
                          if (rawUrl != null) {
                            await launchUrl(
                              Uri.parse(rawUrl),
                              mode: LaunchMode.externalApplication,
                            );
                          }
                        }
                      : null,
                  icon: const Icon(Icons.add_card),
                  label: const Text('Добавить карту'),
                ),
                const SizedBox(height: 12),
                const Text(
                  'Новая карта всегда оплачивается на защищённой странице провайдера. '
                  'AllWashing не получает номер карты или CVV.',
                  textAlign: TextAlign.center,
                ),
              ],
            ),
          );
        },
      ),
    );
  }
}
