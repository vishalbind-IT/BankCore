-- MySQL init for local Compose.
-- Django migrations own application tables (do not apply docs/schema.sql here).
-- System account seed happens when banking models exist (Phase 5).

CREATE DATABASE IF NOT EXISTS bankcore
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;
