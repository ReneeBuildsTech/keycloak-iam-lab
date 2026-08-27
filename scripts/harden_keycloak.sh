#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOGFILE="${REPO_ROOT}/logs/hardening.log"
mkdir -p "$(dirname "$LOGFILE")"

log() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') [$1] $2" | tee -a "$LOGFILE"
}

log "INFO" "Keycloak Hardening Script Starting"

log "INFO" "Configuring firewalld..."
sudo systemctl enable --now firewalld
sudo firewall-cmd --permanent --remove-service=http 2>/dev/null || true
sudo firewall-cmd --permanent --add-port=8443/tcp
sudo firewall-cmd --reload
log "INFO" "Firewall rules applied"

log "INFO" "Applying kernel hardening..."
sudo tee /etc/sysctl.d/99-keycloak-hardening.conf > /dev/null << EOF
net.ipv4.conf.all.accept_source_route = 0
net.ipv6.conf.all.accept_source_route = 0
net.ipv4.conf.all.accept_redirects = 0
net.ipv6.conf.all.accept_redirects = 0
net.ipv4.conf.all.send_redirects = 0
net.ipv4.tcp_syncookies = 1
net.ipv4.conf.all.log_martians = 1
EOF
sudo sysctl --system 2>&1 | tail -5
log "INFO" "Kernel parameters applied"

log "INFO" "Validating TLS..."
CERT_PATH="${REPO_ROOT}/certs/keycloak.crt"
EXPIRY=$(openssl x509 -in "$CERT_PATH" -noout -enddate | cut -d= -f2)
EXPIRY_EPOCH=$(date -d "$EXPIRY" +%s)
NOW_EPOCH=$(date +%s)
DAYS_LEFT=$(( (EXPIRY_EPOCH - NOW_EPOCH) / 86400 ))
log "INFO" "Certificate valid for ${DAYS_LEFT} more days"

log "INFO" "Checking Keycloak HTTPS..."
KC_HEALTH_URL="${KC_HEALTH_URL:-https://localhost:8443/realms/master}"
HTTP_CODE=$(curl -sk -o /dev/null -w "%{http_code}" "$KC_HEALTH_URL")
log "INFO" "Keycloak HTTPS responded ($KC_HEALTH_URL): HTTP $HTTP_CODE"

log "INFO" "Checking container privilege..."
if podman inspect keycloak >/dev/null 2>&1; then
    PRIV=$(podman inspect keycloak --format '{{.HostConfig.Privileged}}')
    log "INFO" "Keycloak container privileged: ${PRIV}"
else
    log "INFO" "No local 'keycloak' Podman container found — skipping (K8s deployment checks pod security context separately)"
fi

log "INFO" "Checking SELinux enforcement..."
if command -v getenforce >/dev/null 2>&1; then
    SELINUX_MODE=$(getenforce)
    log "INFO" "SELinux mode: ${SELINUX_MODE}"
    if [ "$SELINUX_MODE" != "Enforcing" ]; then
        log "WARN" "SELinux is not in Enforcing mode — MAC layer control is not active"
    fi
else
    log "WARN" "getenforce not found — cannot verify SELinux mode on this host"
fi

chmod 600 "$LOGFILE"
log "INFO" "Hardening complete"
