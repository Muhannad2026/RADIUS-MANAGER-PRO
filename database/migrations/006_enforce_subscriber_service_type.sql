-- Enforce the selected access service for existing subscribers as well as new accounts.
-- Re-runnable: replace only the Service-Type check rows belonging to managed subscribers.
DELETE rc
FROM radcheck AS rc
INNER JOIN rmp_subscribers AS s ON s.username = rc.username
WHERE rc.attribute = 'Service-Type';

INSERT INTO radcheck (username, attribute, op, value)
SELECT
    username,
    'Service-Type',
    ':=',
    CASE
        WHEN service_type = 'hotspot' THEN 'Login-User'
        ELSE 'Framed-User'
    END
FROM rmp_subscribers;
