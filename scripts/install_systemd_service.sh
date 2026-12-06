#!/usr/bin/env bash
set -euo pipefail

SERVICE_NAME="spryteai"
UNIT_PATH="/etc/systemd/system/${SERVICE_NAME}.service"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run this installer with sudo: sudo $0 <linux-user>" >&2
  exit 2
fi

SERVICE_USER="${1:-${SUDO_USER:-}}"
if [[ -z "${SERVICE_USER}" || "${SERVICE_USER}" == "root" ]]; then
  echo "Usage: sudo $0 <linux-user>" >&2
  echo "Pass the Linux account that owns or can read the SpryteAI checkout." >&2
  exit 2
fi

if ! id "${SERVICE_USER}" >/dev/null 2>&1; then
  echo "ERROR: Linux user '${SERVICE_USER}' does not exist." >&2
  exit 2
fi

if ! command -v systemctl >/dev/null 2>&1; then
  echo "ERROR: systemctl was not found. This installer requires systemd." >&2
  exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
VENV_PYTHON="${ROOT_DIR}/.venv/bin/python"
ENTRYPOINT="${ROOT_DIR}/main.py"
CONFIG_FILE="${ROOT_DIR}/config/config.json"

for required in "${VENV_PYTHON}" "${ENTRYPOINT}" "${CONFIG_FILE}"; do
  if [[ ! -f "${required}" ]]; then
    echo "ERROR: Required SpryteAI file was not found: ${required}" >&2
    exit 2
  fi
done

if [[ ! -x "${VENV_PYTHON}" ]]; then
  echo "ERROR: The virtual-environment Python is not executable: ${VENV_PYTHON}" >&2
  exit 2
fi

if ! runuser -u "${SERVICE_USER}" -- test -r "${CONFIG_FILE}"; then
  echo "ERROR: '${SERVICE_USER}' cannot read ${CONFIG_FILE}." >&2
  exit 2
fi

cat > "${UNIT_PATH}" <<UNIT
[Unit]
Description=SpryteAI Discord bot
Wants=network-online.target
After=network-online.target

[Service]
Type=simple
User=${SERVICE_USER}
WorkingDirectory=${ROOT_DIR}
Environment=PYTHONUNBUFFERED=1
EnvironmentFile=-${ROOT_DIR}/.env
ExecStart=${VENV_PYTHON} ${ENTRYPOINT}
KillSignal=SIGINT
TimeoutStopSec=30
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT

chmod 0644 "${UNIT_PATH}"
systemctl daemon-reload
systemctl enable --now "${SERVICE_NAME}.service"

echo "SpryteAI is enabled to start at boot and is running under ${SERVICE_USER}."
echo "Status: sudo systemctl status ${SERVICE_NAME}"
echo "Logs:   sudo journalctl -u ${SERVICE_NAME} -f"
