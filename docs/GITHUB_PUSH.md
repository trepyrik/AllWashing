# Загрузка в приватный GitHub

Репозиторий уже настроен на:

```text
https://github.com/trepyrik/AllWashing.git
```

## Windows PowerShell

Git Credential Manager откроет браузер для входа в GitHub, если авторизация ещё не выполнена.

```powershell
cd D:\путь\к\AllWashing
.\scripts\push-to-github.ps1
```

## Вручную

```powershell
git remote set-url origin https://github.com/trepyrik/AllWashing.git
git branch -M main
git push -u origin main
```

Не вставляй Personal Access Token в чат, исходный код или `.env`. Используй Git Credential Manager, `gh auth login` либо SSH-ключ.

Если remote `main` уже не пустой, скрипт намеренно не делает `--force`. Сначала:

```powershell
git fetch origin
git log --oneline --graph --decorate --all
```
