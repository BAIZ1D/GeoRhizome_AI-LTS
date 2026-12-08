const fs = require("fs");
const path = require("path");

/**
 * Documented fallbacks for config/app_config.json `knowledge_sync`.
 * Decryption authenticates every chunk BEFORE extraction runs, so
 * max_extract_bytes guards an authenticated-but-oversized archive.
 */
const DEFAULTS = Object.freeze({
  /** GitHub repo hosting knowledge releases. */
  repo: "BAIZ1D/GeoRhizome_AI-LTS",
  /** Max bytes per uploaded archive part (1 GiB). */
  part_size_bytes: 1073741824,
  /** Plaintext bytes per encrypted chunk (1 MiB). */
  chunk_size_bytes: 1048576,
  scrypt: Object.freeze({
    /** CPU/memory cost. */
    N: 131072,
    r: 8,
    p: 1,
    /** scrypt maxmem (256 MiB). */
    maxmem_bytes: 268435456,
    salt_bytes: 16,
  }),
  /** Minimum passphrase length. */
  passphrase_min_length: 12,
  /** Opaque catalog release tag. */
  catalog_release_tag: "ks-catalog-0001",
  /** Staging directory name under STORAGE_DIR. */
  staging_dir_name: "knowledge-sync-staging",
  /** Extraction byte bound (4 x part size). */
  max_extract_bytes: 4294967296,
  /** Max archive entries. */
  max_entries: 200000,
  /** Free-space multiple of archive size required before import/export. */
  disk_preflight_factor: 3,
  /** Backup directory name under STORAGE_DIR. */
  backup_dir_name: "knowledge-sync-backup",
  /** Orphan staging age (hours) before cleanup. */
  stale_staging_hours: 24,
  /** Import preview validity (minutes). */
  preview_ttl_minutes: 60,
  /** Prisma interactive transaction timeout (ms). */
  import_tx_timeout_ms: 60000,
  /** Prisma transaction max wait (ms). */
  import_tx_max_wait_ms: 10000,
  /** Rows per batch in import confirm DB loops. */
  import_batch_size: 500,
  upload_attempts: 5,
  upload_backoff_min_ms: 2000,
  upload_backoff_max_ms: 60000,
  download_attempts: 5,
  github_api_timeout_ms: 60000,
  catalog_cache_ttl_ms: 300000,
  job_retention_ms: 3600000,
  job_poll_interval_ms: 1000,
  release_list_per_page: 100,
  max_redirect_hops: 5,
  catalog_max_probe: 20,
  /** Max version/catalog-seq bumps when GitHub reserves a tag (gap 14-1). */
  tag_reserved_max_bumps: 5,
  /** Catalog release tag prefix (only source of the prefix). */
  catalog_tag_prefix: "ks-catalog-",
  /** Accepted GitHub token prefixes for the stored PAT. */
  pat_prefixes: Object.freeze(["ghp_", "github_pat_"]),
});

function candidatePaths() {
  return [
    "/config/app_config.json",
    path.resolve(__dirname, "../../../../config/app_config.json"),
  ];
}

const posInt = (v) => Number.isSafeInteger(v) && v > 0;
const posNum = (v) => typeof v === "number" && Number.isFinite(v) && v > 0;
const str = (v) => typeof v === "string" && v.trim().length > 0;
const PREFIX_RE = /^[a-z][a-z0-9_]{1,10}_$/;
const prefixList = (v) =>
  Array.isArray(v) && v.length > 0 && v.every((x) => PREFIX_RE.test(x));

function pick(src, key, def, ok) {
  return src && ok(src[key]) ? src[key] : def;
}

function readRaw(configPath) {
  const list = configPath ? [configPath] : candidatePaths();
  for (const p of list) {
    try {
      if (!fs.existsSync(p)) continue;
      return JSON.parse(fs.readFileSync(p, "utf8"));
    } catch {
      console.warn(
        "[KnowledgeSync] config unreadable or invalid; using defaults"
      );
      return null;
    }
  }
  return null;
}

/**
 * Loads knowledge_sync settings, re-read on every call, per-field fallback.
 */
