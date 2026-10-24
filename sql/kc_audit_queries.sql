-- ============================================================
-- kc_audit_queries.sql
-- Keycloak IAM Audit Queries — PostgreSQL
-- ============================================================
SET search_path TO iam_audit, public;

-- QUERY 1: All login failures in last 24 hours
-- PCI DSS Req 10.2.4
SELECT
    event_time, username, ip_address, event_type, error_detail
FROM iam_audit.access_events
WHERE event_type = 'LOGIN_ERROR'
  AND event_time >= NOW() - INTERVAL '24 hours'
ORDER BY event_time DESC;

-- QUERY 2: Users with 5 or more failures in the last hour (brute force candidates)
-- Supports review of failed logins; the lockout itself is realm configuration (PCI DSS Req 8.3.4)
SELECT
    username, ip_address::TEXT,
    COUNT(*) AS failure_count,
    MIN(event_time) AS first_failure,
    MAX(event_time) AS last_failure,
    MAX(event_time) - MIN(event_time) AS attack_window
FROM iam_audit.access_events
WHERE event_type = 'LOGIN_ERROR'
  AND event_time >= NOW() - INTERVAL '1 hour'
GROUP BY username, ip_address
HAVING COUNT(*) >= 5
ORDER BY failure_count DESC;

-- QUERY 3: Privileged account activity log
-- SOC 2 CC7.2 / PCI DSS Req 10.2.1.5
SELECT
    pl.action_time, pl.action_type, pl.performed_by,
    pl.target_username, pl.target_role,
    pl.compliance_ref, pl.ticket_id, pl.justification
FROM iam_audit.provisioning_log pl
ORDER BY pl.action_time DESC;

-- QUERY 4: Users in PCI scope with active sessions
-- PCI DSS Req 8.2.8 (re-authentication after 15 minutes idle); the realm idle timeout is 1800 seconds
SELECT
    ss.username, ss.email, ss.ip_address::TEXT,
    ss.session_start, ss.last_access,
    EXTRACT(EPOCH FROM (NOW() - ss.last_access))/60 AS idle_minutes,
    CASE
        WHEN EXTRACT(EPOCH FROM (NOW() - ss.last_access))/60 > 15
        THEN 'VIOLATION — exceeds 15 min idle limit (PCI 8.2.8)'
        ELSE 'OK'
    END AS idle_status
FROM iam_audit.session_snapshots ss
JOIN iam_audit.access_events ae ON ae.username = ss.username
WHERE ae.pci_scope = TRUE
ORDER BY idle_minutes DESC;

-- QUERY 5: Segregation of Duties check
-- SOC 2 CC6.1 / PCI DSS Req 7.2
SELECT
    a.username,
    'ANALYST + ADMIN SoD VIOLATION' AS violation_type,
    'SOX ITGC CC6.1 / PCI DSS Req 7.2' AS compliance_ref
FROM (
   SELECT DISTINCT target_username FROM iam_audit.provisioning_log
    WHERE target_role = 'finance-analyst'
) a
INNER JOIN (
    SELECT DISTINCT target_username FROM iam_audit.provisioning_log
    WHERE target_role = 'finance-admin'
) b ON a.target_username = b.target_username;

-- QUERY 6: Quarterly access review report
-- SOC 2 CC6.3 / PCI DSS Req 7.2.4
SELECT
    pl.target_username AS "User",
    pl.target_role AS "Role Assigned",
    MIN(pl.action_time)::DATE AS "Provisioned Date",
    MAX(pl.action_time)::DATE AS "Last Modified Date",
    COUNT(*) FILTER (WHERE action_type = 'PROVISION') AS "Provision Events",
    COUNT(*) FILTER (WHERE action_type = 'MODIFY') AS "Modify Events",
    COUNT(*) FILTER (WHERE action_type = 'DEPROVISION') AS "Deprovision Events",
    STRING_AGG(DISTINCT pl.compliance_ref, ', ') AS "Compliance Refs"
FROM iam_audit.provisioning_log pl
GROUP BY pl.target_username, pl.target_role
ORDER BY "Provisioned Date" DESC;

-- QUERY 7: Daily authentication summary
-- PCI DSS Req 10.4.1 (daily review of security events)
SELECT
    event_time::DATE AS log_date,
    event_type,
    COUNT(*) AS event_count,
    COUNT(DISTINCT username) AS unique_users,
    COUNT(DISTINCT ip_address) AS unique_ips
FROM iam_audit.access_events
WHERE event_time >= NOW() - INTERVAL '7 days'
GROUP BY log_date, event_type
ORDER BY log_date DESC, event_count DESC;