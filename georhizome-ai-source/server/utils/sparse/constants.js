/**
 * Exclusive upper bound for the SPLADE vocab size: sparse indices are stored
 * as uint16, so a vocab above 65536 cannot be represented. Single source for
 * the encode client guard and the Knowledge Sync manifest validator.
 */
const SPARSE_MAX_VOCAB = 65536;

module.exports = { SPARSE_MAX_VOCAB };
