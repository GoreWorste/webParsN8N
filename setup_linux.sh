#!/usr/bin/env bash
set -euo pipefail

echo "[setup] Starting Linux bootstrap..."

SUDO=""
if [ "$(id -u)" -ne 0 ] && command -v sudo >/dev/null 2>&1; then
  SUDO="sudo"
fi

if command -v apt-get >/dev/null 2>&1; then
  echo "[setup] Detected apt-based distro."
  ${SUDO} apt-get update
  ${SUDO} apt-get install -y --no-install-recommends \
    python3-venv python3-pip \
    ca-certificates curl gnupg unzip git \
    fonts-liberation libasound2 libatk-bridge2.0-0 libatk1.0-0 libc6 \
    libcairo2 libcups2 libdbus-1-3 libdrm2 libexpat1 libfontconfig1 \
    libgbm1 libglib2.0-0 libgtk-3-0 libnspr4 libnss3 libpango-1.0-0 \
    libpangocairo-1.0-0 libstdc++6 libx11-6 libx11-xcb1 libxcb1 \
    libxcomposite1 libxcursor1 libxdamage1 libxext6 libxfixes3 libxi6 \
    libxrandr2 libxrender1 libxss1 libxtst6 xdg-utils || \
  ${SUDO} apt-get install -y --no-install-recommends \
    python3-venv python3-pip \
    ca-certificates curl gnupg unzip git \
    fonts-liberation libasound2t64 libatk-bridge2.0-0 libatk1.0-0 libc6 \
    libcairo2 libcups2 libdbus-1-3 libdrm2 libexpat1 libfontconfig1 \
    libgbm1 libglib2.0-0 libgtk-3-0 libnspr4 libnss3 libpango-1.0-0 \
    libpangocairo-1.0-0 libstdc++6 libx11-6 libx11-xcb1 libxcb1 \
    libxcomposite1 libxcursor1 libxdamage1 libxext6 libxfixes3 libxi6 \
    libxrandr2 libxrender1 libxss1 libxtst6 xdg-utils

  if ! command -v google-chrome >/dev/null 2>&1 && ! command -v google-chrome-stable >/dev/null 2>&1 && ! command -v chromium >/dev/null 2>&1 && ! command -v chromium-browser >/dev/null 2>&1; then
    echo "[setup] Installing Google Chrome..."
    curl -fsSL https://dl.google.com/linux/linux_signing_key.pub | ${SUDO} gpg --dearmor -o /etc/apt/trusted.gpg.d/google-chrome.gpg
    echo "deb [arch=amd64] http://dl.google.com/linux/chrome/deb/ stable main" | ${SUDO} tee /etc/apt/sources.list.d/google-chrome.list >/dev/null
    ${SUDO} apt-get update
    ${SUDO} apt-get install -y --no-install-recommends google-chrome-stable || true
    if ! command -v google-chrome >/dev/null 2>&1 && ! command -v google-chrome-stable >/dev/null 2>&1; then
      echo "[setup] Falling back to Chromium..."
      ${SUDO} apt-get install -y --no-install-recommends chromium-browser chromium || true
    fi
  fi
elif command -v dnf >/dev/null 2>&1; then
  echo "[setup] Detected dnf-based distro."
  ${SUDO} dnf install -y \
    python3 python3-pip python3-virtualenv \
    git curl ca-certificates unzip \
    alsa-lib atk at-spi2-atk cairo cups-libs dbus-libs \
    libdrm libXcomposite libXcursor libXdamage libXext libXfixes \
    libXi libXrandr libXrender libXtst pango gtk3 nss nspr \
    xdg-utils || true
  ${SUDO} dnf install -y google-chrome-stable chromium || true
elif command -v pacman >/dev/null 2>&1; then
  echo "[setup] Detected pacman-based distro."
  ${SUDO} pacman -Sy --noconfirm \
    python python-pip python-virtualenv \
    git curl ca-certificates unzip \
    alsa-lib atk at-spi2-atk cairo cups dbus libdrm \
    libxcomposite libxcursor libxdamage libxext libxfixes \
    libxi libxrandr libxrender libxtst pango gtk3 nss nspr xdg-utils || true
  ${SUDO} pacman -Sy --noconfirm chromium || true
elif command -v apk >/dev/null 2>&1; then
  echo "[setup] Detected apk-based distro."
  ${SUDO} apk add --no-cache \
    python3 py3-pip py3-virtualenv \
    git curl ca-certificates unzip \
    chromium chromium-chromedriver \
    nss freetype harfbuzz ttf-freefont || true
else
  echo "[setup] Unknown package manager. Skipping system package installation."
fi

echo "[setup] Installing Python dependencies..."
if ! command -v python3 >/dev/null 2>&1; then
  echo "[setup][ERROR] python3 is not installed."
  exit 1
fi

if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi
source .venv/bin/activate
python -m ensurepip --upgrade || true
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt

if command -v google-chrome >/dev/null 2>&1 || command -v google-chrome-stable >/dev/null 2>&1 || command -v chromium >/dev/null 2>&1 || command -v chromium-browser >/dev/null 2>&1; then
  echo "[setup] Browser detected: OK"
else
  echo "[setup][WARN] No Chrome/Chromium binary found in PATH."
fi

echo "[setup] Done."
