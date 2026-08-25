// BankCore MongoDB event collections (Phase 2 freeze)
// Simulation only. Not a source of truth for money, lockout, or payment status.
// Apply against database bankcore_events (mongo / mongosh).
// _id === event_id so outbox publish is idempotent.

const dbName = "bankcore_events";
db = db.getSiblingDB(dbName);

const collections = [
  { name: "activity_logs", ttlSeconds: 30 * 24 * 3600 },
  { name: "security_events", ttlSeconds: 30 * 24 * 3600 },
  { name: "api_logs", ttlSeconds: 7 * 24 * 3600 },
  { name: "fraud_events", ttlSeconds: 30 * 24 * 3600 },
  { name: "notification_events", ttlSeconds: 30 * 24 * 3600 },
];

collections.forEach(({ name, ttlSeconds }) => {
  db.createCollection(name);
  const col = db.getCollection(name);
  col.createIndex({ event_id: 1 }, { unique: true, name: "uq_event_id" });
  col.createIndex({ timestamp: 1 }, { expireAfterSeconds: ttlSeconds, name: "ttl_timestamp" });
  col.createIndex({ user_id: 1, timestamp: -1 }, { name: "idx_user_timestamp" });
  col.createIndex({ correlation_id: 1 }, { name: "idx_correlation" });
  col.createIndex({ event_type: 1, timestamp: -1 }, { name: "idx_type_timestamp" });
});
