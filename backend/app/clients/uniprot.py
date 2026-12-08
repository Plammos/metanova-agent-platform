"""UniProt REST API client — resolves protein IDs to amino acid sequences.

Falls back to UniParc for deleted/inactive entries.
"""

import asyncio
import logging
from collections import OrderedDict
from typing import Optional

from app.clients.http_pool import get_http_client

logger = logging.getLogger(__name__)

BASE_URL = "https://rest.uniprot.org/uniprotkb"
UNIPARC_URL = "https://rest.uniprot.org/uniparc"

# Bounded in-memory cache (LRU, max 256 entries)
_sequence_cache: OrderedDict[str, str] = OrderedDict()
_CACHE_MAXSIZE = 256


def _cache_put(key: str, value: str) -> None:
    _sequence_cache[key] = value
    _sequence_cache.move_to_end(key)
    while len(_sequence_cache) > _CACHE_MAXSIZE:
        _sequence_cache.popitem(last=False)


def _parse_fasta(text: str) -> str:
    """Extract amino acid sequence from FASTA-formatted text."""
    lines = text.strip().split("\n")
    return "".join(line.strip() for line in lines if not line.startswith(">"))


async def _get_uniparc_sequence(client, protein_id: str) -> Optional[str]:
    """Fallback: resolve via UniParc for deleted/inactive UniProtKB entries."""
    try:
        resp = await client.get(
            f"{BASE_URL}/{protein_id}.json",
            follow_redirects=True,
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()

        uniparc_id = (data.get("extraAttributes") or {}).get("uniParcId")
        if not uniparc_id:
            logger.warning("No UniParc ID for inactive entry %s", protein_id)
            return None

        resp2 = await client.get(
            f"{UNIPARC_URL}/{uniparc_id}.fasta",
            follow_redirects=True,
            timeout=15,
        )
        resp2.raise_for_status()
        seq = _parse_fasta(resp2.text)
        if seq:
            logger.info("Resolved %s via UniParc (%s) → %d aa", protein_id, uniparc_id, len(seq))
            return seq

        logger.warning("Empty UniParc sequence for %s (%s)", protein_id, uniparc_id)
        return None

    except Exception as e:
        logger.warning("UniParc fallback failed for %s: %s", protein_id, e)
        return None


async def get_sequence(protein_id: str) -> Optional[str]:
    """Fetch the amino acid sequence for a UniProt accession ID.

    Returns the sequence string or None if not found.
    Falls back to UniParc for deleted/inactive entries.
    """
    if protein_id in _sequence_cache:
        _sequence_cache.move_to_end(protein_id)
        return _sequence_cache[protein_id]

    try:
        client = get_http_client()
        resp = await client.get(
            f"{BASE_URL}/{protein_id}.fasta",
            follow_redirects=True,
            timeout=15,
        )
        resp.raise_for_status()

        seq = _parse_fasta(resp.text)

        if seq:
            _cache_put(protein_id, seq)
            logger.info("Resolved %s → %d aa", protein_id, len(seq))
            return seq

        # Empty FASTA — likely deleted/inactive entry, try UniParc
        logger.warning("Empty sequence for %s, trying UniParc fallback", protein_id)
        seq = await _get_uniparc_sequence(client, protein_id)
        if seq:
            _cache_put(protein_id, seq)
            return seq

        return None

    except Exception as e:
        logger.warning("UniProt lookup error for %s: %s", protein_id, e)
        return None


async def resolve_sequences(protein_ids: list[str]) -> list[Optional[str]]:
    """Resolve a list of UniProt IDs to amino acid sequences concurrently."""
    results = await asyncio.gather(*(get_sequence(pid) for pid in protein_ids))
    return list(results)
