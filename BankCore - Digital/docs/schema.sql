-- BankCore MySQL 8 schema (Phase 2 freeze)
-- Simulation only. Not a real bank / UPI rail.
-- InnoDB, utf8mb4, UTC. No Django models in this phase.
-- Apply: mysql -u root -p < docs/schema.sql

SET NAMES utf8mb4;
SET time_zone = '+00:00';
SET FOREIGN_KEY_CHECKS = 0;

CREATE DATABASE IF NOT EXISTS bankcore
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

USE bankcore;

-- ---------------------------------------------------------------------------
-- Identity
-- ---------------------------------------------------------------------------

CREATE TABLE users (
  id              CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  email           VARCHAR(254) NOT NULL,
  phone           VARCHAR(16)  NULL,
  password        VARCHAR(128) NOT NULL COMMENT 'Django hasher (Argon2id)',
  is_active       TINYINT(1)   NOT NULL DEFAULT 1,
  is_staff        TINYINT(1)   NOT NULL DEFAULT 0,
  is_superuser    TINYINT(1)   NOT NULL DEFAULT 0,
  last_login      DATETIME(6)  NULL,
  locked_until    DATETIME(6)  NULL,
  deactivated_at  DATETIME(6)  NULL,
  created_at      DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at      DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_users_email (email),
  UNIQUE KEY uq_users_phone (phone),
  KEY idx_users_locked_until (locked_until)
) ENGINE=InnoDB;

CREATE TABLE roles (
  id          CHAR(36)    CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  code        VARCHAR(32) NOT NULL,
  name        VARCHAR(64) NOT NULL,
  created_at  DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_roles_code (code)
) ENGINE=InnoDB;

CREATE TABLE permissions (
  id           CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  code         VARCHAR(64)  NOT NULL,
  description  VARCHAR(255) NOT NULL,
  created_at   DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_permissions_code (code)
) ENGINE=InnoDB;

