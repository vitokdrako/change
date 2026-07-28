-- ============================================================
-- Migration 012: Admin Safe (Сейф) Module
-- Внутрішній фінансовий центр компанії
-- Доступ: тільки admin
-- ============================================================

BEGIN;

-- 1. Основна таблиця сейфу (баланс)
CREATE TABLE IF NOT EXISTS admin_safe (
    id INT AUTO_INCREMENT PRIMARY KEY,
    balance DECIMAL(14,2) NOT NULL DEFAULT 0.00,
    last_operation_at DATETIME DEFAULT NULL,
    last_updated DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    note TEXT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Ініціалізувати сейф з нульовим балансом (якщо порожній)
INSERT IGNORE INTO admin_safe (id, balance, note) VALUES (1, 0.00, 'Початковий баланс');

-- 2. Операції сейфу (рух коштів)
CREATE TABLE IF NOT EXISTS safe_transactions (
    id INT AUTO_INCREMENT PRIMARY KEY,
    type ENUM('deposit', 'withdrawal', 'expense', 'adjustment') NOT NULL,
    amount DECIMAL(14,2) NOT NULL,
    balance_after DECIMAL(14,2) NOT NULL,
    source VARCHAR(50) DEFAULT NULL COMMENT 'collection, manual, return, budget_expense',
    category_id INT DEFAULT NULL,
    description TEXT,
    reference_id INT DEFAULT NULL COMMENT 'ID пов язаного запису (fin_expenses.id, collection id тощо)',
    reference_type VARCHAR(50) DEFAULT NULL COMMENT 'collection, expense, adjustment',
    created_by VARCHAR(255) DEFAULT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_safe_tx_type (type),
    INDEX idx_safe_tx_created (created_at),
    INDEX idx_safe_tx_category (category_id),
    INDEX idx_safe_tx_source (source)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 3. Бюджети (планування)
CREATE TABLE IF NOT EXISTS safe_budgets (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    period ENUM('monthly', 'quarterly', 'yearly') NOT NULL DEFAULT 'monthly',
    year INT NOT NULL,
    month INT DEFAULT NULL COMMENT 'NULL для quarterly/yearly',
    quarter INT DEFAULT NULL COMMENT 'Для quarterly: 1-4',
    planned_income DECIMAL(14,2) NOT NULL DEFAULT 0.00,
    planned_expenses DECIMAL(14,2) NOT NULL DEFAULT 0.00,
    actual_income DECIMAL(14,2) NOT NULL DEFAULT 0.00,
    actual_expenses DECIMAL(14,2) NOT NULL DEFAULT 0.00,
    status ENUM('draft', 'active', 'closed') NOT NULL DEFAULT 'draft',
    note TEXT,
    created_by VARCHAR(255) DEFAULT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_budget_period (year, month),
    INDEX idx_budget_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 4. Статті бюджету (деталізація по категоріях)
CREATE TABLE IF NOT EXISTS safe_budget_items (
    id INT AUTO_INCREMENT PRIMARY KEY,
    budget_id INT NOT NULL,
    category_id INT DEFAULT NULL,
    category_name VARCHAR(255) DEFAULT NULL COMMENT 'Дублюємо для зручності',
    type ENUM('income', 'expense') NOT NULL DEFAULT 'expense',
    planned_amount DECIMAL(14,2) NOT NULL DEFAULT 0.00,
    actual_amount DECIMAL(14,2) NOT NULL DEFAULT 0.00,
    limit_amount DECIMAL(14,2) DEFAULT NULL COMMENT 'Ліміт з алертом при перевищенні',
    alert_threshold DECIMAL(5,2) DEFAULT 80.00 COMMENT 'Відсоток при якому алерт (80 = 80%)',
    note TEXT,
    FOREIGN KEY (budget_id) REFERENCES safe_budgets(id) ON DELETE CASCADE,
    INDEX idx_budget_item_budget (budget_id),
    INDEX idx_budget_item_type (type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5. Алерти бюджету
CREATE TABLE IF NOT EXISTS safe_budget_alerts (
    id INT AUTO_INCREMENT PRIMARY KEY,
    budget_id INT NOT NULL,
    budget_item_id INT DEFAULT NULL,
    alert_type ENUM('threshold_reached', 'limit_exceeded', 'budget_overrun') NOT NULL,
    message TEXT NOT NULL,
    is_read BOOLEAN DEFAULT FALSE,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (budget_id) REFERENCES safe_budgets(id) ON DELETE CASCADE,
    INDEX idx_alert_unread (is_read, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

COMMIT;