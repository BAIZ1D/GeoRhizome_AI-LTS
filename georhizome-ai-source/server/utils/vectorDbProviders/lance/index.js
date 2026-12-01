const lancedb = require("@lancedb/lancedb");
const { toChunks, getEmbeddingEngineSelection } = require("../../helpers");
const { TextSplitter } = require("../../TextSplitter");
const { SystemSettings } = require("../../../models/systemSettings");
const { storeVectorResult, cachedVectorInformation } = require("../../files");
const { v4: uuidv4 } = require("uuid");
const { sourceIdentifier } = require("../../chats");
const { VectorDatabase } = require("../base");
const rerankerClient = require("../../rerankerClient");
const path = require("path");
const locks = require("../../knowledgeSync/locks");
const marker = require("../../knowledgeSync/marker");
const { KnowledgeSyncError } = require("../../knowledgeSync/errors");
const { encodeSparse } = require("../../sparse/client");
const { recordSparseBuild } = require("../../sparse/recordBuild");
const stageStore = require("../../sparse/stageStore");
const { isSparseError } = require("../../sparse/errors");
const { loadSparseConfig, bulkEncodeConfig } = require("../../sparse/config");
const {
  hasSparseColumns,
  buildTypedTable,
  ensureSparseColumns,
  findExistingHashes,
  stripSparseKeys,
  stagingTableName,
  stagingMarkerPath,
} = require("../../sparse/schema");
const {
  sparseStatus: sparseStatusOf,
  sparseCounts: sparseCountsOf,
} = require("../../sparse/status");
const { loadHybridConfig } = require("../../hybrid/config");
const { encodeQuery } = require("../../hybrid/queryEncoder");
const { scoreTable } = require("../../hybrid/sparseScan");
const { fuse } = require("../../hybrid/rrf");
const {
  logRetrieval,
  rerankerReason,
  PATHS,
  REASONS,
} = require("../../hybrid/log");

const UUID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const KNOWN_REASONS = new Set(Object.values(REASONS));

/** Race a promise against a timer; rejection carries `.reason`. */
function withTimeout(promise, ms, reason) {
  let timer;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => {
      const e = new Error(reason);
      e.reason = reason;
      reject(e);
    }, ms);
  });
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}
const tagged = (reason) => {
  const e = new Error(reason);
  e.reason = reason;
  return e;
};

/**
 * LancedDB Client connection object
 * @typedef {import('@lancedb/lancedb').Connection} LanceClient
 */

class LanceDb extends VectorDatabase {
  constructor() {
    super();
  }

  get uri() {
    const basePath = !!process.env.STORAGE_DIR
      ? process.env.STORAGE_DIR
      : path.resolve(__dirname, "../../../storage");
    return path.resolve(basePath, "lancedb");
  }

  get name() {
    return "LanceDb";
  }

  /** @returns {Promise<{client: LanceClient}>} */
  async connect() {
    const client = await lancedb.connect(this.uri);
    return { client };
  }

  distanceToSimilarity(distance = null) {
    if (distance === null || typeof distance !== "number") return 0.0;
    if (distance >= 1.0) return 1;
    if (distance < 0) return 1 - Math.abs(distance);
    return 1 - distance;
  }

  async heartbeat() {
    await this.connect();
    return { heartbeat: Number(new Date()) };
  }

  async tables() {
    const { client } = await this.connect();
    return await client.tableNames();
  }

  /**
   * Startup self-check: Verifies live embedder dimension against all existing workspace tables.
   * Logs a loud warning for any workspace table built with a different dimension.
   * @param {number} expectedDimension
   */
  async checkDimensionAlignment(expectedDimension) {
    if (!expectedDimension) return;
    try {
      const { client } = await this.connect();
      const tables = await client.tableNames();
      for (const tableName of tables) {
        try {
          const table = await client.openTable(tableName);
          const schema = await table.schema();
          const vectorField = schema.fields.find((f) => f.name === "vector");
          const tableDim = vectorField?.type?.listSize;
          if (tableDim && tableDim !== expectedDimension) {
            console.warn(
              `\x1b[33m[LanceDB Startup Warning] Table '${tableName}' schema dimension (${tableDim}) differs from live embedder dimension (${expectedDimension})! Version drift detected.\x1b[0m`
            );
          }
        } catch {}
      }
    } catch (err) {
      console.warn(
        `[LanceDB Startup Warning] Could not perform dimension self-check: ${err.message}`
      );
    }
  }

  async totalVectors() {
    const { client } = await this.connect();
    const tables = await client.tableNames();
    let count = 0;
    for (const tableName of tables) {
      const table = await client.openTable(tableName);
      count += await table.countRows();
    }
    return count;
  }

  async namespaceCount(_namespace = null) {
    const { client } = await this.connect();
    const exists = await this.namespaceExists(client, _namespace);
    if (!exists) return 0;

    const table = await client.openTable(_namespace);
    return (await table.countRows()) || 0;
  }

