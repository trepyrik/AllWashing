# Flutter mobile

В sandbox отсутствует Flutter SDK, поэтому Android/iOS platform folders не сгенерированы автоматически.

На локальной машине:

```powershell
cd apps/mobile
flutter create --platforms=android,ios --project-name all_washing_mobile .
flutter pub get
flutter analyze
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000
```

После генерации проверь, что файлы в `lib/` и зависимости из `pubspec.yaml` сохранены.

Следующий vertical slice: authentication -> nearby map -> car wash card -> QR scanner.
