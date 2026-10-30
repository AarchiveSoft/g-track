-- SQL Anywhere 16 – DRAFT for the later database import. Not executed or tested yet;
-- table/column names are placeholders until the target schema is decided.

-- 1) Target table. scan_id (UUID from the phone) makes retries idempotent.
CREATE TABLE tracking_number (
    id              INTEGER       NOT NULL DEFAULT AUTOINCREMENT PRIMARY KEY,
    scan_id         VARCHAR(36)   NOT NULL UNIQUE,
    tracking_number VARCHAR(64)   NOT NULL,
    carrier         VARCHAR(20)   NULL,
    scanned_at      TIMESTAMP     NULL,
    device          VARCHAR(100)  NULL,
    imported_at     TIMESTAMP     NOT NULL DEFAULT CURRENT TIMESTAMP
);

-- 2) Import procedure used by every route (web service, ODBC from the desktop receiver, ...).
CREATE OR REPLACE PROCEDURE sp_import_tracking_number(
    IN p_scan_id         VARCHAR(36),
    IN p_tracking_number VARCHAR(64),
    IN p_carrier         VARCHAR(20),
    IN p_scanned_at      VARCHAR(40),
    IN p_device          VARCHAR(100)
)
BEGIN
    IF NOT EXISTS (SELECT 1 FROM tracking_number WHERE scan_id = p_scan_id) THEN
        INSERT INTO tracking_number (scan_id, tracking_number, carrier, scanned_at, device)
        VALUES (p_scan_id, p_tracking_number, p_carrier,
                -- phone sends ISO-8601 UTC, e.g. 2026-10-27T08:00:00Z
                CAST(REPLACE(REPLACE(p_scanned_at, 'T', ' '), 'Z', '') AS TIMESTAMP),
                p_device);
    END IF;
END;

-- 3) Optional: route 1 – let the phone talk to the database server directly over HTTP.
--    Requires starting the server with an HTTP listener, e.g.  dbsrv16 ... -xs http(port=8081)
--    and a dedicated low-privilege user. The service variables (:scanId etc.) come from the
--    form-encoded POST body, so the app's channel would send application/x-www-form-urlencoded.
--
-- CREATE SERVICE "tracking/scan"
--     TYPE 'RAW'
--     AUTHORIZATION ON           -- HTTP basic auth against a database user
--     METHODS 'POST'
--     AS CALL sp_import_tracking_number(:scanId, :trackingNumber, :carrier, :scannedAt, :device);