  /**
   * Performs a SimilaritySearch + Reranking on a namespace.
   * @param {Object} params - The parameters for the rerankedSimilarityResponse.
   * @param {Object} params.client - The vectorDB client.
   * @param {string} params.namespace - The namespace to search in.
   * @param {string} params.query - The query to search for (plain text).
   * @param {number[]} params.queryVector - The vector of the query.
   * @param {number} params.similarityThreshold - The threshold for similarity.
   * @param {number} params.topN - the number of results to return from this process.
   * @param {string[]} params.filterIdentifiers - The identifiers of the documents to filter out.
   * @returns
   */
  async rerankedSimilarityResponse({
    client,
    namespace,
    query,
    queryVector,
    topN = 5,
    similarityThreshold = 0.25,
    filterIdentifiers = [],
    // Accepted for caller compatibility only: Stage 2 is gated solely by
    // app_config.reranker.enabled, whatever the workspace vectorSearchMode is.
    rerank: _rerank = false,
    // Gating is resolved by performSimilaritySearch; accepted for pass-through.
    hybrid: _hybrid = null,
    // Opt-in eval seam (never passed by production callers); see evalOpts docs
    // in hybridSimilarityResponse. Null keeps behaviour byte-identical.
    evalOpts = null,
  }) {
    locks.assertNotSyncing(namespace);
    const cfg =
      (evalOpts && evalOpts.rerankerCfg) || rerankerClient.loadRerankerConfig();
    const finalLimit = cfg.final_top_k || topN || 10;
    const wideCount = rerankerClient.resolveWideCount(cfg, finalLimit);
    const empty = { contextTexts: [], sourceDocuments: [], scores: [] };

    const collection = await client.openTable(namespace);

    // Stage 1: wide cosine candidate search
    let candidateRows = [];
    try {
      candidateRows = await collection
        .vectorSearch(queryVector)
        .distanceType("cosine")
        .limit(
          evalOpts ? Math.max(wideCount, evalOpts.metricDepth || 0) : wideCount
        )
        .toArray();
      // WR-05: a sync may have started while we read; never return or
      // misreport results from a table that was being swapped.
      locks.assertNotSyncing(namespace);
    } catch (err) {
      locks.assertNotSyncing(namespace);
      if (
        err.message &&
        (err.message.includes("No vector column found") ||
          err.message.includes("dimension"))
      ) {
        console.warn(
          `[LanceDb] Workspace table '${namespace}' vector dimension mismatch with query vector (${queryVector.length}-dim). Returning empty context.`
        );
        return empty;
      }
      throw err;
    }
    if (!candidateRows || candidateRows.length === 0) return empty;
    if (evalOpts) {
      const cap = evalOpts.capture || (evalOpts.capture = {});
      cap.denseIds = candidateRows
        .slice(0, evalOpts.metricDepth || candidateRows.length)
        .map((r) => String(r.id));
      cap.path = "dense";
      candidateRows = candidateRows.slice(0, wideCount);
      cap.poolSize = candidateRows.length;
    }

    const unpinned = (row) =>
      !filterIdentifiers.includes(sourceIdentifier(row));
    const result = { contextTexts: [], sourceDocuments: [], scores: [] };
    const push = (row, score) => {
      const { vector: _v, _distance: _d, ...withSparse } = row;
      const rest = stripSparseKeys(withSparse);
      result.contextTexts.push(rest.text);
      result.sourceDocuments.push({ ...rest, score });
      result.scores.push(score);
    };

    // Stage 2: cross-encoder rerank (logit scores). Slim payload: id + text.
    if (evalOpts && evalOpts.skipRerank) {
      evalOpts.capture.reason = "skip_rerank";
      return result;
    }
    const { results } = !cfg.enabled
      ? { results: null }
      : await rerankerClient.rerank({
          query,
          candidates: candidateRows.map((r, idx) => ({
            id: String(idx),
            text: r.text || "",
          })),
          cfg,
          label: `workspace '${namespace}'`,
        });

    if (results) {
      const topScores = results
        .map((r) => Number(r.score))
        .sort((a, b) => b - a)
        .slice(0, 5)
        .map((s) => s.toFixed(3));
      console.log(
        `[Rerank] ws='${namespace}' candidates=${candidateRows.length} min_score=${cfg.min_reranker_score} top=[${topScores.join(",")}]`
      );
      // Logit filter only; cosine scores are never mixed into this list.
      const ranked = results
        .map((r) => ({ row: candidateRows[Number(r.id)], score: r.score }))
        .filter(({ row, score }) => row && score >= cfg.min_reranker_score)
        .filter(({ row }) => unpinned(row));
      if (evalOpts) {
        evalOpts.capture.rerankedAll = ranked.map(({ row, score }) => ({
          id: String(row.id),
          score,
        }));
        evalOpts.capture.reason = "ok";
      }
      ranked.slice(0, finalLimit).forEach(({ row, score }) => push(row, score));
      result.rerankUsed = true;
      return result;
    }

    if (evalOpts) evalOpts.capture.reason = "reranker_fallback";
    // Fallback: Stage 1 cosine order with the cosine similarity threshold.
    candidateRows
      .map((row) => ({ row, score: this.distanceToSimilarity(row._distance) }))
      .filter(({ score }) => score >= similarityThreshold)
      .filter(({ row }) => unpinned(row))
      .slice(0, finalLimit)
      .forEach(({ row, score }) => push(row, score));
    return result;
  }

