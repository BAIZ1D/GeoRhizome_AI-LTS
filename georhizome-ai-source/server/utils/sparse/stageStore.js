/**
 * In-memory per slug+filename upload stage store (UX-02).
 * Holds stage/current/total/code only - never document text.
 * Entries expire after TTL_MS (10 minutes) and are pruned on every write.
 * `now` is injectable via _setClock for tests.
 */
const TTL_MS = 10 * 60 * 1000;

/** @type {Map<string, {stage:string,current:number,total:number,code?:string,at:number}>} */
const stages = new Map();
/** @type {Map<string, {location:string, at:number}>} */
const bindings = new Map();
let now = Date.now;

const key = (slug, id) => `${slug}::${id}`;

function prune() {
  const t = now();
  for (const [k, v] of stages) if (t - v.at > TTL_MS) stages.delete(k);
  for (const [k, v] of bindings) if (t - v.at > TTL_MS) bindings.delete(k);
}

function setStage(slug, location, { stage, current = 0, total = 0, code }) {
  if (!slug || !location) return;
  prune();
  const rec = { stage, current, total, at: now() };
  if (code) rec.code = code;
  stages.set(key(slug, location), rec);
}

function bind(slug, originalname, location) {
  if (!slug || !originalname || !location) return;
  prune();
  bindings.set(key(slug, originalname), { location, at: now() });
  setStage(slug, location, { stage: "dense", current: 0, total: 0 });
}

function getForUpload(slug, originalname) {
  const b = bindings.get(key(slug, originalname));
  if (!b) return null;
  const rec = stages.get(key(slug, b.location));
  if (!rec || now() - rec.at > TTL_MS) return null;
  const out = { stage: rec.stage, current: rec.current, total: rec.total };
  if (rec.code) out.code = rec.code;
  return out;
}

function locationFor(slug, originalname) {
  return bindings.get(key(slug, originalname))?.location ?? null;
}

function complete(slug, originalname) {
  const loc = locationFor(slug, originalname);
  if (!loc) return;
  const prev = stages.get(key(slug, loc));
  setStage(slug, loc, {
    stage: "complete",
    current: prev?.total || 0,
    total: prev?.total || 0,
  });
}

function fail(slug, originalname, code = "UNKNOWN") {
  const loc = locationFor(slug, originalname);
  if (!loc) return;
  const prev = stages.get(key(slug, loc));
  setStage(slug, loc, {
    stage: "failed",
    current: prev?.current || 0,
    total: prev?.total || 0,
    code,
  });
}

function _resetForTests(clock) {
  stages.clear();
  bindings.clear();
  now = clock || Date.now;
}

module.exports = {
  TTL_MS,
  setStage,
  bind,
  getForUpload,
  complete,
  fail,
  _resetForTests,
};
