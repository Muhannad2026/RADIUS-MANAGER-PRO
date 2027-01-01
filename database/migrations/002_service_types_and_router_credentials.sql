-- Add service type and RouterOS management credentials.
-- nas.id is INT (signed), so nas_id must use the same type for the FK.
ALTER TABLE rmp_subscribers
    ADD COLUMN IF NOT EXISTS service_type ENUM('pppoe','hotspot') NOT NULL DEFAULT 'pppoe' AFTER enabled;

CREATE TABLE IF NOT EXISTS rmp_nas_management (
    nas_id INT NOT NULL PRIMARY KEY,
    rest_url VARCHAR(255) NOT NULL,
    api_username VARCHAR(64) NOT NULL,
    encrypted_password TEXT NOT NULL,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_rmp_nas_management_nas
        FOREIGN KEY (nas_id) REFERENCES nas(id) ON DELETE CASCADE
) ENGINE=InnoDB;