  /**
   * Hybrid (dense + sparse) retrieval: parallel legs with per-leg timeouts,
   * RRF fusion, sparse-only hydration, Ruri rerank with RRF-order fallback.
   * Returns {fallback: reason} when the dense path should be used instead.
   * Only KS_E_SYNCING propagates; unexpected errors are handled by the caller.
   */
  async hybridSimilarityResponse({
    client,
    namespace,
    query,
    queryVector,
    topN = 5,
    filterIdentifiers = [],
    // Opt-in eval seam, null in production. Fields: capture (object filled
    // with denseIds/sparseIds/fusedAll/rerankedAll/poolSize/path/reason),
    // metricDepth, skipRerank, rerankerCfg, hybridCfg, sparseQuery.
    evalOpts = null,
  }) {
    const hybridCfg = (evalOpts && evalOpts.hybridCfg) || loadHybridConfig();
    const rerankCfg =
      (evalOpts && evalOpts.rerankerCfg) || rerankerClient.loadRerankerConfig();
    const finalLimit = rerankCfg.final_top_k || topN || 10;
    const wideCount = rerankerClient.resolveWideCount(rerankCfg, finalLimit);

    const table = await client.openTable(namespace);
    const status = await sparseStatusOf(table);
    if (status !== "ready")
      return {
        fallback:
          status === "partial"
            ? REASONS.SPARSE_PARTIAL
            : REASONS.SPARSE_MISSING,
      };

    const denseLeg = withTimeout(
      table
        .vectorSearch(queryVector)
        .distanceType("cosine")
        .limit(hybridCfg.dense_top_n)
        .toArray(),
      hybridCfg.leg_timeout_ms,
      REASONS.DENSE_TIMEOUT
    );
    const sparseLeg = withTimeout(
      (async () => {
        const { vec, reason } =
          evalOpts && evalOpts.sparseQuery
            ? { vec: evalOpts.sparseQuery, reason: null }
            : await encodeQuery(query, {
                cfg: loadSparseConfig(),
                timeoutMs: hybridCfg.sparse_query_timeout_ms,
              });
        if (!vec) throw tagged(reason || REASONS.SPARSE_UNAVAILABLE);
        const scored = await scoreTable(table, vec, hybridCfg.sparse_top_n);
        if (!scored || scored.length === 0) throw tagged(REASONS.SPARSE_EMPTY);
        return scored;
      })(),
      hybridCfg.leg_timeout_ms,
      REASONS.SPARSE_TIMEOUT
    );
    const [dRes, sRes] = await Promise.allSettled([denseLeg, sparseLeg]);
    locks.assertNotSyncing(namespace);

    if (sRes.status === "rejected") {
      const e = sRes.reason;
      if (!e || !e.reason) throw e; // unexpected -> caller maps hybrid_error
      return {
        fallback: KNOWN_REASONS.has(e.reason) ? e.reason : REASONS.SPARSE_ERROR,
      };
    }
    if (dRes.status === "rejected" && !dRes.reason?.reason) {
      // Non-timeout dense failure (e.g. dimension mismatch): treat as error.
      throw dRes.reason;
    }
    const denseRows = dRes.status === "fulfilled" ? dRes.value || [] : [];
    const sparseHits = sRes.value;
    if (denseRows.some((r) => !r || !r.id))
      return { fallback: REASONS.MISSING_ROW_ID };

    const byId = new Map(denseRows.map((r) => [String(r.id), r]));
    const fusedFull = fuse(
      [
        { name: "dense", ids: denseRows.map((r) => String(r.id)) },
        { name: "sparse", ids: sparseHits.map((h) => String(h.id)) },
      ],
      hybridCfg.rrf_k
    );
    const fused = fusedFull.slice(0, wideCount);
    if (evalOpts) {
      const cap = evalOpts.capture || (evalOpts.capture = {});
      const depth = evalOpts.metricDepth || Infinity;
      cap.denseIds = denseRows.slice(0, depth).map((r) => String(r.id));
      cap.sparseIds = sparseHits.slice(0, depth).map((h) => String(h.id));
      cap.fusedAll = fusedFull.map((f) => ({ id: String(f.id), rrf: f.rrf }));
    }

    // Hydrate sparse-only ids (UUID-validated before SQL interpolation).
    const missing = fused
      .map((f) => String(f.id))
      .filter((id) => !byId.has(id) && UUID_RE.test(id));
    if (missing.length > 0) {
      const cols = (await table.schema()).fields
        .map((f) => f.name)
        .filter(
          (n) => n !== "vector" && n !== "sparse_idx" && n !== "sparse_val"
        );
      const hydrated = await table
        .query()
        .where(`id IN (${missing.map((id) => `'${id}'`).join(", ")})`)
        .select(cols)
        .limit(missing.length)
        .toArray();
      hydrated.forEach((r) => byId.set(String(r.id), r));
    }
    locks.assertNotSyncing(namespace);

    const candidates = fused
      .map((f) => ({ row: byId.get(String(f.id)), rrf: f.rrf, id: f.id }))
      .filter((c) => c.row);
    const counts = {
      dense: denseRows.length,
      sparse: sparseHits.length,
      fused: candidates.length,
    };
    if (candidates.length === 0) return { fallback: REASONS.SPARSE_EMPTY };
    if (evalOpts) evalOpts.capture.poolSize = candidates.length;

    const unpinned = (row) =>
      !filterIdentifiers.includes(sourceIdentifier(row));
    const result = { contextTexts: [], sourceDocuments: [], scores: [] };
    const push = (row, score, extra = {}) => {
      const { vector: _v, _distance: _d, ...withSparse } = row;
      const rest = stripSparseKeys(withSparse);
      result.contextTexts.push(rest.text);
      result.sourceDocuments.push({ ...rest, score, ...extra });
      result.scores.push(score);
    };

    if (evalOpts && evalOpts.skipRerank) {
      evalOpts.capture.path = PATHS.HYBRID_RRF;
      evalOpts.capture.reason = "skip_rerank";
      return {
        result,
        retrievalPath: PATHS.HYBRID_RRF,
        reason: "skip_rerank",
        counts,
      };
    }
    const { results, reason: rrReason } = !rerankCfg.enabled
      ? { results: null, reason: "disabled" }
      : await rerankerClient.rerank({
          query,
          candidates: candidates.map((c) => ({
            id: String(c.id),
            text: c.row.text || "",
          })),
          cfg: rerankCfg,
          label: `workspace '${namespace}' hybrid`,
        });
    locks.assertNotSyncing(namespace);

    if (results) {
      const cand = new Map(candidates.map((c) => [String(c.id), c]));
      const ranked = results
        .map((r) => ({ c: cand.get(String(r.id)), score: r.score }))
        .filter(({ c, score }) => c && score >= rerankCfg.min_reranker_score)
        .filter(({ c }) => unpinned(c.row));
      if (evalOpts) {
        evalOpts.capture.rerankedAll = ranked.map(({ c, score }) => ({
          id: String(c.id),
          score,
        }));
        evalOpts.capture.path = PATHS.HYBRID_RERANK;
        evalOpts.capture.reason = REASONS.OK;
      }
      ranked.slice(0, finalLimit).forEach(({ c, score }) => push(c.row, score));
      return {
        result,
        retrievalPath: PATHS.HYBRID_RERANK,
        reason: REASONS.OK,
        counts,
      };
    }

    if (evalOpts) {
      evalOpts.capture.path = PATHS.HYBRID_RRF;
      evalOpts.capture.reason = rerankerReason(rrReason);
    }
    // Reranker down: RRF order, no cosine/logit threshold on RRF scores.
    candidates
      .filter((c) => unpinned(c.row))
      .slice(0, finalLimit)
      .forEach((c) => push(c.row, c.rrf, { scoreType: "rrf" }));
    return {
      result,
      retrievalPath: PATHS.HYBRID_RRF,
      reason: rerankerReason(rrReason),
      counts,
    };
  }

