@echo off
docker compose --env-file "%~dp0.env.example" --profile local --profile gateway down
exit /b %ERRORLEVEL%
