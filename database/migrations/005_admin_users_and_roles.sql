-- Additional dashboard operator accounts. Passwords are PBKDF2 hashes only.
CREATE TABLE IF NOT EXISTS rmp_admin_users (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    full_name VARCHAR(120) NOT NULL,
    username VARCHAR(64) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    role ENUM('admin','sales','support','accountant') NOT NULL DEFAULT 'support',
    enabled TINYINT(1) NOT NULL DEFAULT 1,
    last_login DATETIME NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_rmp_admin_role (role, enabled)
) ENGINE=InnoDB;