  /**
   * Performs a SimilaritySearch on a give LanceDB namespace.
   * @param {Object} params
   * @param {LanceClient} params.client
   * @param {string} params.namespace
   * @param {number[]} params.queryVector
   * @param {number} params.similarityThreshold
   * @param {number} params.topN
   * @param {string[]} params.filterIdentifiers
   * @returns
   */
  async similarityResponse({
    client,
    namespace,
    queryVector,
    similarityThreshold = 0.25,
    topN = 4,
    filterIdentifiers = [],
  }) {
    locks.assertNotSyncing(namespace);
    const collection = await client.openTable(namespace);
    const result = {
      contextTexts: [],
      sourceDocuments: [],
      scores: [],
    };

    let response = [];
    try {
      response = await collection
        .vectorSearch(queryVector)
        .distanceType("cosine")
        .limit(topN)
        .toArray();
      // WR-05: a sync may have started while we read; never return or
      // misreport results from a table that was being swapped.
      locks.assertNotSyncing(namespace);
    } catch (err) {
      locks.assertNotSyncing(namespace);
      if (
        err.message &&
        (err.message.includes("No vector column found") ||
          err.message.includes("dimension"))
      ) {
        console.warn(
          `[LanceDb] Workspace table '${namespace}' vector dimension mismatch with query vector (${queryVector.length}-dim). Returning empty context.`
        );
        return result;
      }
      throw err;
    }

    response.forEach((item) => {
      if (this.distanceToSimilarity(item._distance) < similarityThreshold)
        return;
      const { vector: _, ...withSparse } = item;
      const rest = stripSparseKeys(withSparse);
      if (filterIdentifiers.includes(sourceIdentifier(rest))) {
        this.logger(
          "A source was filtered from context as it's parent document is pinned."
        );
        return;
      }

      result.contextTexts.push(rest.text);
      result.sourceDocuments.push({
        ...rest,
        score: this.distanceToSimilarity(item._distance),
      });
      result.scores.push(this.distanceToSimilarity(item._distance));
    });

    return result;
  }

