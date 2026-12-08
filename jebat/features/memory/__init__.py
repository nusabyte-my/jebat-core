"""
Enhanced Memory System with Self-Learning - JEBAT's Long-term Memory

Features:
- Hierarchical memory (Episodic, Semantic, Procedural, Working)
- Self-learning from interactions
- Memory consolidation during dreams
- Pattern extraction and generalization
- Forgetting curve management
- Cross-session persistence
"""

from __future__ import annotations

import asyncio
import json
import hashlib
import os
import random
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union
from collections import defaultdict
from contextlib import contextmanager
from collections import deque

import numpy as np


# ── Bookkeeping tags ────────────────────────────────────────────────
# Tags that describe the memory PIPELINE rather than its subject matter.
# They group unrelated memories (every trace carries "project"), so they
# must never be treated as a recurring theme or a learning domain.
BOOKKEEPING_TAGS: frozenset = frozenset({"project", "ultra_loop", "cycle"})


def is_bookkeeping_tag(tag: str) -> bool:
    """True for pipeline/metadata tags, not subject-matter tags."""
    return (
        tag in BOOKKEEPING_TAGS
        or tag.startswith("project:")
        or tag.startswith("category:")
        or tag.startswith("cycle:")
    )


class MemoryType(Enum):
    """Types of memory in the hierarchical system"""
    WORKING = "working"         # Short-term, active context
    EPISODIC = "episodic"       # Events, experiences
    SEMANTIC = "semantic"       # Facts, knowledge
    PROCEDURAL = "procedural"   # Skills, procedures
    EMOTIONAL = "emotional"     # Affective memories
    PROSPECTIVE = "prospective" # Future intentions


def coerce_memory_type(value: Union[str, MemoryType, None]) -> MemoryType:
    """Normalize a memory type to its MemoryType enum.

    Accepts the enum, a valid string name/value ("semantic",
    "MemoryType.SEMANTIC", "SEMANTIC", "semantic"), or None (defaults to
    EPISODIC). Raises ValueError for unknown strings — a silent fallback
    would mis-classify memories.
    """
    if value is None or value == "":
        return MemoryType.EPISODIC
    if isinstance(value, MemoryType):
        return value
    if isinstance(value, str):
        s = value.strip()
        # "semantic" (value), "SEMANTIC" (name), "MemoryType.SEMANTIC" (repr)
        if "." in s:
            s = s.rsplit(".", 1)[-1]
        # Legacy stores used "incident" as a pseudo-type (EvolvePlayBoost /
        # Erawan incident traces). Map to EPISODIC — an incident is an event —
        # so old traces load instead of being skipped-and-dropped on save.
        if s.lower() == "incident":
            return MemoryType.EPISODIC
        for member in MemoryType:
            if s.lower() in (member.name.lower(), member.value.lower()):
                return member
        raise ValueError(
            f"Unknown memory type: {value!r}. Valid: {[m.value for m in MemoryType]}"
        )
    raise TypeError(f"memory_type must be MemoryType or str, got {type(value).__name__}")


class MemoryPhase(Enum):
    """Memory processing phases"""
    ENCODING = "encoding"           # Initial learning
    CONSOLIDATION = "consolidation" # Stabilization
    STORAGE = "storage"             # Long-term storage
    RETRIEVAL = "retrieval"         # Recall
    RECONSOLIDATION = "reconsolidation"  # Updating after retrieval
    FORGETTING = "forgetting"       # Decay/pruning


@dataclass
class MemoryTrace:
    """A single memory trace with full metadata"""
    trace_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    memory_type: MemoryType = MemoryType.EPISODIC
    content: str = ""
    embedding: Optional[List[float]] = None
    context: Dict[str, Any] = field(default_factory=dict)
    tags: Set[str] = field(default_factory=set)
    strength: float = 0.5           # Memory strength (0-1)
    vividness: float = 0.5          # Clarity of memory
    emotional_valence: float = 0.0  # -1 negative to 1 positive
    emotional_arousal: float = 0.0  # 0-1 intensity
    
    # Temporal
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_accessed: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    access_count: int = 0
    last_reinforced: Optional[datetime] = None
    
    # Forgetting curve
    decay_rate: float = 0.01        # Base decay per day
    last_consolidated: Optional[datetime] = None
    consolidation_count: int = 0
    
    # Associations
    linked_traces: Set[str] = field(default_factory=set)
    source_trace: Optional[str] = None  # For reconsolidation
    
    # Metadata
    importance: float = 0.5          # Explicit importance
    confidence: float = 0.8          # Confidence in accuracy
    privacy_level: int = 0           # 0=public, 1=private, 2=sensitive
    
    # Learning
    pattern_extracted: bool = False
    generalized_from: Optional[str] = None
    generalization_level: int = 0    # 0=specific, higher=more abstract
    
    def calculate_current_strength(self) -> float:
        """Calculate current strength using forgetting curve"""
        if self.strength <= 0:
            return 0.0
        
        accessed = self.last_accessed.replace(tzinfo=timezone.utc) if self.last_accessed.tzinfo is None else self.last_accessed
        days_since_access = max(0.0, (datetime.now(timezone.utc) - accessed).total_seconds() / 86400)
        
        # Ebbinghaus forgetting curve with modifications
        # Strength = initial * e^(-decay * time) * reinforcement_factor
        reinforcement = min(1.0, self.access_count * 0.1 + self.consolidation_count * 0.2)
        decay = self.decay_rate * (1 - reinforcement * 0.5)
        
        strength = self.strength * np.exp(-decay * days_since_access) * (1 + reinforcement * 0.5)
        
        # Boost for recent access
        if days_since_access < 1:
            strength *= 1.5
        elif days_since_access < 7:
            strength *= 1.2
        
        return max(0.0, min(1.0, strength))

    def should_consolidate(self) -> bool:
        """Check if memory should be consolidated"""
        if self.consolidation_count >= 5:
            return False
        if self.calculate_current_strength() < 0.3:
            return False
        if self.last_consolidated:
            consolidated = self.last_consolidated.replace(tzinfo=timezone.utc) if self.last_consolidated.tzinfo is None else self.last_consolidated
            days = (datetime.now(timezone.utc) - consolidated).total_seconds() / 86400
            if days < 1:
                return False
        return True

    def reinforce(self, amount: float = 0.1):
        """Reinforce memory (e.g., through retrieval or rehearsal)"""
        self.strength = min(1.0, self.strength + amount)
        self.access_count += 1
        self.last_accessed = datetime.now(timezone.utc)
        self.last_reinforced = datetime.now(timezone.utc)

    def decay(self):
        """Apply decay (called periodically). This can only ever LOWER strength.

        `calculate_current_strength()` is a *reported* value: it multiplies by a
        recency boost (x1.5 under a day, x1.2 under a week) and an amplification
        term (1 + reinforcement * 0.5). Writing that value back made a forgetting
        step a NET STRENGTHENER whenever the trace had been touched recently —
        and `retrieve()` refreshes `last_accessed` on every hit, so real traces
        were pinned at 1.0 forever and `_prune_weak_memories()` (threshold 0.15)
        was unreachable. Measured on the live store: 30 of 85 traces would have
        been *raised* to 1.0 by a decay pass, none could ever fall.

        Clamping to the stored value keeps the boost meaningful for reporting
        and retrieval ranking without letting the forgetting curve run backwards.
        """
        current_strength = self.calculate_current_strength()
        self.strength = min(self.strength, current_strength)

    def link_to(self, trace_id: str):
        """Create associative link"""
        self.linked_traces.add(trace_id)

    def to_dict(self) -> Dict:
        return {
            "trace_id": self.trace_id,
            "memory_type": self.memory_type.value,
            "content": self.content,
            "embedding": self.embedding,
            "context": self.context,
            "tags": list(self.tags),
            "strength": self.strength,
            "vividness": self.vividness,
            "emotional_valence": self.emotional_valence,
            "emotional_arousal": self.emotional_arousal,
            "created_at": self.created_at.isoformat(),
            "last_accessed": self.last_accessed.isoformat(),
            "access_count": self.access_count,
            "decay_rate": self.decay_rate,
            "last_consolidated": self.last_consolidated.isoformat() if self.last_consolidated else None,
            "consolidation_count": self.consolidation_count,
            "linked_traces": list(self.linked_traces),
            "source_trace": self.source_trace,
            "importance": self.importance,
            "confidence": self.confidence,
            "privacy_level": self.privacy_level,
            "pattern_extracted": self.pattern_extracted,
            "generalized_from": self.generalized_from,
            "generalization_level": self.generalization_level,
        }


