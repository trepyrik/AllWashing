# AllWashing Mobile — запуск на Windows

Это клиентское Flutter-приложение для Android и iPhone. Кабинет владельца
остаётся отдельным Vue-приложением в `apps/web`, а обе части используют общий
FastAPI backend из `apps/backend`.

## Что уже умеет приложение

- Главная страница с состоянием backend и реальными мойками.
- Список моек с поиском по названию, адресу и городу.
- Карточка конкретной мойки.
- Черновой экран подписок Start, Plus и Max.
- Профиль клиента в гостевом режиме.
- Проверка QR-ссылки или токена через существующий backend.
- Отображение конкретного поста, его статуса и программ мойки.

Авторизация клиента, камера для сканирования QR, реальные платежи и активация
подписки пока не подключены.

## 1. Установить Flutter SDK

Официальная инструкция: https://docs.flutter.dev/install/manual

1. Если Git ещё не установлен, скачайте Git for Windows:
   https://git-scm.com/install/windows
2. Скачайте Flutter SDK для Windows.
3. Распакуйте его, например, в `D:\tools\flutter`.
4. Добавьте `D:\tools\flutter\bin` в переменную среды `Path`:
   `Параметры Windows → Система → О системе → Дополнительные параметры
   системы → Переменные среды → Path → Создать`.
5. Полностью закройте и заново откройте PowerShell и Visual Studio Code.
6. Проверьте:

```powershell
flutter --version
dart --version
```

## 2. Установить Android Studio и Android SDK

Официальная загрузка: https://developer.android.com/studio

1. Установите Android Studio стандартным способом.
2. Откройте Android Studio.
3. Выберите `More Actions → SDK Manager` или `Tools → SDK Manager`.
4. На вкладке `SDK Platforms` установите актуальную Android SDK Platform.
5. На вкладке `SDK Tools` установите:
   - Android SDK Build-Tools;
   - Android SDK Command-line Tools;
   - Android SDK Platform-Tools;
   - Android Emulator.
6. Примите лицензии и проверьте конфигурацию:

```powershell
flutter doctor --android-licenses
flutter doctor
```

Android Studio нужна для Android SDK и эмулятора. Редактировать код можно
по-прежнему в Visual Studio Code.

## 3. Установить расширения Visual Studio Code

В разделе Extensions установите:

- `Flutter`;
- `Dart`.

Открывайте в VS Code папку всего проекта:

```text
D:\projects\AllWashing-main
```

Код мобильного приложения находится здесь:

```text
D:\projects\AllWashing-main\apps\mobile
```

## 4. Создать Android-эмулятор

1. Откройте Android Studio.
2. Выберите `More Actions → Virtual Device Manager` или `Tools → Device Manager`.
3. Нажмите `Create Virtual Device`.
4. Выберите любой Pixel Phone.
5. Скачайте системный образ Android, если Android Studio его предложит.
6. Нажмите `Finish` и кнопку запуска рядом с созданным устройством.

Проверьте, что Flutter видит эмулятор:

```powershell
flutter devices
```

Если эмулятор не запускается, проверьте виртуализацию Intel VT-x/AMD-V в BIOS
и компоненты виртуализации Windows.

## 5. Подготовить Android-папку проекта

В архиве репозитория лежит Flutter-код, но служебная папка `android/` ещё не
сгенерирована. Выполните один раз:

```powershell
cd D:\projects\AllWashing-main\apps\mobile
.\scripts\setup_windows.ps1
```

Скрипт:

1. Генерирует `android/`, не заменяя существующие файлы в `lib/`.
2. Разрешает HTTP только для debug-сборки, чтобы приложение могло обращаться
   к локальному Docker backend.
3. Выполняет `flutter pub get`.

После этого структуру можно открыть в VS Code или через
`Android Studio → Open → D:\projects\AllWashing-main\apps\mobile`.

## 6. Проверить, что backend работает

В отдельном PowerShell:

```powershell
cd D:\projects\AllWashing-main
docker compose ps
curl.exe http://localhost:8000/health
```

Ожидаемый ответ:

```json
{"status":"ok","service":"allwashing-backend"}
```

## 7. Запустить приложение в Android-эмуляторе

Оставьте Docker и эмулятор запущенными, затем выполните:

```powershell
cd D:\projects\AllWashing-main\apps\mobile
flutter devices
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000
```

Адрес `10.0.2.2` — специальный адрес Android Emulator для обращения к
`localhost` Windows. Использовать `localhost:8000` внутри эмулятора нельзя:
там это будет сам виртуальный телефон, а не компьютер.

После первой сборки приложение откроется в эмуляторе. В терминале:

- клавиша `r` — hot reload;
- клавиша `R` — полный restart приложения;
- клавиша `q` — завершить `flutter run`.

## 8. Запустить на настоящем Android-телефоне

1. Включите режим разработчика и USB debugging на телефоне.
2. Подключите телефон кабелем и подтвердите доверие к компьютеру.
3. Выполните:

```powershell
flutter devices
adb reverse tcp:8000 tcp:8000
flutter run --dart-define=API_BASE_URL=http://127.0.0.1:8000
```

Альтернатива через Wi-Fi: найдите локальный IP компьютера командой `ipconfig`
и запустите приложение с ним:

```powershell
flutter run --dart-define=API_BASE_URL=http://192.168.1.50:8000
```

Замените `192.168.1.50` фактическим IPv4-адресом компьютера. Телефон и
компьютер должны находиться в одной сети. При необходимости разрешите входящее
подключение к порту `8000` в Windows Firewall.

## 9. Проверить QR-сценарий

1. Откройте кабинет владельца: `http://localhost:8080/owner/objects`.
2. У нужного поста нажмите `Выпустить QR`.
3. Скопируйте ссылку целиком или токен из её конца.
4. В мобильном приложении откройте `Главная → Сканировать QR`.
5. Вставьте ссылку или токен.
6. Приложение запросит `GET /api/v1/qr/{token}` и покажет мойку, пост и тариф.

## 10. Проверки проекта

```powershell
flutter analyze
flutter test
```

## iPhone / iOS

Flutter-код общий для Android и iOS. Разрабатывать интерфейс и backend-связь
можно на Windows через Android. Для генерации iOS-проекта, запуска iOS Simulator
и сборки приложения на iPhone позже понадобится Mac с Xcode.
