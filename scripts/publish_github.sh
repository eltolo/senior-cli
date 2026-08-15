#!/usr/bin/env bash
# ============================================================
#  publish_github.sh - Publicar senior-cli a GitHub
#  Uso: ./scripts/publish_github.sh
# ============================================================
set -euo pipefail

REPO_NAME="senior-cli"
REPO_DESC="Consultor externo de alto nivel para OpenCode - CLI con DeepSeek, OpenAI y Anthropic"
GIT_USER="eltolo"
GIT_EMAIL="tolosa.jorge@gmail.com"

# Cargar token desde .env
if [[ ! -f ".env" ]]; then
    echo "[ERROR] No se encontro .env en el directorio actual"
    exit 1
fi

GH_TOKEN=$(grep -E "^git_hub_key=" .env | cut -d'=' -f2- | tr -d '[:space:]')

if [[ -z "$GH_TOKEN" ]]; then
    echo "[ERROR] No se encontro git_hub_key en .env"
    exit 1
fi

# Configurar git
git config user.name "$GIT_USER"
git config user.email "$GIT_EMAIL"

# Inicializar repo si no existe
if [[ ! -d ".git" ]]; then
    echo "[INFO] Inicializando repo git..."
    git init
    git add -A
    git commit -m "Initial commit: Senior CLI - consultor externo para OpenCode"
fi

# Verificar que .env no este staged
if git diff --cached --name-only | grep -qx ".env"; then
    echo "[WARNING] .env esta en staging. Removiendolo..."
    git reset HEAD .env
fi

# Crear repo en GitHub via API
echo "[INFO] Creando repo publico en GitHub..."
HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" -X POST \
    -H "Authorization: token $GH_TOKEN" \
    -H "Accept: application/vnd.github+json" \
    -d "{\"name\":\"$REPO_NAME\",\"description\":\"$REPO_DESC\",\"private\":false}" \
    https://api.github.com/user/repos)

if [[ "$HTTP_CODE" != "201" && "$HTTP_CODE" != "422" ]]; then
    echo "[ERROR] No se pudo crear el repo (HTTP $HTTP_CODE)"
    exit 1
fi

# Agregar remote y push
echo "[INFO] Configurando remote..."
git remote remove origin 2>/dev/null || true
git remote add origin "https://${GIT_USER}:${GH_TOKEN}@github.com/${GIT_USER}/${REPO_NAME}.git"
git branch -M main

echo "[INFO] Haciendo push..."
if git push -u origin main; then
    # Limpiar token del remote
    git remote set-url origin "https://github.com/${GIT_USER}/${REPO_NAME}.git"
    echo ""
    echo "[OK] Repo publicado en https://github.com/${GIT_USER}/${REPO_NAME}"
else
    echo "[ERROR] Fallo el push"
    exit 1
fi
