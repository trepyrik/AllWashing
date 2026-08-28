import 'package:all_washing_mobile/core/auth/auth_repository.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('parses the exact backend TokenPair JSON contract', () {
    final tokens = AuthTokenPair.fromJson({
      'access_token': 'access-value',
      'refresh_token': 'refresh-value',
      'token_type': 'bearer',
    });

    expect(tokens.accessToken, 'access-value');
    expect(tokens.refreshToken, 'refresh-value');
    expect(tokens.tokenType, 'bearer');
  });

  test('rejects malformed token responses before storage', () {
    expect(
      () => AuthTokenPair.fromJson({
        'accessToken': 'wrong-shape',
        'refreshToken': 'wrong-shape',
      }),
      throwsFormatException,
    );
  });
}