  /**
   *
   * @param {LanceClient} client
   * @param {string} namespace
   * @returns
   */
  async namespace(client, namespace = null) {
    if (!namespace) throw new Error("No namespace value provided.");
    const collection = await client.openTable(namespace).catch(() => false);
    if (!collection) return null;

    return {
      ...collection,
    };
  }

  /**
   *
   * @param {LanceClient} client
   * @param {number[]} data
   * @param {string} namespace
   * @returns
   */
  async updateOrCreateCollection(client, data = [], namespace) {
    if (!data || data.length === 0) return true;
    const incomingDim = data[0]?.vector?.length;

    locks.assertNotSyncing(namespace);
    const hasNamespace = await this.hasNamespace(namespace);
    if (hasNamespace) {
      const collection = await client.openTable(namespace);
      // Best-effort schema read; only this read is allowed to fail silently.
      let tableDim = null;
      try {
        const schema = await collection.schema();
        const vectorField = schema.fields.find((f) => f.name === "vector");
        tableDim = vectorField?.type?.listSize || null;
      } catch {
        tableDim = null;
      }

      // Comparison is OUTSIDE the swallowing try (IMP-06).
      if (incomingDim && tableDim && incomingDim !== tableDim) {
        let synced = true; // fail closed if the marker cannot be read
        try {
          synced = await marker.isSynced(namespace);
        } catch {
          synced = true;
        }
        if (synced)
          throw new KnowledgeSyncError("KS_E_DIM_MISMATCH", { phase: "heal" });
        // Legacy auto-heal retained for unsynced local tables only.
        console.warn(
          `\x1b[33m[LanceDB Auto-Heal] Table '${namespace}' schema dimension (${tableDim}) differs from incoming vector dimension (${incomingDim}). Dropping old table and recreating with new ${incomingDim}-dim schema...\x1b[0m`
        );
        await client.dropTable(namespace);
        await client.createTable(namespace, buildTypedTable(data));
        return true;
      }

      // D1: legacy dense-only table gains typed sparse columns on first new
      // upload (after the dim guard). The column swap invalidates the old
      // handle, so reopen before adding.
      let target = collection;
      if (!(await hasSparseColumns(collection))) {
        await ensureSparseColumns(client, namespace);
        target = await client.openTable(namespace);
      }
      await target.add(data);
      return true;
    }

    await client.createTable(namespace, buildTypedTable(data));
    return true;
  }

  async hasNamespace(namespace = null) {
    if (!namespace) return false;
    const { client } = await this.connect();
    const exists = await this.namespaceExists(client, namespace);
    return exists;
  }

  /**
   *
   * @param {LanceClient} client
   * @param {string} namespace
   * @returns
   */
  async namespaceExists(client, namespace = null) {
    if (!namespace) throw new Error("No namespace value provided.");
    const collections = await client.tableNames();
    return collections.includes(namespace);
  }

  /**
   *
   * @param {LanceClient} client
   * @param {string} namespace
   * @returns
   */
  async deleteVectorsInNamespace(client, namespace = null) {
    locks.assertNotSyncing(namespace);
    await this.removeSparseStaging(client, namespace);
    await client.dropTable(namespace);
    return true;
  }

  /**
   * IDX-04 / D-R6: drop any leftover `<ns>__sparse_stage` table and its
   * crash-recovery marker so a later upload never promotes stale data.
   */
  async removeSparseStaging(client, namespace) {
    const stage = stagingTableName(namespace);
    if ((await client.tableNames()).includes(stage))
      await client.dropTable(stage);
    await require("fs").promises.rm(stagingMarkerPath(this.uri, namespace), {
      force: true,
    });
  }

  /**
   * IDX-05 / D4: on-demand sparse index status for a namespace.
   * @returns {Promise<"missing"|"partial"|"ready">}
   */
  async sparseStatus(namespace) {
    const { client } = await this.connect();
    if (!(await this.namespaceExists(client, namespace))) return "missing";
    return sparseStatusOf(await client.openTable(namespace));
  }

  /** @returns {Promise<{status:string,total:number,withSparse:number}>} */
  async sparseCounts(namespace) {
    const { client } = await this.connect();
    if (!(await this.namespaceExists(client, namespace))) {
      return { status: "missing", total: 0, withSparse: 0 };
    }
    return sparseCountsOf(await client.openTable(namespace));
  }

  /** True when the namespace table already holds sparse-encoded rows. */
  async hadSparseBefore(client, namespace) {
    if (!(await this.namespaceExists(client, namespace))) return false;
    const c = await sparseCountsOf(await client.openTable(namespace));
    return c.withSparse > 0;
  }

  async deleteDocumentFromNamespace(namespace, docId) {
    locks.assertNotSyncing(namespace);
    const { client } = await this.connect();
    const exists = await this.namespaceExists(client, namespace);
    if (!exists) {
      this.logger(
        `deleteDocumentFromNamespace - namespace ${namespace} does not exist.`
      );
      return;
    }

    const { DocumentVectors } = require("../../../models/vectors");
    const table = await client.openTable(namespace);
    const vectorIds = (await DocumentVectors.where({ docId })).map(
      (record) => record.vectorId
    );

    if (vectorIds.length === 0) return;
    await table.delete(`id IN (${vectorIds.map((v) => `'${v}'`).join(",")})`);
    return true;
  }

