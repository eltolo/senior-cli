@echo off
REM ============================================================
REM  publish_github.bat - Publicar senior-cli a GitHub
REM  Uso: scripts\publish_github.bat
REM ============================================================

setlocal enabledelayedexpansion

set REPO_NAME=senior-cli
set REPO_DESC=Consultor externo de alto nivel para OpenCode - CLI con DeepSeek, OpenAI y Anthropic
set GIT_USER=eltolo
set GIT_EMAIL=tolosa.jorge@gmail.com

REM Cargar token desde .env
if not exist ".env" (
    echo [ERROR] No se encontro .env en el directorio actual
    exit /b 1
)

for /f "tokens=1,2 delims==" %%a in (.env) do (
    if /i "%%a"=="git_hub_key" set GH_TOKEN=%%b
)

if "%GH_TOKEN%"=="" (
    echo [ERROR] No se encontro git_hub_key en .env
    exit /b 1
)

REM Configurar git
git config user.name "%GIT_USER%"
git config user.email "%GIT_EMAIL%"

REM Inicializar repo si no existe
if not exist ".git" (
    echo [INFO] Inicializando repo git...
    git init
    git add -A
    git commit -m "Initial commit: Senior CLI - consultor externo para OpenCode"
)

REM Verificar que .env no este staged
git diff --cached --name-only | findstr /C:".env" >nul
if %errorlevel%==0 (
    echo [WARNING] .env esta en staging. Removiendolo...
    git reset HEAD .env
)

REM Crear repo en GitHub via API
echo [INFO] Creando repo publico en GitHub...
curl -s -X POST -H "Authorization: token %GH_TOKEN%" ^
     -H "Accept: application/vnd.github+json" ^
     -d "{\"name\":\"%REPO_NAME%\",\"description\":\"%REPO_DESC%\",\"private\":false}" ^
     https://api.github.com/user/repos > nul 2>&1

if %errorlevel% neq 0 (
    echo [ERROR] No se pudo crear el repo en GitHub
    exit /b 1
)

REM Agregar remote y push
echo [INFO] Configurando remote...
git remote remove origin 2>nul
git remote add origin https://%GIT_USER%:%GH_TOKEN%@github.com/%GIT_USER%/%REPO_NAME%.git
git branch -M main

echo [INFO] Haciendo push...
git push -u origin main

if %errorlevel%==0 (
    REM Limpiar token del remote
    git remote set-url origin https://github.com/%GIT_USER%/%REPO_NAME%.git
    echo.
    echo [OK] Repo publicado en https://github.com/%GIT_USER%/%REPO_NAME%
) else (
    echo [ERROR] Fallo el push
    exit /b 1
)

endlocal
