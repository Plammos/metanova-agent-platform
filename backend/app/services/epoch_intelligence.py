"""Epoch Intelligence Service — challenge deriver + heuristic difficulty predictor.

Module 2 of the Seed Exploitation project. Provides:
  1. derive_challenge_params() — replicates nova-blueprint logic for deriving
     target/antitarget protein indices from a blockhash.
  2. kmer_similarity() — Jaccard similarity of k-mer sets (duplicated from miner
     seed_intelligence.py because backend cannot import from miner dir).
  3. predict_difficulty() — rule-based heuristic for epoch difficulty prediction.
"""

import logging
import random
from typing import Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Difficulty thresholds (calibrated from 8 labeled epochs — phase 1 heuristic)
# ---------------------------------------------------------------------------
THRESHOLD_HIGH = 0.35  # sim > HIGH → HARD (binding pocket overlap likely)
THRESHOLD_LOW = 0.15   # sim < LOW  → EASY (unrelated proteins)


def derive_challenge_params(
    block_hash: str,
    dataset_size: int = 2_068_865,
    num_antitargets: int = 2,
    total_reactions: int = 5,
) -> dict:
    """Replicate nova-blueprint protein selection from a block hash.

    The nova-blueprint repo (utils/proteins.py) derives the challenge entirely
    from the block hash: a seed is computed, a PRNG is seeded, and protein
    indices + reaction type are drawn deterministically.

    Args:
        block_hash: Hex string, optionally prefixed with "0x".
        dataset_size: Size of the UniProt dataset (default 2_068_865).
        num_antitargets: Number of antitarget proteins to select (default 2).
        total_reactions: Number of allowed reaction types (default 5).

    Returns:
        dict with keys: target_index, antitarget_indices, reaction, seed.
    """
    # Strip 0x prefix if present, then parse full hex string as integer
    hex_str = block_hash[2:] if block_hash.startswith("0x") else block_hash
    seed = int(hex_str, 16)

    rng = random.Random(seed)
    indices = rng.sample(range(dataset_size), k=num_antitargets + 1)

    reaction = (seed % total_reactions) + 1

    return {
        "target_index": indices[0],
        "antitarget_indices": indices[1:],
        "reaction": f"rxn:{reaction}",
        "seed": seed,
    }


def kmer_similarity(seq_a: str, seq_b: str, k: int = 3) -> float:
    """Jaccard similarity of k-mer sets. 0.0 = unrelated, 1.0 = identical.

    Identical to the implementation in the miner's seed_intelligence.py.
    Duplicated here because backend cannot import from miner directories.
    """
    if not seq_a or not seq_b:
        return 0.0
    if len(seq_a) < k or len(seq_b) < k:
        return 0.0

    kmers_a = {seq_a[i : i + k] for i in range(len(seq_a) - k + 1)}
    kmers_b = {seq_b[i : i + k] for i in range(len(seq_b) - k + 1)}

    intersection = len(kmers_a & kmers_b)
    union = len(kmers_a | kmers_b)

    return intersection / union if union > 0 else 0.0


def predict_difficulty(
    target_seq: str,
    anti_seqs: list[str],
    reaction: Optional[str] = None,
) -> dict:
    """Rule-based difficulty prediction from protein sequences.

    Uses k-mer similarity between target and antitarget sequences as the
    primary signal. High similarity implies binding-pocket overlap, making
    it harder to score well on target without also scoring on antitargets.

    Args:
        target_seq: Amino acid sequence of the target protein.
        anti_seqs: List of amino acid sequences for antitarget proteins.
        reaction: Optional reaction type (reserved for phase 2 features).

    Returns:
        dict with keys: difficulty ("EASY"/"MEDIUM"/"HARD"),
                        similarity_max (float), confidence ("LOW").
    """
    if not anti_seqs:
        logger.warning("No antitarget sequences provided — defaulting to MEDIUM")
        return {
            "difficulty": "MEDIUM",
            "similarity_max": 0.0,
            "confidence": "LOW",
        }

    # Compute max similarity across all target-antitarget pairs
    similarities = [kmer_similarity(target_seq, a) for a in anti_seqs]
    sim_max = max(similarities)

    if sim_max > THRESHOLD_HIGH:
        difficulty = "HARD"
    elif sim_max < THRESHOLD_LOW:
        difficulty = "EASY"
    else:
        difficulty = "MEDIUM"

    logger.info(
        "Difficulty prediction: %s (sim_max=%.4f, threshold_high=%.2f, threshold_low=%.2f)",
        difficulty,
        sim_max,
        THRESHOLD_HIGH,
        THRESHOLD_LOW,
    )

    return {
        "difficulty": difficulty,
        "similarity_max": round(sim_max, 4),
        "confidence": "LOW",  # Only 8 labeled epochs — too few for high confidence
    }