  normalizeChunkForHash(text) {
    if (typeof text !== "string") return text || "";
    let cleaned = text.normalize("NFKC");
    // Strip HTML metadata comments
    cleaned = cleaned.replace(/<!--[\s\S]*?-->/g, "");
    // Collapse whitespace between CJK/Kana characters
    cleaned = cleaned.replace(
      /(?<=[\u4E00-\u9FFF\u3040-\u30FF])\s+(?=[\u4E00-\u9FFF\u3040-\u30FF])/g,
      ""
    );
    // Collapse generic whitespace
    cleaned = cleaned.replace(/\s+/g, " ").trim();
    return cleaned;
  }

  async addDocumentToNamespace(
    namespace,
    documentData = {},
    fullFilePath = null,
    skipCache = true
  ) {
    const { DocumentVectors } = require("../../../models/vectors");
    // Snapshot BEFORE any await: global is shared by concurrent embeds.
    const progressCtx = global.__embeddingProgress;
    try {
      const { pageContent: rawPageContent, docId, ...metadata } = documentData;
      if (!rawPageContent || rawPageContent.length == 0) return false;
      const pageContent = rawPageContent.normalize("NFKC");

      this.logger("Adding new vectorized document into namespace", namespace);
      // NOTE: this branch is UNREACHABLE in production: every caller passes
      // skipCache=true and the real non-check cachedVectorInformation always
      // returns exists:false. Kept sparse-correct for completeness (D-R2):
      // every cached record must carry its `body`, otherwise we embed fresh.
      if (!skipCache) {
        const cacheResult = await cachedVectorInformation(fullFilePath);
        const cachedRecords = cacheResult?.exists
          ? (cacheResult.chunks || []).flat()
          : [];
        if (
          cachedRecords.length > 0 &&
          cachedRecords.every((r) => typeof r?.body === "string")
        ) {
          const { client } = await this.connect();
          const metas = [];
          const sparseVectors = await encodeSparse(
            cachedRecords.map((r) => r.body),
            { cfg: bulkEncodeConfig(), onMeta: (m) => metas.push(m) }
          );
          const documentVectors = [];
          const submissions = [];

          cachedRecords.forEach((chunk, i) => {
            const id = uuidv4();
            const { id: _id, ...cachedMeta } = chunk.metadata;
            documentVectors.push({ docId, vectorId: id });
            submissions.push({
              id: id,
              vector: chunk.values,
              ...cachedMeta,
              sparse_idx: sparseVectors[i].indices,
              sparse_val: sparseVectors[i].values,
            });
          });

          const hadSparse = await this.hadSparseBefore(client, namespace);
          await this.updateOrCreateCollection(client, submissions, namespace);
          await recordSparseBuild(namespace, metas, {
            hadSparseBefore: hadSparse,
          });
          await DocumentVectors.bulkInsert(documentVectors);
          return { vectorized: true, error: null };
        }
      }

      // If we are here then we are going to embed and store a novel document.
      // We have to do this manually as opposed to using LangChains `xyz.fromDocuments`
      // because we then cannot atomically control our namespace to granularly find/remove documents
      // from vectordb.
      const EmbedderEngine = getEmbeddingEngineSelection();
      const textSplitter = new TextSplitter({
        // Clamp so a chunk body can never exceed what the sparse encoder accepts.
        chunkSize: Math.min(
          TextSplitter.determineMaxChunkSize(
            await SystemSettings.getValueOrFallback({
              label: "text_splitter_chunk_size",
            }),
            EmbedderEngine?.embeddingMaxChunkLength
          ),
          loadSparseConfig().max_input_chars
        ),
        chunkOverlap: await SystemSettings.getValueOrFallback(
          { label: "text_splitter_chunk_overlap" },
          20
        ),
        chunkHeaderMeta: TextSplitter.buildHeaderMeta(metadata),
        chunkPrefix: EmbedderEngine?.embeddingPrefix,
      });
      // `bodies` are the header-free chunk texts (D-R1), index-aligned.
      const { pageContents: textChunks, bodies } =
        await textSplitter.splitTextWithBodies(pageContent);

      this.logger("Snippets created from document:", textChunks.length);
      const crypto = require("crypto");
      const { client } = await this.connect();
      const existingTableExists = await this.hasNamespace(namespace);
      let existingHashes = new Set();
      let denseOnly = new Map();

      if (existingTableExists) {
        try {
          const table = await client.openTable(namespace);
          const found = await findExistingHashes(
            table,
            await table.countRows()
          );
          existingHashes = found.complete;
          denseOnly = found.denseOnly;
        } catch (e) {
          this.logger("existing hash scan failed", e.message);
        }
      }

      const documentVectors = [];
      const vectors = [];
      const keptBodies = [];
      const staleIds = [];
      const vectorValues = await EmbedderEngine.embedChunks(textChunks);

      if (!!vectorValues && vectorValues.length > 0) {
        for (const [i, vector] of vectorValues.entries()) {
          const textChunk = textChunks[i];
          // Hash the header-free body: the metadata header carries a
          // per-upload `published` timestamp that would defeat dedupe.
          const cleanHashInput = this.normalizeChunkForHash(bodies[i]);
          const contentHash = crypto
            .createHash("sha256")
            .update(cleanHashInput)
            .digest("hex");

          // Skip exact duplicate chunk (complete rows only) in the same workspace table
          if (existingHashes.has(contentHash)) {
            this.logger(
              `[Deduplication] Skipping duplicate chunk hash ${contentHash.slice(0, 8)}...`
            );
            continue;
          }

          existingHashes.add(contentHash);
          // D-R3: a dense-only row with this hash is replaced by the new
          // dense+sparse row; the stale row is deleted after the write.
          if (denseOnly.has(contentHash)) {
            staleIds.push(...denseOnly.get(contentHash));
            denseOnly.delete(contentHash);
          }

          // Infer block_type from text structure
          let block_type = "prose";
          if (
            cleanHashInput.includes("|---|") ||
            cleanHashInput.includes("| --- |")
          ) {
            block_type = "table";
          } else if (
            cleanHashInput.includes("目次") ||
            cleanHashInput.includes("Table of Contents")
          ) {
            block_type = "toc";
          } else if (/^\s*[-*•\d+.]/m.test(cleanHashInput)) {
            block_type = "list";
          } else if (cleanHashInput.startsWith("```")) {
            block_type = "code_or_roster";
          }

          const enrichedMetadata = {
            ...metadata,
            // [DO NOT REMOVE]
            // LangChain will be unable to find your text if you embed manually and dont include the `text` key.
            // https://github.com/hwchase17/langchainjs/blob/2def486af734c0ca87285a48f1a04c057ab74bdf/langchain/src/vectorstores/pinecone.ts#L64
            text: textChunk,
            content_hash: contentHash,
            source_document_id: docId,
            source_filename:
              metadata.title ||
              metadata.name ||
              (fullFilePath ? path.basename(fullFilePath) : "unknown"),
            workspace_id: namespace,
            page_reference: metadata.page || metadata.page_number || 1,
            ocr_quality: metadata.ocr_quality || "pass",
            block_type: metadata.block_type || block_type,
            upload_timestamp: new Date().toISOString(),
          };

          // `body` lives on the cache record only (not a LanceDB column) so a
          // cached chunk can be re-encoded for sparse (D-R2).
          vectors.push({
            id: uuidv4(),
            values: vector,
            metadata: enrichedMetadata,
            body: bodies[i],
          });
          keptBodies.push(bodies[i]);
          documentVectors.push({
            docId,
            vectorId: vectors[vectors.length - 1].id,
          });
        }
      } else {
        throw new Error(
          "Could not embed document chunks! This document will not be recorded."
        );
      }

      if (vectors.length > 0) {
        // IDX-02/D2/D3: encode ALL bodies BEFORE any table write, always,
        // regardless of hybrid or sparse.enabled. SparseError propagates to
        // the catch below as {vectorized:false, error: ja+en}.
        const metas = [];
        const sparseVectors = await encodeSparse(keptBodies, {
          cfg: bulkEncodeConfig(),
          onMeta: (m) => metas.push(m),
          onProgress: (done, total) => {
            if (!progressCtx?.workspaceSlug || !progressCtx?.filename) return;
            stageStore.setStage(
              progressCtx.workspaceSlug,
              progressCtx.filename,
              {
                stage: "sparse",
                current: done,
                total,
              }
            );
          },
        });
        const submissions = vectors.map((v, i) => ({
          ...v.metadata,
          id: v.id,
          vector: v.values,
          sparse_idx: sparseVectors[i].indices,
          sparse_val: sparseVectors[i].values,
        }));

        const chunks = [];
        for (const chunk of toChunks(vectors, 500)) chunks.push(chunk);

        this.logger("Inserting vectorized chunks into LanceDB collection.");
        const { client } = await this.connect();
        const hadSparse = await this.hadSparseBefore(client, namespace);
        await this.updateOrCreateCollection(client, submissions, namespace);
        // D-01..D-03: provenance from encode meta, only after the write.
        await recordSparseBuild(namespace, metas, {
          hadSparseBefore: hadSparse,
        });

        // D-R3: drop replaced dense-only rows. Ownership of the re-added
        // chunk moves to the CURRENT docId via the normal bulkInsert below.
        // Cleanup failure never fails the upload.
        if (staleIds.length > 0) {
          try {
            const table = await client.openTable(namespace);
            await table.delete(
              `id IN (${staleIds.map((v) => `'${v}'`).join(",")})`
            );
            await DocumentVectors.delete({ vectorId: { in: staleIds } });
          } catch (e) {
            this.logger("stale dense-only cleanup failed", e.message);
          }
        }
        await storeVectorResult(chunks, fullFilePath);
      }

      await DocumentVectors.bulkInsert(documentVectors);
      return { vectorized: true, error: null };
    } catch (e) {
      this.logger("addDocumentToNamespace", e.message);
      return {
        vectorized: false,
        error: e.message,
        errorCode: isSparseError(e) ? e.code : "UPLOAD_E_EMBED",
      };
    }
  }

