-- Select the target database before running this script.
-- Existing tables are neither validated nor migrated.

-- 2. Pre-provisioned users and access roles
CREATE TABLE IF NOT EXISTS users (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    email VARCHAR(255) NOT NULL UNIQUE,
    role ENUM('operator', 'admin') NOT NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_users_email (email)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 3. Catalog and physical stock
CREATE TABLE IF NOT EXISTS items (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(150) NOT NULL UNIQUE,
    category VARCHAR(100) NOT NULL DEFAULT 'General',
    brand VARCHAR(100) NULL,
    quantity INT NOT NULL DEFAULT 0,
    details_json JSON NULL,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT chk_nonnegative_quantity CHECK (quantity >= 0),
    INDEX idx_items_name (name),
    INDEX idx_items_category (category),
    INDEX idx_items_active (active)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 4. Receipts, issues and returns
CREATE TABLE IF NOT EXISTS movements (
    id INT AUTO_INCREMENT PRIMARY KEY,
    item_id INT NOT NULL,
    user_id INT NOT NULL,
    movement_type ENUM('RECEIPT', 'ISSUE', 'RETURN', 'DISPOSAL', 'ADJUSTMENT') NOT NULL,
    quantity INT NOT NULL,
    settled_quantity INT NOT NULL DEFAULT 0,
    destination_department VARCHAR(255) NULL,
    received_by VARCHAR(255) NULL,
    notes TEXT NULL,
    moved_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_movement_positive_quantity CHECK (quantity > 0),
    CONSTRAINT chk_movement_settled_quantity CHECK (settled_quantity >= 0 AND settled_quantity <= quantity),
    CONSTRAINT fk_mov_item FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE RESTRICT,
    CONSTRAINT fk_movement_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE RESTRICT,
    INDEX idx_movement_type (movement_type),
    INDEX idx_movement_department (destination_department),
    INDEX idx_movement_recipient (received_by),
    INDEX idx_movement_date (moved_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5. Permanent write-offs from stock or distributed units
CREATE TABLE IF NOT EXISTS write_offs (
    id INT AUTO_INCREMENT PRIMARY KEY,
    item_id INT NOT NULL,
    user_id INT NOT NULL,
    movement_id INT NULL,
    origin ENUM('STOCK', 'DISTRIBUTED') NOT NULL,
    quantity INT NOT NULL,
    source_department VARCHAR(255) NULL,
    source_person VARCHAR(255) NULL,
    reason TEXT NULL,
    written_off_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_write_off_quantity CHECK (quantity > 0),
    CONSTRAINT fk_write_off_item FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE RESTRICT,
    CONSTRAINT fk_write_off_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE RESTRICT,
    CONSTRAINT fk_write_off_movement FOREIGN KEY (movement_id) REFERENCES movements(id) ON DELETE SET NULL,
    INDEX idx_write_offs_date (written_off_at),
    INDEX idx_write_offs_origin (origin)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- One committed request per user and client-generated UUID.
CREATE TABLE IF NOT EXISTS requests (
    user_id INT NOT NULL,
    request_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    PRIMARY KEY (user_id, request_id),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE RESTRICT
) ENGINE=InnoDB;

-- One event per inventory operation or rejected attempt.
CREATE TABLE IF NOT EXISTS inventory_events (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    occurred_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    user_id INT NULL,
    item_id INT NULL,
    quantity INT NULL,
    request_id CHAR(36) NULL,
    action VARCHAR(32) NOT NULL,
    origin ENUM('STOCK','DISTRIBUTED') NULL,
    result ENUM('SUCCESS','REJECTED','FAILURE','UNCERTAIN') NOT NULL,
    INDEX idx_event_request (user_id, request_id),
    INDEX idx_event_date (occurred_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