@dataclass
class MemoryQuery:
    """Query for memory retrieval"""
    query_text: str = ""
    memory_types: List[MemoryType] = field(default_factory=lambda: list(MemoryType))
    tags: Set[str] = field(default_factory=set)
    context_filter: Dict[str, Any] = field(default_factory=dict)
    time_range: Optional[Tuple[datetime, datetime]] = None
    min_strength: float = 0.0
    max_results: int = 10
    include_linked: bool = True
    similarity_threshold: float = 0.2


@dataclass
class ConsolidationResult:
    """Result of memory consolidation"""
    consolidated_count: int = 0
    strengthened_count: int = 0
    pruned_count: int = 0
    patterns_extracted: int = 0
    generalized_concepts: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


class EnhancedMemorySystem:
    """
    Enhanced Hierarchical Memory System with Self-Learning
    
    Features:
    - Hierarchical memory (Working, Episodic, Semantic, Procedural)
    - Spaced repetition & spaced retrieval
    - Memory consolidation during "sleep"
    - Pattern extraction & generalization
    - Associative recall with spreading activation
    - Forgetting curve management
    - Cross-session persistence
    """

    def __init__(
        self,
        storage_path: Optional[Path] = None,
        config: Optional[Dict] = None,
        embedding_fn: Optional[Callable[[str], List[float]]] = None,
        ghost_client: Optional[Any] = None,
    ):
        self.config = config or {}
        self.storage_path = storage_path or Path.home() / ".jebat" / "memory"
        self.storage_path.mkdir(parents=True, exist_ok=True)
        
        # Memory stores by type
        self.traces: Dict[str, MemoryTrace] = {}
        self.traces_by_type: Dict[MemoryType, Set[str]] = defaultdict(set)
        self.traces_by_tag: Dict[str, Set[str]] = defaultdict(set)
        
        # Working memory (short-term, limited capacity)
        self.working_memory: deque = deque(maxlen=7)  # Miller's 7±2
        self.working_memory_capacity = 7
        
        # Activation spreading
        self.activation: Dict[str, float] = defaultdict(float)
        self.activation_decay = 0.95
        
        # Consolidation
        self.consolidation_interval = self.config.get("consolidation_interval", 3600)  # seconds
        self.min_strength_threshold = self.config.get("min_strength_threshold", 0.15)
        self.max_memories_per_type = self.config.get("max_memories_per_type", 10000)
        
        # Pattern extraction
        self.pattern_min_occurrences = 3
        # Character n-gram Jaccard. Calibrated on the live store (2026-09-19):
        # at 0.20 the same-topic clusters (Erawan convention/gotcha/PM2 groups)
        # separate cleanly into ~3-member themes; below ~0.18 unrelated traces
        # start chaining through a few shotgun-similar pairs, above ~0.25 the
        # genuine themes fall apart. The previous 0.8 was never reachable —
        # real multi-sentence traces score 0.01-0.34 pairwise.
        self.pattern_similarity_threshold = self.config.get(
            "pattern_similarity_threshold", 0.20
        )
        self.extracted_patterns: Dict[str, Dict] = {}
        
        # Generalization
        self.generalizations: Dict[str, Dict] = {}
        self.concept_weights: Dict[str, float] = defaultdict(float)
        self.concept_graph: Dict[str, set] = defaultdict(set)
        
        # Forgetting
        self.forgetting_curve_enabled = True
        self.base_decay_rate = 0.01  # per day
        
        # Persistence
        self.storage_path = storage_path or Path.home() / ".jebat" / "memory"
        self.storage_path.mkdir(parents=True, exist_ok=True)
        self.traces_file = self.storage_path / "traces.json"
        if not hasattr(EnhancedMemorySystem, "_persistence_lock"):
            EnhancedMemorySystem._persistence_lock = threading.RLock()
        self.patterns_file = self.storage_path / "patterns.json"
        self.metadata_file = self.storage_path / "metadata.json"
        
        # Embedding function for semantic search
        self.embedding_fn = embedding_fn
        
        # Ghost DB for vector search
        self.ghost_client = ghost_client
        self._ghost_collection = "memory_traces"
        self._ghost_dimension = 0  # Set on first embed
        
        # Background tasks
        self._consolidation_task: Optional[asyncio.Task] = None
        self._forgetting_task: Optional[asyncio.Task] = None
        self._running = False
        
        # Load existing
        self._load()

    # ── Core Memory Operations ───────────────────────────────────────

    async def encode(
        self,
        content: str,
        memory_type: MemoryType = MemoryType.EPISODIC,
        context: Optional[Dict] = None,
        tags: Optional[Set[str]] = None,
        importance: float = 0.5,
        emotional_valence: float = 0.0,
        emotional_arousal: float = 0.0,
        tags_set: Optional[Set[str]] = None,
        source_trace_id: Optional[str] = None,
    ) -> MemoryTrace:
        """Encode a new memory trace"""
        # Normalize string memory_type ("semantic" -> MemoryType.SEMANTIC).
        # MemoryTrace.to_dict does `.value` on memory_type, so a raw string
        # crashes serialization and (before the _save re-raise fix) silently
        # discarded the whole store on save. Accept both, store the enum.
        memory_type = coerce_memory_type(memory_type)
        normalized_content = content.strip()
        normalized_context = context or {}
        # Compare on the CONTENT identity, not raw context equality: a caller
        # that passes a per-write token (e.g. MemoryManager's `legacy_id`) must
        # still dedup. Raw equality turned every re-store into a new trace.
        candidate = MemoryTrace(
            memory_type=memory_type,
            content=normalized_content,
            context=normalized_context,
        )
        candidate_key = self._identity_key(candidate)
        for existing in self.traces.values():
            if self._identity_key(existing) == candidate_key:
                return existing
        # Drop volatile write-metadata before it is persisted.
        normalized_context = {
            k: v for k, v in normalized_context.items()
            if k not in self.VOLATILE_CONTEXT_KEYS
        }
        trace = MemoryTrace(
            memory_type=memory_type,
            content=normalized_content,
            context=normalized_context,
            tags=tags_set or tags or set(),
            importance=importance,
            emotional_valence=emotional_valence,
            emotional_arousal=emotional_arousal,
            source_trace=source_trace_id,
            decay_rate=self._calculate_decay_rate(memory_type, importance),
        )

        # Generate embedding if available
        if self.embedding_fn:
            try:
                trace.embedding = await self._get_embedding(content)
            except Exception:
                pass

        self._store_trace(trace)
        self._activate_trace(trace.trace_id, activation=1.0)

        # Index in Ghost DB for vector search (best-effort)
        if trace.embedding:
            await self._index_trace_in_ghost(trace)

        # Add to working memory if episodic/working
        if memory_type in (MemoryType.EPISODIC, MemoryType.WORKING):
            self._add_to_working_memory(trace.trace_id)

        # Auto-link to active memories
        await self._auto_associate(trace)
        self._save()

        return trace

    def store(
        self,
        content: str,
        memory_type: Union[str, MemoryType] = MemoryType.EPISODIC,
        tags: Optional[Union[List[str], Set[str]]] = None,
        confidence: float = 0.8,
        importance: float = 0.5,
        context: Optional[Dict[str, Any]] = None,
    ) -> MemoryTrace:
        """Store a memory trace synchronously with persistence."""
        m_type = coerce_memory_type(memory_type)
        tag_set = set(tags) if tags else set()
        normalized_content = content.strip()
        normalized_context = context or {}
        # Same identity as encode(): re-storing identical content is a no-op,
        # not a new trace (the sync path used to skip dedup entirely).
        candidate = MemoryTrace(
            memory_type=m_type,
            content=normalized_content,
            context=normalized_context,
        )
        candidate_key = self._identity_key(candidate)
        for existing in self.traces.values():
            if self._identity_key(existing) == candidate_key:
                return existing
        trace = MemoryTrace(
            memory_type=m_type,
            content=normalized_content,
            context=normalized_context,
            tags=tag_set,
            importance=importance,
            confidence=confidence,
            decay_rate=self._calculate_decay_rate(m_type, importance),
        )
        self._store_trace(trace)
        self._activate_trace(trace.trace_id, activation=1.0)
        if m_type in (MemoryType.EPISODIC, MemoryType.WORKING):
            self._add_to_working_memory(trace.trace_id)
        self._save()
        return trace

    async def retrieve(
        self,
        query: Union[str, MemoryQuery],
        memory_types: Optional[List[MemoryType]] = None,
        limit: int = 10,
        min_strength: float = 0.0,
        include_linked: bool = True,
    ) -> List[MemoryTrace]:
        """Retrieve memories matching query.
        
        Uses Ghost DB vector search when available and embedding function is set.
        Falls back to n-gram similarity otherwise.
        """
        if isinstance(query, str):
            query = MemoryQuery(
                query_text=query,
                memory_types=memory_types or list(MemoryType),
                max_results=limit,
                min_strength=min_strength,
                include_linked=include_linked,
            )
        
        # ── Ghost DB vector search (preferred) ──────────────────────
        vector_scores: Dict[str, float] = {}
        if self.ghost_client and self.embedding_fn and query.query_text:
            try:
                query_embedding = await self._get_embedding(query.query_text)
                if query_embedding:
                    vector_results = await self._vector_search_ghost(
                        query_embedding, top_k=query.max_results * 3
                    )
                    vector_scores = {tid: score for tid, score in vector_results}
            except Exception:
                pass  # Fall back to n-gram
        
        # ── Calculate scores for all candidates ─────────────────────
        candidates = []
        for trace_id in self.traces:
            trace = self.traces[trace_id]
            
            # Type filter
            if query.memory_types and trace.memory_type not in query.memory_types:
                continue
            
            # Strength filter
            current_strength = trace.calculate_current_strength()
            if current_strength < query.min_strength:
                continue
            
            # Tag filter
            if query.tags and not query.tags.intersection(trace.tags):
                continue
            
            # Context filter
            if query.context_filter:
                if not all(trace.context.get(k) == v for k, v in query.context_filter.items()):
                    continue
            
            # Time range filter
            if query.time_range:
                if not (query.time_range[0] <= trace.created_at <= query.time_range[1]):
                    continue
            
            # Similarity: prefer vector search, fallback to n-gram
            if trace_id in vector_scores:
                similarity = vector_scores[trace_id]
            elif query.query_text and trace.content:
                similarity = self._text_similarity(query.query_text, trace.content)
            else:
                similarity = 1.0
            
            if similarity < query.similarity_threshold:
                continue
            
            # Activation boost
            activation = self.activation.get(trace.trace_id, 0)
            
            # Score: vector similarity gets higher weight when available
            if trace_id in vector_scores:
                score = current_strength * 0.3 + activation * 0.1 + similarity * 0.6
            else:
                score = current_strength * 0.6 + activation * 0.3 + similarity * 0.1
            candidates.append((score, trace))

        # Sort by score and limit
        candidates.sort(key=lambda x: x[0], reverse=True)
        results = [trace for _, trace in candidates[:query.max_results]]

        # Include linked traces, then trim: reinforcement below must touch
        # exactly the returned traces, not extras sliced away afterwards.
        if query.include_linked:
            linked = {}
            for trace in results:
                for linked_id in trace.linked_traces:
                    if linked_id in self.traces:
                        linked[linked_id] = self.traces[linked_id]
            results.extend(linked.values())
        results = results[:query.max_results]

        # Update access stats -- and persist them: an unsaved reinforcement was
        # lost on every restart, so the forgetting curve treated recalled
        # memories as never recalled.
        if results:
            for trace in results:
                trace.reinforce(0.05)
            self._save()

        return results

    async def consolidate(self, force: bool = False, trace_ids: Optional[Set[str]] = None) -> ConsolidationResult:
        """Consolidate selected evidence without crossing project boundaries."""
        result = ConsolidationResult()
        traces = [t for t in self.traces.values() if trace_ids is None or t.trace_id in trace_ids]
        to_consolidate = [t for t in traces if force or t.should_consolidate()]

        # 2. Strengthen important memories
        #
        # Reinforcing a trace calls trace.reinforce(), which sets
        # last_accessed = now. That is correct for a memory that was
        # RECALLED — but this loop touches every trace unconditionally, so
        # each dream reset the decay clock and bumped access_count, pinning
        # strength at 1.0 and making _prune_weak_memories() unreachable
        # (nothing could ever fall below min_strength_threshold). A trace
        # that is consolidated purely because a scheduler ran must not be
        # treated as "recalled": leave last_accessed alone so the forgetting
        # curve can actually run.
        now = datetime.now(timezone.utc)
        for trace in to_consolidate:
            if trace.calculate_current_strength() > 0.4:
                trace.strength = min(1.0, trace.strength + 0.15)
                trace.last_consolidated = now
                trace.consolidation_count += 1
                result.strengthened_count += 1
            result.consolidated_count += 1

        # Cluster only surviving evidence; a pruned trace cannot support new knowledge.
        pruned = self._prune_weak_memories(trace_ids)
        result.pruned_count = pruned
        traces = [trace for trace in traces if trace.trace_id in self.traces]
        # 3. Pattern extraction
        patterns = await self._extract_patterns(traces)
        result.patterns_extracted = len(patterns)

        # 4. Generalization
        generalizations = await self._extract_generalizations(traces)
        result.generalized_concepts = generalizations


        # Save changes
        self._save(force=bool(pruned))
        
        return result

    async def _extract_patterns(self, traces: Optional[List[MemoryTrace]] = None) -> List[str]:
        """Extract recurring themes by clustering trace CONTENT.

        The previous implementation required `jaccard(intersection of ALL word
        sets, union of ALL word sets) > 0.8` inside a tag group. Measured on the
        live store, that predicate is unreachable: the all-vs-all form is bounded
        above by the minimum pairwise similarity, and real multi-sentence traces
        (per-gotcha reports, deploy logs) score 0.01-0.34 pairwise. `patterns`
        was therefore structurally guaranteed to stay empty.

        Replacement: character n-gram similarity over content, connected
        components at `pattern_similarity_threshold`, then trim members whose
        MEAN similarity to the rest is below threshold (single-linkage chains
        unrelated traces through a few shotgun-similar pairs). A component of
        >= `pattern_min_occurrences` survivors is a recurring theme.

        Grouping is by content, not by tag: the bookkeeping tags every trace
        carries ("project", "project:X", "category:Y") group unrelated memories,
        so they can label a cluster but must not define one.
        """
        patterns: List[str] = []
        known_sources = {tuple(sorted(p.get("traces", []))) for p in self.extracted_patterns.values()}
        traces = list(self.traces.values()) if traces is None else traces
        if len(traces) < self.pattern_min_occurrences:
            return patterns

        for cluster in self._cluster_similar(traces):
            label = self._pattern_label(cluster)
            if not label:
                continue
            pattern = self._extract_pattern(label, cluster)
            if not pattern:
                continue
            ids = sorted(t.trace_id for t in cluster)
            key = "pattern_" + hashlib.sha256("\0".join(ids).encode()).hexdigest()[:24]
            if tuple(ids) in known_sources:
                continue
            patterns.append(pattern)
            self.extracted_patterns[key] = {
                "description": pattern,
                "tag": label,
                "count": len(cluster),
                "traces": ids,
                "extracted_at": datetime.now(timezone.utc).isoformat(),
            }
            known_sources.add(tuple(ids))
            for t in cluster:
                t.pattern_extracted = True

        return patterns

    def _cluster_similar(self, traces: List[MemoryTrace]) -> List[List[MemoryTrace]]:
        """Connected components at the similarity threshold, chain-trimmed."""
        n = len(traces)
        threshold = self.pattern_similarity_threshold
        adj: Dict[int, Set[int]] = defaultdict(set)
        # Compute each text's n-grams once, not once per comparison.
        grams = []
        scopes = []
        for trace in traces:
            text = trace.content.lower()
            grams.append({text[i:i + 3] for i in range(len(text) - 2)})
            scopes.append((trace.context.get("project_root"), tuple(sorted(t for t in trace.tags if t.startswith("project:")))))

        def similarity(i: int, j: int) -> float:
            if scopes[i] != scopes[j] or not grams[i] or not grams[j]:
                return 0.0
            intersection = len(grams[i] & grams[j])
            return intersection / (len(grams[i]) + len(grams[j]) - intersection)

        for i in range(n):
            for j in range(i + 1, n):
                if similarity(i, j) >= threshold:
                    adj[i].add(j)
                    adj[j].add(i)

        seen: Set[int] = set()
        clusters: List[List[MemoryTrace]] = []
        for start in range(n):
            if start in seen or not adj[start]:
                continue
            stack = [start]
            component: List[int] = []
            while stack:
                node = stack.pop()
                if node in seen:
                    continue
                seen.add(node)
                component.append(node)
                stack.extend(adj[node] - seen)

            # Trim until every member clears the threshold against the MEAN of
            # the others. Drops the dissimilar tail that single-linkage drags in.
            changed = True
            while changed and len(component) >= self.pattern_min_occurrences:
                changed = False
                for member in list(component):
                    others = [o for o in component if o != member]
                    if not others:
                        component.remove(member)
                        changed = True
                        break
                    mean = sum(similarity(member, other) for other in others) / len(others)
                    if mean < threshold:
                        component.remove(member)
                        changed = True
                        break

            if len(component) >= self.pattern_min_occurrences:
                clusters.append([traces[i] for i in component])

        return clusters

    @staticmethod
    def _pattern_label(cluster: List[MemoryTrace]) -> str:
        """Tag used to name a pattern.

        Prefer the subject-matter tags the cluster shares. Traces that carry
        only bookkeeping tags still deserve a name — falling back to them beats
        emitting an unlabelled `Pattern: ` (the degenerate row class the
        2026-09-19 generalization fix removed).
        """
        counts: Dict[str, int] = defaultdict(int)
        for t in cluster:
            for tag in t.tags:
                counts[tag] += 1
        # Tags must be shared by the whole cluster to describe it.
        shared = [tag for tag, c in counts.items() if c == len(cluster)]
        subject = sorted(t for t in shared if not is_bookkeeping_tag(t))
        if subject:
            return ", ".join(subject[:3])
        # Fall back to the pipeline tags, minus the ones every trace carries.
        fallback = sorted(
            t for t in shared if t not in ("project", "ultra_loop") and not t.startswith("cycle:")
        )
        return ", ".join(fallback[:3])

    def _similarity(self, text_a: str, text_b: str) -> float:
        """Similarity used for pattern clustering (delegates to _text_similarity)."""
        return self._text_similarity(text_a, text_b)

    def _are_similar(self, contents: List[str]) -> bool:
        """Check if contents are similar enough for pattern"""
        if len(contents) < 2:
            return False
        # Mean pairwise similarity rather than the all-vs-all intersection:
        # the latter is bounded by min(pairwise) and cannot pass any useful
        # threshold on real multi-sentence traces.
        pairs = [
            self._similarity(a, b)
            for i, a in enumerate(contents)
            for b in contents[i + 1 :]
        ]
        if not pairs:
            return False
        return (sum(pairs) / len(pairs)) >= self.pattern_similarity_threshold

    def _extract_pattern(self, tag: str, traces: List[MemoryTrace]) -> str:
        """Extract pattern description from similar traces"""
        # Rank words by how much of the cluster uses them. The previous
        # implementation intersected the word sets of EVERY trace, which is
        # bounded by the rarest word in the cluster — on real multi-sentence
        # traces that intersection is empty, so every pattern came out as
        # "recurring themes: " with nothing after it.
        counts: Dict[str, int] = defaultdict(int)
        for t in traces:
            for word in set(t.content.lower().split()):
                counts[word] += 1
        width = len(traces)
        # Only words the whole cluster shares describe the cluster.
        shared = sorted(
            (w for w, c in counts.items() if c == width),
            key=lambda w: (-counts[w], -len(w), w),
        )
        themes = ", ".join(shared[:5]) if shared else "content cluster"
        return f"Pattern: {tag} - recurring themes: {themes}"

    async def _extract_generalizations(self, traces: Optional[List[MemoryTrace]] = None) -> List[str]:
        """Extract generalizations from specific memories"""
        generalizations = []
        known_sources = {tuple(sorted(g.get("source_traces", []))) for g in self.generalizations.values()}

        # Group by CONTENT similarity, not by an exact tag-tuple key.
        # The old key was `tuple(sorted(tags))[:3]`, which is an identity
        # comparison: two episodes describing the same theme but carrying
        # different tag sets land in different groups, and untagged episodes
        # all collapse into one "untagged" group where intersection is empty.
        # Either way no group ever reached the size threshold with shared
        # subject matter.
        traces = list(self.traces.values()) if traces is None else traces
        episodic = [t for t in traces if t.memory_type == MemoryType.EPISODIC]
        if len(episodic) < 3:
            return generalizations

        for cluster in self._cluster_similar(episodic):
            gen = self._create_generalization(cluster)
            if gen and tuple(gen["source_traces"]) not in known_sources:
                self.generalizations[gen["id"]] = gen
                generalizations.append(gen["concept"])
                known_sources.add(tuple(gen["source_traces"]))

        return generalizations

    def _create_generalization(self, traces: List[MemoryTrace]) -> Optional[Dict]:
        """Create a generalized semantic memory from episodes"""
        if len(traces) < self.pattern_min_occurrences:
            return None

        # Common subject-matter tags across ALL traces. The previous guard was
        # `set.intersection(*[...]) if traces[0].tags else set()` — `tags` is
        # a set, so `if traces[0].tags` is truthy whenever ANY tag exists, and
        # then intersection often yields the empty set for heterogeneous
        # traces. That produced 178 generalizations all named exactly
        # "Generalized: " (empty concept) and carries no retrievable meaning.
        tagsets = [set(t.tags) for t in traces if t.tags]
        common_tags = set.intersection(*tagsets) if tagsets else set()
        concept_tags = sorted(t for t in common_tags if not is_bookkeeping_tag(t))

        # Clusters are formed on content, so traces that carry only pipeline
        # tags are still a real theme — name them from their shared tags and
        # fall back to the cluster label rather than dropping the concept.
        if not concept_tags:
            concept_tags = sorted(
                t for t in common_tags
                if t not in ("project", "ultra_loop") and not t.startswith("cycle:")
            )
        if not concept_tags:
            label = self._pattern_label(traces)
            if not label:
                return None
            concept_tags = [label]

        source_ids = sorted(t.trace_id for t in traces)
        gen_id = "gen_" + hashlib.sha256("\0".join(source_ids).encode()).hexdigest()[:24]
        return {
            "id": gen_id,
            "concept": f"Generalized: {', '.join(concept_tags[:3])}",
            "source_traces": source_ids,
            "confidence": min(1.0, len(traces) * 0.15),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

    def _prune_weak_memories(self, trace_ids: Optional[Set[str]] = None) -> int:
        """Remove memories below threshold"""
        pruned = 0
        to_remove = []

        for trace_id, trace in self.traces.items():
            if trace_ids is not None and trace_id not in trace_ids:
                continue
            if trace.calculate_current_strength() < self.min_strength_threshold:
                to_remove.append(trace_id)

        for trace_id in to_remove:
            self._remove_trace(trace_id)
            pruned += 1
        if to_remove:
            removed = set(to_remove)
            self.working_memory = deque((tid for tid in self.working_memory if tid not in removed), maxlen=self.working_memory_capacity)
            for trace in self.traces.values():
                trace.linked_traces.difference_update(removed)
                if trace.source_trace in removed:
                    trace.source_trace = None
            self.extracted_patterns = {key: value for key, value in self.extracted_patterns.items() if not removed.intersection(value.get("traces", []))}
            self.generalizations = {key: value for key, value in self.generalizations.items() if not removed.intersection(value.get("source_traces", []))}

        return pruned

    def _forgetting_curve_step(self):
        """Apply forgetting curve decay to all traces"""
        if not self.forgetting_curve_enabled:
            return

        for trace in self.traces.values():
            trace.decay()

        # Remove extremely weak memories
        self._prune_weak_memories()

    # ── Working Memory ──────────────────────────────────────────────

    def _add_to_working_memory(self, trace_id: str):
        if trace_id in self.working_memory:
            self.working_memory.remove(trace_id)
        self.working_memory.appendleft(trace_id)

    def get_working_memory(self) -> List[MemoryTrace]:
        return [self.traces[tid] for tid in self.working_memory if tid in self.traces]

    def clear_working_memory(self):
        self.working_memory.clear()

    # ── Activation Spreading ────────────────────────────────────────

    def _activate_trace(self, trace_id: str, activation: float = 1.0):
        if trace_id in self.traces:
            self.activation[trace_id] = min(1.0, self.activation.get(trace_id, 0) + activation)

    def spread_activation(self, trace_id: str, activation: float = 0.5, depth: int = 2):
        """Spread activation to linked traces"""
        if depth <= 0 or trace_id not in self.traces:
            return

        trace = self.traces[trace_id]
        spread_amount = activation * 0.7

        for linked_id in trace.linked_traces:
            if linked_id in self.traces:
                self.activation[linked_id] = min(1.0, self.activation.get(linked_id, 0) + spread_amount)
                if depth > 1:
                    self.spread_activation(linked_id, activation * 0.5, depth - 1)

    def decay_activation(self):
        """Decay all activations"""
        for trace_id in self.activation:
            self.activation[trace_id] *= self.activation_decay
            if self.activation[trace_id] < 0.01:
                del self.activation[trace_id]

    # ── Retrieval Helpers ───────────────────────────────────────────

    def _text_similarity(self, text1: str, text2: str) -> float:
        """Simple text similarity with n-gram fallback"""
        # Text clustering remains available even when vector retrieval is configured.
        # Character n-gram similarity (better than word overlap for partial matches)
        def get_ngrams(text: str, n: int = 3) -> Set[str]:
            text = text.lower()
            return {text[i:i+n] for i in range(len(text) - n + 1)}
        
        ngrams1 = get_ngrams(text1)
        ngrams2 = get_ngrams(text2)
        
        if not ngrams1 or not ngrams2:
            return 0.0
        
        intersection = ngrams1.intersection(ngrams2)
        union = ngrams1.union(ngrams2)
        return len(intersection) / len(union) if union else 0.0

    async def _get_embedding(self, text: str) -> List[float]:
        if self.embedding_fn:
            return await self.embedding_fn(text)
        return []

    # ── Ghost DB Vector Search ────────────────────────────────────────

    def _ensure_ghost_collection(self, dimension: int) -> None:
        """Create Ghost DB collection if it doesn't exist."""
        if not self.ghost_client:
            return
        if self._ghost_dimension == dimension and self._ghost_collection in [
            c.name for c in self.ghost_client.list_collections()
        ]:
            return
        try:
            from jebat.features.ghost_db.models import Collection, HNSWParams, DistanceMetric
            self.ghost_client.create_collection(
                Collection(
                    name=self._ghost_collection,
                    dimension=dimension,
                    metric=DistanceMetric.COSINE,
                    hnsw=HNSWParams(m=16, ef_construction=200),
                )
            )
            self._ghost_dimension = dimension
        except Exception:
            pass  # Collection may already exist

    async def _index_trace_in_ghost(self, trace: MemoryTrace) -> None:
        """Index a memory trace in Ghost DB for vector search."""
        if not self.ghost_client or not trace.embedding:
            return
        try:
            import numpy as np
            vec = np.array(trace.embedding, dtype=np.float32)
            self._ensure_ghost_collection(len(trace.embedding))
            metadata = {
                "memory_type": trace.memory_type.value,
                "importance": trace.importance,
                "created_at": trace.created_at.isoformat(),
            }
            if hasattr(self.ghost_client, "insert_batch"):
                from jebat.features.ghost_db.models import Document
                self.ghost_client.insert_batch(
                    self._ghost_collection,
                    [Document(
                        id=trace.trace_id,
                        collection=self._ghost_collection,
                        vector=vec.tolist(),
                        text=trace.content[:1000],
                        metadata=metadata,
                    )],
                )
            else:
                self.ghost_client.upsert(
                    collection=self._ghost_collection,
                    documents=[type("LegacyDocument", (), {
                        "id": trace.trace_id,
                        "text": trace.content[:1000],
                        "embedding": vec,
                        "metadata": metadata,
                    })()],
                )
        except Exception:
            pass  # Best-effort indexing

    async def _vector_search_ghost(
        self, query_embedding: List[float], top_k: int = 10
    ) -> List[Tuple[str, float]]:
        """Search Ghost DB for similar vectors. Returns [(trace_id, score), ...]."""
        if not self.ghost_client or not query_embedding:
            return []
        try:
            import numpy as np
            vec = np.array(query_embedding, dtype=np.float32)
            results = self.ghost_client.search(
                collection=self._ghost_collection,
                query_vector=vec,
                k=top_k,
            )
            scores = []
            for result in results:
                if hasattr(result, "document"):
                    scores.append((result.document.id, float(result.score)))
                else:
                    scores.append((result.id, 1.0 - result.distance))
            return scores
        except Exception:
            return []

    # ── Decay ─────────────────────────────────────────────────────────

    def _calculate_decay_rate(self, memory_type: MemoryType, importance: float) -> float:
        base_rates = {
            MemoryType.WORKING: 0.5,
            MemoryType.EPISODIC: 0.02,
            MemoryType.SEMANTIC: 0.005,
            MemoryType.PROCEDURAL: 0.001,
            MemoryType.EMOTIONAL: 0.01,
            MemoryType.PROSPECTIVE: 0.1,
        }
        base = base_rates.get(memory_type, 0.01)
        return base * (1 - importance * 0.5)

    # ── Storage ──────────────────────────────────────────────────────

    def _store_trace(self, trace: MemoryTrace):
        self.traces[trace.trace_id] = trace
        self.traces_by_type[trace.memory_type].add(trace.trace_id)
        for tag in trace.tags:
            self.traces_by_tag[tag].add(trace.trace_id)

    def _remove_trace(self, trace_id: str):
        if trace_id in self.traces:
            trace = self.traces[trace_id]
            self.traces_by_type[trace.memory_type].discard(trace_id)
            for tag in trace.tags:
                self.traces_by_tag[tag].discard(trace_id)
            del self.traces[trace_id]
            self.activation.pop(trace_id, None)

    def forget(self, trace_id: str) -> int:
        """Permanently delete a trace, persisting the removal.

        Public counterpart to `_remove_trace`. `MemoryManager` stores its own
        record first and then links the enhanced trace back to it through
        `source_trace`, so an id coming from `MemoryManager` is normally a
        *source* id rather than a trace id. Delete both, or the content is
        still returned by `retrieve()` and reappears on the next search.

        Also prunes dangling links and clears the working-memory slot, so a
        forgotten trace cannot resurface through activation or rehearsal.

        Returns the number of traces removed (0 when the id was unknown).
        """
        doomed = [
            tid for tid, trace in self.traces.items()
            if tid == trace_id or trace.source_trace == trace_id
        ]
        if not doomed:
            return 0

        for tid in doomed:
            self._remove_trace(tid)
            try:
                self.working_memory.remove(tid)
            except ValueError:
                pass

        # Dangling references would resurrect the id on the next _load prunes.
        live = set(self.traces)
        for trace in self.traces.values():
            trace.linked_traces &= live
            if trace.source_trace and trace.source_trace not in live:
                trace.source_trace = None

        # `force`: an explicit forget may empty the store, which the
        # anti-clobber guard would otherwise refuse to persist — the deletion
        # would look applied in-process and reappear on the next load.
        self._save(force=True, deleted_ids=frozenset(doomed))
        return len(doomed)

    async def _auto_associate(self, trace: MemoryTrace):
        """Automatically associate with similar active memories"""
        active_ids = [tid for tid, act in self.activation.items() if act > 0.3]
        for active_id in active_ids[:5]:
            if active_id != trace.trace_id and active_id in self.traces:
                trace.link_to(active_id)
                self.traces[active_id].link_to(trace.trace_id)

    # ── Background Tasks ────────────────────────────────────────────

    async def start_background_tasks(self):
        """Start background consolidation and forgetting tasks"""
        self._running = True
        self._consolidation_task = asyncio.create_task(self._consolidation_loop())
        self._forgetting_task = asyncio.create_task(self._forgetting_loop())

    async def stop_background_tasks(self):
        self._running = False
        if self._consolidation_task:
            self._consolidation_task.cancel()
        if self._forgetting_task:
            self._forgetting_task.cancel()

    async def _consolidation_loop(self):
        while self._running:
            try:
                await asyncio.sleep(self.consolidation_interval)
                if self._running:
                    await self.consolidate()
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"Consolidation error: {e}")

    async def _forgetting_loop(self):
        while self._running:
            try:
                await asyncio.sleep(3600)  # Hourly
                if self._running:
                    self._forgetting_curve_step()
                    self.decay_activation()
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"Forgetting error: {e}")

    # ── Persistence ─────────────────────────────────────────────────

    def _save(self, force: bool = False, *, deleted_ids: frozenset[str] = frozenset()):
        """Save memory to disk. Failure is surfaced loudly — a silently
        swallowed save exception previously lost traces with no trace of
        the error (a corrupt trace made the whole write no-op).

        DATA-LOSS GUARD (2026-08-17): if the on-disk store has traces but
        the in-memory state is EMPTY (a failed _load decoding a non-empty
        file), refuse to overwrite — a save here would clobber the store.
        The previous cp1252-on-Windows load failure produced exactly this:
        load printed an error, loaded 0 traces, and the next _save wiped
        60+ traces. Always write UTF-8 (Windows default is cp1252).

        `force=True` is for deliberate deletions (`forget`) that legitimately
        empty the store. It cannot mask a failed load: a load failure leaves 0
        traces, so `forget` finds nothing to remove and never reaches a save.
        """
        try:
            if (not force) and len(self.traces) == 0 and self.traces_file.exists() and self.traces_file.stat().st_size > 100:
                print(
                    f"Memory save ABORTED: {len(self.traces)} in-memory traces but "
                    f"{self.traces_file} has {self.traces_file.stat().st_size}B on disk — "
                    f"refusing to clobber the store. Restore from a .bak and fix _load."
                )
                return
            with self._persistence_lock, self._process_file_lock(self.traces_file):
                # Merge traces committed by sibling workers after this instance
                # loaded. Local state remains authoritative for deliberate deletes.
                if self.traces_file.exists():
                    with open(self.traces_file, encoding="utf-8") as f:
                        persisted = json.load(f).get("traces", {})
                    for key, raw in persisted.items():
                        if key not in self.traces and key not in deleted_ids:
                            item = dict(raw)
                            for field_name in ("created_at", "last_accessed", "last_reinforced", "last_consolidated"):
                                if item.get(field_name):
                                    item[field_name] = datetime.fromisoformat(item[field_name])
                            item["tags"] = set(item.get("tags", []))
                            item["linked_traces"] = set(item.get("linked_traces", []))
                            item["memory_type"] = coerce_memory_type(item.get("memory_type"))
                            known = set(MemoryTrace.__dataclass_fields__)
                            trace = MemoryTrace(**{k: v for k, v in item.items() if k in known})
                            self._store_trace(trace)
                data = {
                    "traces": {k: v.to_dict() for k, v in self.traces.items()},
                    "patterns": self.extracted_patterns,
                    "generalizations": self.generalizations,
                    "concept_weights": dict(self.concept_weights),
                    "concept_graph": {k: list(v) for k, v in self.concept_graph.items()},
                }
                tmp = self.traces_file.with_name(f".{self.traces_file.name}.{uuid.uuid4().hex}.tmp")
                try:
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump(data, f, default=str, indent=2)
                    os.replace(tmp, self.traces_file)
                finally:
                    tmp.unlink(missing_ok=True)
        except Exception as e:
            print(f"Memory save error: {e}")
            raise

    def _prune_idle_loop_traces(self) -> int:
        """Drop ultra_loop heartbeat traces that carry no work (self-healing).

        `ultra_loop.memory_phase` used to encode one episodic trace per cycle
        with a unique `cycle:` tag, regardless of whether the cycle did
        anything. A daemon polls far more often than it acts, so this filled
        the store with ~95% heartbeats ("Made 0 decisions, Executed 0 tasks")
        and starved pattern/generalization extraction. The writer is fixed;
        this heals stores written before that fix.

        A trace is dropped only when ALL of these hold:
          * it is tagged `ultra_loop`
          * its own context reports 0 decisions AND 0 tasks
          * nothing OUTSIDE the ultra_loop set references it

        Idempotent: a clean store is a no-op.
        """
        heartbeat_ids = {
            tid for tid, t in self.traces.items()
            if "ultra_loop" in t.tags
            and not (t.context or {}).get("decisions")
            and not (t.context or {}).get("tasks")
        }
        if not heartbeat_ids:
            return 0

        # Never drop something a real trace or a generalization points at.
        referenced: Set[str] = set()
        for tid, t in self.traces.items():
            if tid in heartbeat_ids:
                continue
            for linked in t.linked_traces:
                if linked in heartbeat_ids:
                    referenced.add(linked)
            if t.source_trace in heartbeat_ids:
                referenced.add(t.source_trace)
        for gen in self.generalizations.values():
            for src in gen.get("source_traces", []):
                if src in heartbeat_ids:
                    referenced.add(src)

        to_drop = heartbeat_ids - referenced
        for tid in to_drop:
            self._remove_trace(tid)
        return len(to_drop)

    def _drop_empty_generalizations(self) -> int:
        """Drop generalizations whose concept is empty (self-healing).

        The old `_create_generalization` could emit `concept="Generalized: "`
        with no tags — 178 such rows were found in the wild, carrying no
        retrievable meaning.
        """
        degenerate = [
            gid for gid, gen in self.generalizations.items()
            if not (gen.get("concept") or "").replace("Generalized:", "").strip()
        ]
        for gid in degenerate:
            del self.generalizations[gid]
        return len(degenerate)
    @staticmethod
    @contextmanager
    def _process_file_lock(path: Path):
        """Exclusive cross-process lock for read-merge-write of one file.

        `_persistence_lock` is a threading lock: it serializes threads in one
        process, not processes. Two processes that both loaded before either
        saved each wrote their own snapshot over the other's -- 6 parallel
        writers left 1 fact. The lock file is separate from the data file, so
        os.replace on the data file never swaps the inode we hold locked.
        """
        lock_path = path.with_name(path.name + ".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(lock_path, "a+b")
        try:
            if os.name == "nt":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            yield
        finally:
            try:
                if os.name == "nt":
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            finally:
                fh.close()


    #: Context keys that identify a WRITE rather than the memory's content.
    #: `legacy_id` is `mem_<timestamp>` — unique per call — so treating it as
    #: part of a trace's identity made every re-store a new trace.
    VOLATILE_CONTEXT_KEYS: frozenset = frozenset({"legacy_id"})

    def _identity_key(self, trace: MemoryTrace) -> Tuple:
        """Key that identifies a trace's content, ignoring write metadata."""
        stable = {
            k: v for k, v in (trace.context or {}).items()
            if k not in self.VOLATILE_CONTEXT_KEYS
        }
        return (
            trace.memory_type,
            trace.content.strip().casefold(),
            json.dumps(stable, sort_keys=True, default=str),
        )

    def _merge_duplicate_traces(self) -> int:
        """Collapse traces identical in (type, content, stable context).

        `MemoryManager.store` used to pass a per-call unique `legacy_id` inside
        `context`, which defeated `encode()`'s dedup AND made the traces
        unmergeable by a plain context comparison. The result was one trace per
        call for the same text — 17+ identical "Learned to optimize database
        queries with indexes" rows in the live store. They inflate the store,
        and because clustering counts members, they manufacture a fake
        19-member "pattern" out of one repeated line.

        Keeps the strongest copy, merges access counts, folds the extras'
        associations onto the survivor, and strips the volatile key so the
        duplicates cannot recur. Idempotent.
        """
        groups: Dict[Tuple, List[str]] = defaultdict(list)
        for tid, t in self.traces.items():
            groups[self._identity_key(t)].append(tid)

        merged = 0
        for ids in groups.values():
            if len(ids) < 2:
                continue
            # Survivor: strongest, then most-accessed, then oldest (stable).
            ids.sort(key=lambda i: (-self.traces[i].strength, -self.traces[i].access_count, self.traces[i].created_at))
            keep = self.traces[ids[0]]
            for tid in ids[1:]:
                dup = self.traces[tid]
                keep.access_count += dup.access_count
                keep.consolidation_count = max(keep.consolidation_count, dup.consolidation_count)
                keep.importance = max(keep.importance, dup.importance)
                keep.strength = max(keep.strength, dup.strength)
                keep.linked_traces |= dup.linked_traces
                keep.linked_traces.discard(tid)
                self._remove_trace(tid)
                merged += 1
            keep.context = {
                k: v for k, v in (keep.context or {}).items()
                if k not in self.VOLATILE_CONTEXT_KEYS
            }

        # Point surviving links at the survivors.
        if merged:
            live = set(self.traces)
            for t in self.traces.values():
                t.linked_traces &= live
                if t.source_trace and t.source_trace not in live:
                    t.source_trace = None

        return merged

    def _load(self):
        try:
            if self.traces_file.exists():
                with open(self.traces_file, encoding="utf-8") as f:
                    data = json.load(f)

                for tid, td in data.get("traces", {}).items():
                    # Convert datetime strings back
                    for key in ["created_at", "last_accessed", "last_reinforced", "last_consolidated"]:
                        if td.get(key):
                            td[key] = datetime.fromisoformat(td[key])
                    td["tags"] = set(td.get("tags", []))
                    td["linked_traces"] = set(td.get("linked_traces", []))
                    td["memory_type"] = coerce_memory_type(td.get("memory_type"))
                    # Schema evolution: drop keys the dataclass no longer
                    # accepts (legacy traces carried extra fields like
                    # "project"). An unexpected-kwarg error here skips the
                    # trace, and the next _save then DROPS it from disk —
                    # filter instead so old traces survive load+save cycles.
                    known = set(MemoryTrace.__dataclass_fields__.keys())
                    td = {k: v for k, v in td.items() if k in known}
                    trace = MemoryTrace(**td)
                    self.traces[tid] = trace
                    self.traces_by_type[trace.memory_type].add(tid)
                    for tag in trace.tags:
                        self.traces_by_tag[tag].add(tid)

                self.extracted_patterns = data.get("patterns", {})
                self.generalizations = data.get("generalizations", {})
                self.concept_weights = defaultdict(float, data.get("concept_weights", {}))
                self.concept_graph = defaultdict(set, {k: set(v) for k, v in data.get("concept_graph", {}).items()})

                # One-time self-healing of stores written before the
                # ultra_loop heartbeat, empty-generalization, and
                # duplicate-trace fixes. Idempotent; persists only when it
                # actually changed things.
                heal_before = len(self.traces)
                healed_gen = self._drop_empty_generalizations()
                healed_dupes = self._merge_duplicate_traces()
                healed_traces = self._prune_idle_loop_traces()
                if healed_traces or healed_gen or healed_dupes:
                    print(
                        f"Memory migration: dropped {healed_traces} idle ultra_loop "
                        f"heartbeat trace(s) and {healed_dupes} duplicate(s) "
                        f"({heal_before} -> {len(self.traces)}), "
                        f"{healed_gen} empty generalization(s)."
                    )
                    self._save()
        except Exception as e:
            print(f"Memory load error: {e}")

    # ── Convenience Methods ────────────────────────────────────────

    async def remember(
        self,
        content: str,
        memory_type: MemoryType = MemoryType.EPISODIC,
        **kwargs
    ) -> MemoryTrace:
        """Convenience method to encode a memory"""
        return await self.encode(content, memory_type, **kwargs)

    async def recall(
        self,
        query: str,
        memory_type: Optional[MemoryType] = None,
        limit: int = 5,
    ) -> List[MemoryTrace]:
        """Convenience recall method"""
        return await self.retrieve(query, memory_types=[memory_type] if memory_type else None, limit=limit)

    def get_stats(self) -> Dict:
        """Get memory system statistics"""
        stats = {
            "total_traces": len(self.traces),
            "by_type": {t.value: len(ids) for t, ids in self.traces_by_type.items()},
            "working_memory_size": len(self.working_memory),
            "total_patterns": len(self.extracted_patterns),
            "generalizations": len(self.generalizations),
            "avg_strength": np.mean([t.calculate_current_strength() for t in self.traces.values()]) if self.traces else 0,
            "total_associations": sum(len(t.linked_traces) for t in self.traces.values()),
        }
        return stats


# ── Specialized Memory Classes ─────────────────────────────────────


class WorkingMemory:
    """Limited-capacity working memory with rehearsal"""
    
    def __init__(self, capacity: int = 7, rehearsal_interval: float = 10.0):
        self.capacity = capacity
        self.items: List[MemoryTrace] = []
        self.rehearsal_interval = rehearsal_interval
        self._rehearsal_task: Optional[asyncio.Task] = None

    def add(self, trace: MemoryTrace):
        if trace.trace_id in [i.trace_id for i in self.items]:
            # Move to front (recent)
            self.items = [i for i in self.items if i.trace_id != trace.trace_id]
        self.items.insert(0, trace)
        if len(self.items) > self.capacity:
            self.items.pop()

    def get_all(self) -> List[MemoryTrace]:
        return list(self.items)

    def clear(self):
        self.items.clear()


class SemanticMemory:
    """Long-term semantic knowledge base"""
    
    def __init__(self):
        self.concepts: Dict[str, Dict] = {}
        self.relations: Dict[str, Set[str]] = defaultdict(set)
        self.properties: Dict[str, Dict[str, Any]] = defaultdict(dict)

    def add_concept(self, concept: str, properties: Dict = None, relations: Dict[str, List[str]] = None):
        if concept not in self.concepts:
            self.concepts[concept] = {"count": 0, "confidence": 0.5}
        self.concepts[concept]["count"] += 1
        self.concepts[concept]["confidence"] = min(1.0, self.concepts[concept]["confidence"] + 0.05)
        
        if properties:
            self.properties[concept].update(properties)
        
        if relations:
            for rel_type, targets in relations.items():
                for target in targets:
                    self.relations[f"{concept}:{rel_type}"].add(target)

    def query(self, concept: str, relation: Optional[str] = None) -> Dict:
        result = {"concept": concept, "properties": self.properties.get(concept, {})}
        if relation:
            result["relations"] = list(self.relations.get(f"{concept}:{relation}", set()))
        else:
            result["all_relations"] = {
                k.split(":")[1]: list(v) for k, v in self.relations.items() if k.startswith(f"{concept}:")
            }
        return result


class ProceduralMemory:
    """Skill and procedure memory"""
    
    def __init__(self):
        self.procedures: Dict[str, Dict] = {}
        self.execution_counts: Dict[str, int] = defaultdict(int)
        self.success_rates: Dict[str, float] = {}

    def store_procedure(
        self,
        name: str,
        steps: List[str],
        preconditions: List[str] = None,
        postconditions: List[str] = None,
        tags: Set[str] = None,
    ):
        self.procedures[name] = {
            "name": name,
            "steps": steps,
            "preconditions": preconditions or [],
            "postconditions": postconditions or [],
            "tags": tags or set(),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "version": 1,
        }

    def execute(self, name: str, context: Dict = None) -> Dict:
        """Simulate procedure execution"""
        if name not in self.procedures:
            return {"success": False, "error": "Procedure not found"}
        
        proc = self.procedures[name]
        self.execution_counts[name] += 1
        
        # Simulate success based on history
        success_rate = self.success_rates.get(name, 0.8)
        success = random.random() < success_rate
        
        if success:
            self.success_rates[name] = min(1.0, success_rate + 0.01)
        else:
            self.success_rates[name] = max(0.1, success_rate - 0.05)
        
        return {
            "success": success,
            "steps_executed": proc["steps"],
            "execution_count": self.execution_counts[name],
        }

    def get_procedure(self, name: str) -> Optional[Dict]:
        return self.procedures.get(name)


# ── Self-Learning Integration ───────────────────────────────────────


class SelfLearningMemory(EnhancedMemorySystem):
    """Memory system with explicit self-learning capabilities"""
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.learning_rate = 0.1
        self.meta_learning_enabled = True
        self.strategy_performance: Dict[str, List[float]] = defaultdict(list)

    async def learn_from_outcome(
        self,
        action: str,
        context: Dict,
        outcome: str,
        success: bool,
        reward: float = 0.0,
    ):
        """Learn from action outcome"""
        # Store outcome memory
        trace = await self.encode(
            content=f"Action: {action} | Context: {json.dumps(context)} | Outcome: {outcome} | Success: {success}",
            memory_type=MemoryType.PROCEDURAL,
            importance=0.7 if success else 0.9,  # Failures are important
            emotional_valence=0.5 if success else -0.5,
            tags={"learning", "outcome", "success" if success else "failure"},
        )

        # Update strategy performance
        self.strategy_performance[action].append(1.0 if success else 0.0)
        
        # Keep only recent history
        if len(self.strategy_performance[action]) > 100:
            self.strategy_performance[action] = self.strategy_performance[action][-100:]

        # Extract pattern if repeated
        if len(self.strategy_performance[action]) >= 5:
            recent = self.strategy_performance[action][-5:]
            success_rate = sum(recent) / len(recent)
            
            # Create or update procedural memory
            if success_rate > 0.8:
                await self._reinforce_procedure(action, context)
            elif success_rate < 0.3:
                await self._mark_avoid(action, context)

    async def _reinforce_procedure(self, action: str, context: Dict):
        """Reinforce a successful procedure"""
        proc_trace = await self.encode(
            content=f"REINFORCED PROCEDURE: {action} in context {json.dumps(context)}",
            memory_type=MemoryType.PROCEDURAL,
            importance=0.9,
            tags={"reinforced", "procedure", "success"},
        )

    async def _mark_avoid(self, action: str, context: Dict):
        """Mark action as to be avoided in context"""
        avoid_trace = await self.encode(
            content=f"AVOID: {action} in context {json.dumps(context)} - low success rate",
            memory_type=MemoryType.PROCEDURAL,
            importance=0.8,
            emotional_valence=-0.7,
            tags={"avoid", "warning", "failure"},
        )

    def get_strategy_success_rate(self, action: str) -> float:
        history = self.strategy_performance.get(action, [])
        if not history:
            return 0.5
        return sum(history) / len(history)

    def get_best_strategy(self, actions: List[str]) -> str:
        """Select best action based on learned success rates"""
        if not actions:
            return random.choice(actions) if actions else ""
        return max(actions, key=self.get_strategy_success_rate)


# ── Convenience Functions ──────────────────────────────────────────


async def create_memory_system(
    storage_path: Optional[Path] = None,
    config: Optional[Dict] = None,
) -> EnhancedMemorySystem:
    """Create and initialize memory system"""
    system = EnhancedMemorySystem(storage_path=storage_path, config=config)
    await system.start_background_tasks()
    return system


async def create_self_learning_memory(*args, **kwargs) -> SelfLearningMemory:
    system = SelfLearningMemory(*args, **kwargs)
    await system.start_background_tasks()
    return system


def create_working_memory(capacity: int = 7) -> WorkingMemory:
    return WorkingMemory(capacity=capacity)


def create_semantic_memory() -> SemanticMemory:
    return SemanticMemory()


def create_procedural_memory() -> ProceduralMemory:
    return ProceduralMemory()


# autoMimpi + SelfLearn
from .automimpi import (
    AutoMimpi,
    SelfLearn,
    DreamReport,
    DreamSuggestion,
    LearningProfile,
    SuggestionType,
    SuggestionUrgency,
    create_automimpi,
    create_selflearn,
)


# Export
__all__ = [
    "MemoryType",
    "MemoryPhase",
    "MemoryTrace",
    "MemoryQuery",
    "ConsolidationResult",
    "EnhancedMemorySystem",
    "WorkingMemory",
    "SemanticMemory",
    "ProceduralMemory",
    "SelfLearningMemory",
    "create_memory_system",
    "create_self_learning_memory",
    "create_working_memory",
    "create_semantic_memory",
    "create_procedural_memory",
    # autoMimpi + SelfLearn
    "AutoMimpi",
    "SelfLearn",
    "DreamReport",
    "DreamSuggestion",
    "LearningProfile",
    "SuggestionType",
    "SuggestionUrgency",
    "create_automimpi",
    "create_selflearn",
]