  async performSimilaritySearch({
    namespace = null,
    input = "",
    LLMConnector = null,
    similarityThreshold = 0.25,
    topN = 4,
    filterIdentifiers = [],
    rerank = false,
    hybrid = null,
  }) {
    if (!namespace || !input || !LLMConnector)
      throw new Error("Invalid request to performSimilaritySearch.");
    locks.assertNotSyncing(namespace);

    const { client } = await this.connect();
    if (!(await this.namespaceExists(client, namespace))) {
      return {
        contextTexts: [],
        sources: [],
        message: "Invalid query - no documents found for workspace!",
      };
    }

    const EmbedderEngine = getEmbeddingEngineSelection();
    const queryVector = await EmbedderEngine.embedTextInput(input);

    const started = Date.now();
    const hybridCfg = loadHybridConfig();
    let fallback = null;
    if (hybrid === false) fallback = REASONS.HYBRID_DISABLED_WORKSPACE;
    else if (hybrid == null && !hybridCfg.enabled)
      fallback = REASONS.HYBRID_DISABLED_GLOBAL;
    else if (!loadSparseConfig().enabled) fallback = REASONS.SPARSE_DISABLED;

    let result = null;
    let path = null;
    let reason = REASONS.OK;
    let counts = { dense: 0, sparse: 0, fused: 0 };
    if (!fallback) {
      try {
        const h = await this.hybridSimilarityResponse({
          client,
          namespace,
          query: input,
          queryVector,
          topN,
          filterIdentifiers,
        });
        if (h.fallback) fallback = h.fallback;
        else {
          result = h.result;
          path = h.retrievalPath;
          reason = h.reason;
          counts = h.counts;
        }
      } catch (err) {
        if (err && err.code === "KS_E_SYNCING") throw err;
        console.warn(`[LanceDb] hybrid retrieval failed: ${err?.message}`);
        fallback = REASONS.HYBRID_ERROR;
      }
    }

    if (!result) {
      // Two-stage retrieval (cosine candidates -> cross-encoder rerank), gated by app_config.reranker.enabled
      result = await this.rerankedSimilarityResponse({
        client,
        namespace,
        query: input,
        queryVector,
        similarityThreshold,
        topN,
        filterIdentifiers,
        rerank,
        hybrid,
      });
      path = result.rerankUsed ? PATHS.DENSE_RERANK : PATHS.DENSE_ONLY;
      reason = fallback || REASONS.OK;
      counts = {
        dense: result.contextTexts.length,
        sparse: 0,
        fused: 0,
      };
    }
    logRetrieval({
      namespace,
      retrievalPath: path,
      reason,
      ...counts,
      ms: Date.now() - started,
    });

    const { contextTexts, sourceDocuments } = result;
    const sources = sourceDocuments.map((metadata, i) => {
      return { metadata: { ...metadata, text: contextTexts[i] } };
    });
    return {
      contextTexts,
      sources: this.curateSources(sources),
      message: false,
    };
  }