CREATE TABLE role_permissions (
  id             CHAR(36)    CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  role_id        CHAR(36)    CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  permission_id  CHAR(36)    CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  created_at     DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_role_permission (role_id, permission_id),
  KEY idx_role_permissions_perm (permission_id),
  CONSTRAINT fk_rp_role FOREIGN KEY (role_id) REFERENCES roles (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_rp_perm FOREIGN KEY (permission_id) REFERENCES permissions (id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE user_roles (
  id          CHAR(36)    CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  user_id     CHAR(36)    CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  role_id     CHAR(36)    CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  created_at  DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_user_role (user_id, role_id),
  KEY idx_user_roles_role (role_id),
  CONSTRAINT fk_ur_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_ur_role FOREIGN KEY (role_id) REFERENCES roles (id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE refresh_tokens (
  id          CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  user_id     CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  jti_hash    CHAR(64)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  family_id   CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  revoked_at  DATETIME(6)  NULL,
  expires_at  DATETIME(6)  NOT NULL,
  created_at  DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  user_agent  VARCHAR(255) NULL,
  ip          VARCHAR(45)  NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_refresh_jti_hash (jti_hash),
  KEY idx_refresh_user_exp (user_id, expires_at),
  KEY idx_refresh_family (family_id),
  CONSTRAINT fk_refresh_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE login_attempts (
  id               CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  user_id          CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  email_attempted  VARCHAR(254) NOT NULL,
  ip               VARCHAR(45)  NULL,
  success          TINYINT(1)   NOT NULL,
  created_at       DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_login_attempts_user (user_id, created_at),
  KEY idx_login_attempts_email (email_attempted, created_at),
  KEY idx_login_attempts_ip (ip, created_at),
  CONSTRAINT fk_login_attempts_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE SET NULL ON UPDATE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE password_reset_tokens (
  id          CHAR(36)    CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  user_id     CHAR(36)    CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  token_hash  CHAR(64)    CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  expires_at  DATETIME(6) NOT NULL,
  used_at     DATETIME(6) NULL,
  created_at  DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_prt_hash (token_hash),
  KEY idx_prt_user (user_id),
  CONSTRAINT fk_prt_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------------
-- Customers / KYC
-- ---------------------------------------------------------------------------

CREATE TABLE customers (
  id             CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  user_id        CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  full_name      VARCHAR(120) NOT NULL,
  date_of_birth  DATE         NOT NULL,
  address_line1  VARCHAR(128) NOT NULL,
  address_line2  VARCHAR(128) NULL,
  city           VARCHAR(64)  NOT NULL,
  state          VARCHAR(64)  NOT NULL,
  postal_code    VARCHAR(16)  NOT NULL,
  country        CHAR(2)      NOT NULL DEFAULT 'IN',
  status         VARCHAR(16)  NOT NULL DEFAULT 'ACTIVE',
  created_at     DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at     DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_customers_user (user_id),
  KEY idx_customers_status (status),
  CONSTRAINT fk_customers_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_customers_status CHECK (status IN ('ACTIVE', 'SUSPENDED', 'CLOSED'))
) ENGINE=InnoDB;

CREATE TABLE kyc_records (
  id               CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  customer_id      CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  document_type    VARCHAR(16)  NOT NULL,
  document_last4   CHAR(4)      NOT NULL,
  document_hash    CHAR(64)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  status           VARCHAR(16)  NOT NULL DEFAULT 'PENDING',
  submitted_at     DATETIME(6)  NULL,
  reviewed_at      DATETIME(6)  NULL,
  reviewed_by_id   CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  rejection_reason VARCHAR(255) NULL,
  created_at       DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at       DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_kyc_customer (customer_id, created_at),
  KEY idx_kyc_status (status),
  CONSTRAINT fk_kyc_customer FOREIGN KEY (customer_id) REFERENCES customers (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_kyc_reviewer FOREIGN KEY (reviewed_by_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_kyc_status CHECK (status IN ('PENDING', 'SUBMITTED', 'VERIFIED', 'REJECTED')),
  CONSTRAINT chk_kyc_doc_type CHECK (document_type IN ('PAN', 'AADHAAR', 'PASSPORT', 'OTHER'))
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------------
-- Banking
-- ---------------------------------------------------------------------------

CREATE TABLE account_types (
  id                 CHAR(36)       CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  code               VARCHAR(16)    NOT NULL,
  name               VARCHAR(64)    NOT NULL,
  min_balance        DECIMAL(15,2)  NOT NULL DEFAULT 0.00,
  daily_debit_limit  DECIMAL(15,2)  NOT NULL,
  max_txn_amount     DECIMAL(15,2)  NOT NULL,
  customer_openable  TINYINT(1)     NOT NULL DEFAULT 1,
  created_at         DATETIME(6)    NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_account_types_code (code),
  CONSTRAINT chk_account_types_money CHECK (min_balance >= 0 AND daily_debit_limit > 0 AND max_txn_amount > 0)
) ENGINE=InnoDB;

CREATE TABLE accounts (
  id               CHAR(36)       CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  customer_id      CHAR(36)       CHARACTER SET ascii COLLATE ascii_bin NULL,
  account_type_id  CHAR(36)       CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  account_number   CHAR(12)       CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  is_system        TINYINT(1)     NOT NULL DEFAULT 0,
  system_guard     TINYINT        GENERATED ALWAYS AS (IF(is_system = 1, 1, NULL)) STORED,
  status           VARCHAR(16)    NOT NULL DEFAULT 'ACTIVE',
  balance          DECIMAL(15,2)  NOT NULL DEFAULT 0.00,
  currency         CHAR(3)        NOT NULL DEFAULT 'INR',
  opened_at        DATETIME(6)    NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  frozen_at        DATETIME(6)    NULL,
  frozen_by_id     CHAR(36)       CHARACTER SET ascii COLLATE ascii_bin NULL,
  freeze_reason    VARCHAR(255)   NULL,
  closed_at        DATETIME(6)    NULL,
  closed_by_id     CHAR(36)       CHARACTER SET ascii COLLATE ascii_bin NULL,
  created_at       DATETIME(6)    NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at       DATETIME(6)    NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_accounts_number (account_number),
  UNIQUE KEY uq_accounts_one_system (system_guard),
  KEY idx_accounts_customer_status (customer_id, status),
  CONSTRAINT fk_accounts_customer FOREIGN KEY (customer_id) REFERENCES customers (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_accounts_type FOREIGN KEY (account_type_id) REFERENCES account_types (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_accounts_frozen_by FOREIGN KEY (frozen_by_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_accounts_closed_by FOREIGN KEY (closed_by_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_accounts_status CHECK (status IN ('ACTIVE', 'FROZEN', 'CLOSED')),
  CONSTRAINT chk_accounts_currency CHECK (currency = 'INR'),
  CONSTRAINT chk_accounts_system_owner CHECK (
    (is_system = 1 AND customer_id IS NULL) OR (is_system = 0 AND customer_id IS NOT NULL)
  ),
  CONSTRAINT chk_accounts_customer_balance CHECK (NOT (is_system = 0 AND balance < 0))
) ENGINE=InnoDB;

CREATE TABLE beneficiaries (
  id                CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  customer_id       CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  nickname          VARCHAR(64)  NOT NULL,
  account_number    CHAR(12)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  vpa               VARCHAR(265) NULL,
  payee_account_id  CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  status            VARCHAR(16)  NOT NULL DEFAULT 'ACTIVE',
  deactivated_at    DATETIME(6)  NULL,
  created_at        DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at        DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_beneficiaries_customer (customer_id, deactivated_at),
  KEY idx_beneficiaries_payee (payee_account_id),
  CONSTRAINT fk_ben_customer FOREIGN KEY (customer_id) REFERENCES customers (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_ben_payee_acct FOREIGN KEY (payee_account_id) REFERENCES accounts (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_ben_status CHECK (status IN ('ACTIVE', 'INACTIVE')),
  CONSTRAINT chk_ben_target CHECK (account_number IS NOT NULL OR vpa IS NOT NULL)
) ENGINE=InnoDB;

CREATE TABLE upi_ids (
  id               CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  customer_id      CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  account_id       CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  vpa              VARCHAR(265) NOT NULL,
  vpa_normalized   VARCHAR(265) NOT NULL,
  is_primary       TINYINT(1)   NOT NULL DEFAULT 0,
  status           VARCHAR(16)  NOT NULL DEFAULT 'ACTIVE',
  deactivated_at   DATETIME(6)  NULL,
  created_at       DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at       DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_upi_vpa_normalized (vpa_normalized),
  KEY idx_upi_account (account_id),
  KEY idx_upi_customer (customer_id, deactivated_at),
  CONSTRAINT fk_upi_customer FOREIGN KEY (customer_id) REFERENCES customers (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_upi_account FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_upi_status CHECK (status IN ('ACTIVE', 'INACTIVE'))
) ENGINE=InnoDB;

CREATE TABLE transaction_limits (
  id                 CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  account_id         CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  daily_debit_limit  DECIMAL(15,2) NOT NULL,
  max_txn_amount     DECIMAL(15,2) NOT NULL,
  currency           CHAR(3)       NOT NULL DEFAULT 'INR',
  created_at         DATETIME(6)   NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at         DATETIME(6)   NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_limits_account (account_id),
  CONSTRAINT fk_limits_account FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_limits_currency CHECK (currency = 'INR'),
  CONSTRAINT chk_limits_positive CHECK (daily_debit_limit > 0 AND max_txn_amount > 0)
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------------
-- Transactions (header) + type detail
-- ---------------------------------------------------------------------------

CREATE TABLE transactions (
  id                       CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  reference                VARCHAR(32)   CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  type                     VARCHAR(32)   NOT NULL,
  status                   VARCHAR(16)   NOT NULL DEFAULT 'POSTED',
  amount                   DECIMAL(15,2) NOT NULL,
  currency                 CHAR(3)       NOT NULL DEFAULT 'INR',
  source_account_id        CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  destination_account_id   CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  actor_user_id            CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  related_transaction_id   CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NULL,
  correlation_id           CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  note                     VARCHAR(140)  NULL,
  posted_at                DATETIME(6)   NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  created_at               DATETIME(6)   NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_transactions_reference (reference),
  KEY idx_tx_source_posted (source_account_id, posted_at),
  KEY idx_tx_dest_posted (destination_account_id, posted_at),
  KEY idx_tx_actor_posted (actor_user_id, posted_at),
  KEY idx_tx_type_posted (type, posted_at),
  KEY idx_tx_correlation (correlation_id),
  KEY idx_tx_related (related_transaction_id),
  CONSTRAINT fk_tx_source FOREIGN KEY (source_account_id) REFERENCES accounts (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_tx_dest FOREIGN KEY (destination_account_id) REFERENCES accounts (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_tx_actor FOREIGN KEY (actor_user_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_tx_related FOREIGN KEY (related_transaction_id) REFERENCES transactions (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_tx_status CHECK (status = 'POSTED'),
  CONSTRAINT chk_tx_amount CHECK (amount > 0),
  CONSTRAINT chk_tx_currency CHECK (currency = 'INR'),
  CONSTRAINT chk_tx_type CHECK (type IN (
    'DEPOSIT', 'WITHDRAWAL', 'TRANSFER', 'UPI_PAY', 'UPI_COLLECT_FULFILL', 'REFUND', 'REVERSAL'
  )),
  CONSTRAINT chk_tx_distinct_accounts CHECK (source_account_id <> destination_account_id)
) ENGINE=InnoDB;

CREATE TABLE deposits (
  transaction_id        CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  account_id            CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  funding_account_id    CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  initiated_by_user_id  CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  remark                VARCHAR(140)  NULL,
  created_at            DATETIME(6)   NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (transaction_id),
  KEY idx_deposits_account (account_id),
  CONSTRAINT fk_dep_tx FOREIGN KEY (transaction_id) REFERENCES transactions (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_dep_account FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_dep_funding FOREIGN KEY (funding_account_id) REFERENCES accounts (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_dep_actor FOREIGN KEY (initiated_by_user_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE withdrawals (
  transaction_id      CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  account_id          CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  funding_account_id  CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  created_at          DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (transaction_id),
  KEY idx_wd_account (account_id),
  CONSTRAINT fk_wd_tx FOREIGN KEY (transaction_id) REFERENCES transactions (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_wd_account FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_wd_funding FOREIGN KEY (funding_account_id) REFERENCES accounts (id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE transfers (
  transaction_id          CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  source_account_id       CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  destination_account_id  CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  beneficiary_id          CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  created_at              DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (transaction_id),
  KEY idx_tr_source (source_account_id),
  KEY idx_tr_dest (destination_account_id),
  CONSTRAINT fk_tr_tx FOREIGN KEY (transaction_id) REFERENCES transactions (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_tr_source FOREIGN KEY (source_account_id) REFERENCES accounts (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_tr_dest FOREIGN KEY (destination_account_id) REFERENCES accounts (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_tr_ben FOREIGN KEY (beneficiary_id) REFERENCES beneficiaries (id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------------
-- UPI-style payments
-- ---------------------------------------------------------------------------

CREATE TABLE payments (
  id                      CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  kind                    VARCHAR(16)   NOT NULL,
  channel                 VARCHAR(16)   NOT NULL,
  status                  VARCHAR(24)   NOT NULL,
  amount                  DECIMAL(15,2) NOT NULL,
  currency                CHAR(3)       NOT NULL DEFAULT 'INR',
  payer_account_id        CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NULL,
  payee_account_id        CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NULL,
  payer_vpa_normalized    VARCHAR(265)  NULL,
  payee_vpa_normalized    VARCHAR(265)  NULL,
  transaction_id          CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NULL,
  related_payment_id      CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NULL,
  expires_at              DATETIME(6)   NULL,
  note                    VARCHAR(140)  NULL,
  actor_user_id           CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  correlation_id          CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  simulation              TINYINT(1)    NOT NULL DEFAULT 1,
  created_at              DATETIME(6)   NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at              DATETIME(6)   NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_payments_transaction (transaction_id),
  KEY idx_payments_status_exp (status, expires_at),
  KEY idx_payments_payer (payer_account_id, created_at),
  KEY idx_payments_payee (payee_account_id, created_at),
  KEY idx_payments_actor (actor_user_id, created_at),
  CONSTRAINT fk_pay_tx FOREIGN KEY (transaction_id) REFERENCES transactions (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_pay_payer FOREIGN KEY (payer_account_id) REFERENCES accounts (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_pay_payee FOREIGN KEY (payee_account_id) REFERENCES accounts (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_pay_related FOREIGN KEY (related_payment_id) REFERENCES payments (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_pay_actor FOREIGN KEY (actor_user_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_pay_kind CHECK (kind IN ('SEND', 'COLLECT')),
  CONSTRAINT chk_pay_channel CHECK (channel IN ('VPA', 'QR', 'ACCOUNT')),
  CONSTRAINT chk_pay_status CHECK (status IN (
    'INITIATED', 'SUCCESS', 'FAILED', 'EXPIRED', 'REFUND_REQUESTED', 'REFUNDED', 'REVERSED'
  )),
  CONSTRAINT chk_pay_amount CHECK (amount > 0),
  CONSTRAINT chk_pay_currency CHECK (currency = 'INR'),
  CONSTRAINT chk_pay_simulation CHECK (simulation = 1)
) ENGINE=InnoDB;

CREATE TABLE payment_requests (
  payment_id             CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  requester_account_id   CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  payer_account_id       CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  expires_at             DATETIME(6)  NOT NULL,
  accepted_at            DATETIME(6)  NULL,
  accepted_by_user_id    CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  rejected_at            DATETIME(6)  NULL,
  created_at             DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (payment_id),
  KEY idx_preq_expires (expires_at),
  CONSTRAINT fk_preq_payment FOREIGN KEY (payment_id) REFERENCES payments (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_preq_requester FOREIGN KEY (requester_account_id) REFERENCES accounts (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_preq_payer FOREIGN KEY (payer_account_id) REFERENCES accounts (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_preq_accepted_by FOREIGN KEY (accepted_by_user_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE payment_reversals (
  transaction_id          CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  original_transaction_id CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  original_payment_id     CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  reason                  VARCHAR(255) NOT NULL,
  reversed_by_user_id     CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  created_at              DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (transaction_id),
  KEY idx_prev_original (original_transaction_id),
  CONSTRAINT fk_prev_tx FOREIGN KEY (transaction_id) REFERENCES transactions (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_prev_orig_tx FOREIGN KEY (original_transaction_id) REFERENCES transactions (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_prev_payment FOREIGN KEY (original_payment_id) REFERENCES payments (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_prev_actor FOREIGN KEY (reversed_by_user_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------------
-- Ledger
-- ---------------------------------------------------------------------------

CREATE TABLE ledger_entries (
  id              CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  transaction_id  CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  account_id      CHAR(36)      CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  direction       VARCHAR(8)    NOT NULL,
  amount          DECIMAL(15,2) NOT NULL,
  currency        CHAR(3)       NOT NULL DEFAULT 'INR',
  balance_after   DECIMAL(15,2) NOT NULL,
  created_at      DATETIME(6)   NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_ledger_tx_direction (transaction_id, direction),
  UNIQUE KEY uq_ledger_tx_account (transaction_id, account_id),
  KEY idx_ledger_account_created (account_id, created_at),
  CONSTRAINT fk_ledger_tx FOREIGN KEY (transaction_id) REFERENCES transactions (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_ledger_account FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_ledger_direction CHECK (direction IN ('DEBIT', 'CREDIT')),
  CONSTRAINT chk_ledger_amount CHECK (amount > 0),
  CONSTRAINT chk_ledger_currency CHECK (currency = 'INR')
) ENGINE=InnoDB;

-- ---------------------------------------------------------------------------
-- Inbox, idempotency, outbox, risk, recon
-- ---------------------------------------------------------------------------

CREATE TABLE notifications (
  id                      CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  user_id                 CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  kind                    VARCHAR(32)  NOT NULL,
  title                   VARCHAR(120) NOT NULL,
  body                    VARCHAR(512) NOT NULL,
  read_at                 DATETIME(6)  NULL,
  related_transaction_id  CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  related_payment_id      CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  created_at              DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_notif_user_created (user_id, created_at),
  KEY idx_notif_user_read (user_id, read_at),
  CONSTRAINT fk_notif_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_notif_tx FOREIGN KEY (related_transaction_id) REFERENCES transactions (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_notif_pay FOREIGN KEY (related_payment_id) REFERENCES payments (id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE idempotency_keys (
  id                CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  actor_user_id     CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  idempotency_key   VARCHAR(255) NOT NULL,
  request_hash      CHAR(64)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  request_method    VARCHAR(8)   NOT NULL,
  request_path      VARCHAR(255) NOT NULL,
  response_code     SMALLINT     NULL,
  response_body     JSON         NULL,
  created_at        DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  UNIQUE KEY uq_idem_actor_key (actor_user_id, idempotency_key),
  KEY idx_idem_created (created_at),
  CONSTRAINT fk_idem_actor FOREIGN KEY (actor_user_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE event_outbox (
  id              CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  event_id        CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  event_type      VARCHAR(64)  NOT NULL,
  payload         JSON         NOT NULL,
  correlation_id  CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  aggregate_type  VARCHAR(32)  NULL,
  aggregate_id    CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  created_at      DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  published_at    DATETIME(6)  NULL,
  attempts        INT          NOT NULL DEFAULT 0,
  last_error      VARCHAR(500) NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_outbox_event_id (event_id),
  KEY idx_outbox_unpublished (published_at, created_at),
  KEY idx_outbox_correlation (correlation_id),
  KEY idx_outbox_type (event_type)
) ENGINE=InnoDB;

CREATE TABLE risk_reviews (
  id              CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  rule_id         VARCHAR(64)  NOT NULL,
  score           INT          NOT NULL,
  severity        VARCHAR(16)  NOT NULL,
  reason          VARCHAR(512) NOT NULL,
  status          VARCHAR(16)  NOT NULL DEFAULT 'OPEN',
  transaction_id  CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  payment_id      CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  customer_id     CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  assigned_to_id  CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  resolved_by_id  CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  resolved_at     DATETIME(6)  NULL,
  created_at      DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at      DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_risk_status_created (status, created_at),
  KEY idx_risk_tx (transaction_id),
  KEY idx_risk_customer (customer_id),
  CONSTRAINT fk_risk_tx FOREIGN KEY (transaction_id) REFERENCES transactions (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_risk_pay FOREIGN KEY (payment_id) REFERENCES payments (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_risk_customer FOREIGN KEY (customer_id) REFERENCES customers (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_risk_assigned FOREIGN KEY (assigned_to_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_risk_resolved FOREIGN KEY (resolved_by_id) REFERENCES users (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_risk_severity CHECK (severity IN ('LOW', 'MEDIUM', 'HIGH')),
  CONSTRAINT chk_risk_status CHECK (status IN ('OPEN', 'ACKNOWLEDGED', 'DISMISSED', 'ESCALATED')),
  CONSTRAINT chk_risk_score CHECK (score >= 0 AND score <= 100)
) ENGINE=InnoDB;

CREATE TABLE reconciliation_runs (
  id                CHAR(36)    CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  status            VARCHAR(16) NOT NULL DEFAULT 'RUNNING',
  accounts_checked  INT         NOT NULL DEFAULT 0,
  mismatch_count    INT         NOT NULL DEFAULT 0,
  started_at        DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  finished_at       DATETIME(6) NULL,
  created_at        DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_recon_started (started_at),
  CONSTRAINT chk_recon_status CHECK (status IN ('RUNNING', 'CLEAN', 'MISMATCH', 'ERROR'))
) ENGINE=InnoDB;

CREATE TABLE reconciliation_mismatches (
  id              CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  run_id          CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  account_id      CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  transaction_id  CHAR(36)     CHARACTER SET ascii COLLATE ascii_bin NULL,
  kind            VARCHAR(32)  NOT NULL,
  expected_json   JSON         NULL,
  actual_json     JSON         NULL,
  created_at      DATETIME(6)  NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (id),
  KEY idx_rm_run (run_id),
  KEY idx_rm_account (account_id),
  CONSTRAINT fk_rm_run FOREIGN KEY (run_id) REFERENCES reconciliation_runs (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_rm_account FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_rm_tx FOREIGN KEY (transaction_id) REFERENCES transactions (id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_rm_kind CHECK (kind IN (
    'MISSING_LEDGER', 'UNPAIRED', 'AMOUNT', 'BALANCE_DRIFT', 'DUPLICATE'
  ))
) ENGINE=InnoDB;

SET FOREIGN_KEY_CHECKS = 1;

-- ---------------------------------------------------------------------------
-- Seed: roles, permissions, account types, EXTERNAL_FUNDING
-- Admin user is NOT seeded here (env bootstrap in Phase 4).
-- ---------------------------------------------------------------------------

INSERT INTO roles (id, code, name) VALUES
  ('00000000-0000-4000-8000-000000000001', 'customer', 'Customer'),
  ('00000000-0000-4000-8000-000000000002', 'employee', 'Employee'),
  ('00000000-0000-4000-8000-000000000003', 'admin', 'Admin');

INSERT INTO permissions (id, code, description) VALUES
  ('00000000-0000-4000-8100-000000000001', 'identity.user.read', 'Read user records'),
  ('00000000-0000-4000-8100-000000000002', 'identity.role.manage', 'Manage roles and grants'),
  ('00000000-0000-4000-8100-000000000003', 'customers.profile.read_own', 'Read own customer profile'),
  ('00000000-0000-4000-8100-000000000004', 'customers.profile.read_any', 'Read any customer profile'),
  ('00000000-0000-4000-8100-000000000005', 'customers.kyc.submit', 'Submit KYC'),
  ('00000000-0000-4000-8100-000000000006', 'customers.kyc.review', 'Review KYC'),
  ('00000000-0000-4000-8100-000000000007', 'banking.account.read_own', 'Read own accounts'),
  ('00000000-0000-4000-8100-000000000008', 'banking.account.read_any', 'Read any account'),
  ('00000000-0000-4000-8100-000000000009', 'banking.account.open', 'Open an account'),
  ('00000000-0000-4000-8100-00000000000a', 'banking.account.freeze', 'Freeze an account'),
  ('00000000-0000-4000-8100-00000000000b', 'banking.account.fund', 'Simulated deposit'),
  ('00000000-0000-4000-8100-00000000000c', 'banking.account.close', 'Close a zero-balance account'),
  ('00000000-0000-4000-8100-00000000000d', 'payments.send', 'Send UPI-style payment'),
  ('00000000-0000-4000-8100-00000000000e', 'payments.collect', 'Create/accept collect'),
  ('00000000-0000-4000-8100-00000000000f', 'payments.refund', 'Refund a payment'),
  ('00000000-0000-4000-8100-000000000010', 'payments.reverse', 'Reverse a payment'),
  ('00000000-0000-4000-8100-000000000011', 'ledger.read_own', 'Read own statement'),
  ('00000000-0000-4000-8100-000000000012', 'ledger.read_any', 'Read any ledger'),
  ('00000000-0000-4000-8100-000000000013', 'risk.review', 'Review risk flags'),
  ('00000000-0000-4000-8100-000000000014', 'reports.read', 'Read staff reports'),
  ('00000000-0000-4000-8100-000000000015', 'notifications.read_own', 'Read own inbox');

-- customer
INSERT INTO role_permissions (id, role_id, permission_id)
SELECT UUID(), '00000000-0000-4000-8000-000000000001', id FROM permissions
 WHERE code IN (
   'customers.profile.read_own', 'customers.kyc.submit',
   'banking.account.read_own', 'banking.account.open',
   'payments.send', 'payments.collect', 'payments.refund',
   'ledger.read_own', 'notifications.read_own'
 );

-- employee = customer + ops
INSERT INTO role_permissions (id, role_id, permission_id)
SELECT UUID(), '00000000-0000-4000-8000-000000000002', id FROM permissions
 WHERE code IN (
   'identity.user.read',
   'customers.profile.read_own', 'customers.profile.read_any',
   'customers.kyc.submit', 'customers.kyc.review',
   'banking.account.read_own', 'banking.account.read_any',
   'banking.account.open', 'banking.account.freeze',
   'banking.account.fund', 'banking.account.close',
   'payments.send', 'payments.collect', 'payments.refund', 'payments.reverse',
   'ledger.read_own', 'ledger.read_any',
   'risk.review', 'reports.read', 'notifications.read_own'
 );

-- admin = all
INSERT INTO role_permissions (id, role_id, permission_id)
SELECT UUID(), '00000000-0000-4000-8000-000000000003', id FROM permissions;

INSERT INTO account_types (id, code, name, min_balance, daily_debit_limit, max_txn_amount, customer_openable) VALUES
  ('00000000-0000-4000-8200-000000000001', 'SAVINGS', 'Savings', 0.00, 100000.00, 50000.00, 1),
  ('00000000-0000-4000-8200-000000000002', 'CURRENT', 'Current', 0.00, 500000.00, 200000.00, 1),
  ('00000000-0000-4000-8200-000000000003', 'SYSTEM',  'System',  0.00, 9999999999999.99, 9999999999999.99, 0);

INSERT INTO accounts (
  id, customer_id, account_type_id, account_number, is_system, status, balance, currency
) VALUES (
  '00000000-0000-4000-8300-000000000001',
  NULL,
  '00000000-0000-4000-8200-000000000003',
  '000000000001',
  1,
  'ACTIVE',
  0.00,
  'INR'
);

-- Django cache table is created by: python manage.py createcachetable bankcore_cache
