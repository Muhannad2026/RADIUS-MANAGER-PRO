-- Persistent administrator-selected RouterOS provisioning mode.
CREATE TABLE IF NOT EXISTS rmp_settings (
    setting_key VARCHAR(64) NOT NULL PRIMARY KEY,
    setting_value VARCHAR(255) NOT NULL,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB;

INSERT INTO rmp_settings(setting_key, setting_value)
VALUES ('router_setup_mode', 'manual')
ON DUPLICATE KEY UPDATE setting_key=VALUES(setting_key);
