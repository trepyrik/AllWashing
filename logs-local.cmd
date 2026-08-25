@echo off
docker compose --env-file "%~dp0.env.example" --profile local --profile gateway logs --follow backend mobile-web web wash-gateway dev-worker
exit /b %ERRORLEVEL%
