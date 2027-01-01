-- Track the start of the current data-usage period for each subscriber.
ALTER TABLE rmp_subscribers
    ADD COLUMN IF NOT EXISTS usage_reset_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP;
