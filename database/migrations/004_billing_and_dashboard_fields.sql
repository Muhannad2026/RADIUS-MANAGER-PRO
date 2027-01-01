-- Billing and original dashboard metadata.
-- Existing records are preserved; new fields receive safe defaults.
ALTER TABLE rmp_plans
    ADD COLUMN IF NOT EXISTS price BIGINT UNSIGNED NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS data_limit VARCHAR(64) NOT NULL DEFAULT 'غير محدود',
    ADD COLUMN IF NOT EXISTS devices INT UNSIGNED NOT NULL DEFAULT 1;

ALTER TABLE rmp_subscribers
    ADD COLUMN IF NOT EXISTS phone VARCHAR(32) NULL,
    ADD COLUMN IF NOT EXISTS router_id INT NULL,
    ADD COLUMN IF NOT EXISTS framed_ip VARCHAR(45) NULL,
    ADD COLUMN IF NOT EXISTS mac_address VARCHAR(17) NULL;

CREATE TABLE IF NOT EXISTS rmp_invoices (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    subscriber_id BIGINT UNSIGNED NOT NULL,
    amount DECIMAL(14,2) NOT NULL,
    paid DECIMAL(14,2) NOT NULL DEFAULT 0,
    invoice_date DATE NOT NULL,
    method VARCHAR(80) NOT NULL DEFAULT 'غير محدد',
    notes VARCHAR(500) NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_rmp_invoice_date (invoice_date),
    INDEX idx_rmp_invoice_subscriber (subscriber_id),
    CONSTRAINT fk_rmp_invoice_subscriber
        FOREIGN KEY (subscriber_id) REFERENCES rmp_subscribers(id) ON DELETE RESTRICT,
    CONSTRAINT chk_rmp_invoice_amount CHECK (amount >= 0 AND paid >= 0 AND paid <= amount)
) ENGINE=InnoDB;