  async "namespace-stats"(reqBody = {}) {
    const { namespace = null } = reqBody;
    if (!namespace) throw new Error("namespace required");
    const { client } = await this.connect();
    if (!(await this.namespaceExists(client, namespace)))
      throw new Error("Namespace by that name does not exist.");
    const stats = await this.namespace(client, namespace);
    return stats
      ? stats
      : { message: "No stats were able to be fetched from DB for namespace" };
  }

  async "delete-namespace"(reqBody = {}) {
    const { namespace = null } = reqBody;
    locks.assertNotSyncing(namespace);
    const { client } = await this.connect();
    if (!(await this.namespaceExists(client, namespace))) {
      await this.removeSparseStaging(client, namespace);
      throw new Error("Namespace by that name does not exist.");
    }

    await this.deleteVectorsInNamespace(client, namespace);
    return {
      message: `Namespace ${namespace} was deleted.`,
    };
  }

  async reset() {
    if (locks.heldCount() > 0)
      throw new KnowledgeSyncError("KS_E_BUSY", { phase: "lock" });
    await this.connect();
    // Re-check after the await: a lock taken during connect() must still win.
    if (locks.heldCount() > 0)
      throw new KnowledgeSyncError("KS_E_BUSY", { phase: "lock" });
    const fs = require("fs");
    await fs.promises.rm(this.uri, { recursive: true, force: true });
    return { reset: true };
  }

  curateSources(sources = []) {
    const documents = [];
    for (const source of sources) {
      const { text, vector: _v, _distance: _d, ...rest } = source;
      const metadata = stripSparseKeys(
        rest.hasOwnProperty("metadata") ? rest.metadata : rest
      );
      if (Object.keys(metadata).length > 0) {
        documents.push({
          ...metadata,
          ...(text ? { text } : {}),
        });
      }
    }

    return documents;
  }
}

module.exports.LanceDb = LanceDb;