function getKnowledgeSyncConfig({ configPath } = {}) {
  const raw = readRaw(configPath);
  const ks =
    raw && typeof raw.knowledge_sync === "object" ? raw.knowledge_sync : null;
  const sc =
    ks && typeof ks.scrypt === "object" && ks.scrypt ? ks.scrypt : null;
  const D = DEFAULTS;
  const scrypt = {
    N: pick(sc, "N", D.scrypt.N, posInt),
    r: pick(sc, "r", D.scrypt.r, posInt),
    p: pick(sc, "p", D.scrypt.p, posInt),
    maxmem_bytes: pick(sc, "maxmem_bytes", D.scrypt.maxmem_bytes, posInt),
    salt_bytes: pick(sc, "salt_bytes", D.scrypt.salt_bytes, posInt),
  };
  const cfg = {
    repo: pick(ks, "repo", D.repo, str),
    part_size_bytes: pick(ks, "part_size_bytes", D.part_size_bytes, posInt),
    chunk_size_bytes: pick(ks, "chunk_size_bytes", D.chunk_size_bytes, posInt),
    scrypt,
    passphrase_min_length: pick(
      ks,
      "passphrase_min_length",
      D.passphrase_min_length,
      posInt
    ),
    catalog_release_tag: pick(
      ks,
      "catalog_release_tag",
      D.catalog_release_tag,
      str
    ),
    staging_dir_name: pick(ks, "staging_dir_name", D.staging_dir_name, str),
    max_extract_bytes: pick(
      ks,
      "max_extract_bytes",
      D.max_extract_bytes,
      posInt
    ),
    max_entries: pick(ks, "max_entries", D.max_entries, posInt),
    disk_preflight_factor: pick(
      ks,
      "disk_preflight_factor",
      D.disk_preflight_factor,
      posNum
    ),
    backup_dir_name: pick(ks, "backup_dir_name", D.backup_dir_name, str),
    stale_staging_hours: pick(
      ks,
      "stale_staging_hours",
      D.stale_staging_hours,
      posInt
    ),
    preview_ttl_minutes: pick(
      ks,
      "preview_ttl_minutes",
      D.preview_ttl_minutes,
      posInt
    ),
    import_tx_timeout_ms: pick(
      ks,
      "import_tx_timeout_ms",
      D.import_tx_timeout_ms,
      posInt
    ),
    import_batch_size: pick(
      ks,
      "import_batch_size",
      D.import_batch_size,
      posInt
    ),
    import_tx_max_wait_ms: pick(
      ks,
      "import_tx_max_wait_ms",
      D.import_tx_max_wait_ms,
      posInt
    ),
    upload_attempts: pick(ks, "upload_attempts", D.upload_attempts, posInt),
    upload_backoff_min_ms: pick(
      ks,
      "upload_backoff_min_ms",
      D.upload_backoff_min_ms,
      posInt
    ),
    upload_backoff_max_ms: pick(
      ks,
      "upload_backoff_max_ms",
      D.upload_backoff_max_ms,
      posInt
    ),
    download_attempts: pick(
      ks,
      "download_attempts",
      D.download_attempts,
      posInt
    ),
    github_api_timeout_ms: pick(
      ks,
      "github_api_timeout_ms",
      D.github_api_timeout_ms,
      posInt
    ),
    catalog_cache_ttl_ms: pick(
      ks,
      "catalog_cache_ttl_ms",
      D.catalog_cache_ttl_ms,
      posInt
    ),
    job_retention_ms: pick(ks, "job_retention_ms", D.job_retention_ms, posInt),
    job_poll_interval_ms: pick(
      ks,
      "job_poll_interval_ms",
      D.job_poll_interval_ms,
      posInt
    ),
    release_list_per_page: pick(
      ks,
      "release_list_per_page",
      D.release_list_per_page,
      posInt
    ),
    max_redirect_hops: pick(
      ks,
      "max_redirect_hops",
      D.max_redirect_hops,
      posInt
    ),
    catalog_max_probe: pick(
      ks,
      "catalog_max_probe",
      D.catalog_max_probe,
      posInt
    ),
    tag_reserved_max_bumps: pick(
      ks,
      "tag_reserved_max_bumps",
      D.tag_reserved_max_bumps,
      posInt
    ),
    catalog_tag_prefix: pick(
      ks,
      "catalog_tag_prefix",
      D.catalog_tag_prefix,
      str
    ),
  };
  cfg.allowedScryptParams = [{ N: scrypt.N, r: scrypt.r, p: scrypt.p }];
  cfg.allowedChunkSizes = [cfg.chunk_size_bytes];
  return cfg;
}

/**
 * Accepted PAT prefixes, read apart from getKnowledgeSyncConfig so token-like
 * strings never ride along in the cfg handed to token-free transports.
 */
function getPatPrefixes({ configPath } = {}) {
  const raw = readRaw(configPath);
  const ks =
    raw && typeof raw.knowledge_sync === "object" ? raw.knowledge_sync : null;
  return [...pick(ks, "pat_prefixes", DEFAULTS.pat_prefixes, prefixList)];
}

module.exports = {
  getKnowledgeSyncConfig,
  getPatPrefixes,
  DEFAULTS,
  candidatePaths,
};
