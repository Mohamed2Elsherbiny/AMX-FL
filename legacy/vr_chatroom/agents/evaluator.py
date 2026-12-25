"""
Pedagogical Evaluator Agent — 5-criteria assessment + participation equity.
"""
import os
import json
import math
from typing import Any, Dict, List

import httpx

from .base_agent import RAIOSAgent


def shannon_entropy(weights: List[float]) -> float:
    """Normalized Shannon entropy of a participation distribution.

    Works on any non-negative weight vector: pass turn counts for turn-based
    equity, or token counts for the token-weighted metric (Eq. 2 in the paper).
    """
    total = sum(weights)
    if total == 0:
        return 0.0
    h = 0.0
    for w in weights:
        if w > 0:
            p = w / total
            h -= p * math.log2(p)
    return h / math.log2(max(1, len(weights))) if len(weights) > 1 else 1.0


def token_weighted_entropy(transcript: List[Dict[str, Any]], participants=None) -> float:
    """Normalized entropy weighted by token (word) volume per participant.

    This is the primary equity metric: p_i = w_i / sum_j w_j, where w_i is the
    total token count contributed by participant i. Captures participation depth
    rather than mere turn-taking.
    """
    tokens: Dict[str, int] = {}
    for m in transcript:
        name = m["name"]
        if participants is not None and name not in participants:
            continue
        tokens[name] = tokens.get(name, 0) + len(str(m.get("text", "")).split())
    return shannon_entropy(list(tokens.values()))


class PedagogicalEvaluator(RAIOSAgent):
    agent_id = "pedagogical_evaluator"

    def __init__(self, kernel):
        super().__init__(kernel)
        self.api_key = os.getenv("GROQ_API_KEY")
        self.api_url = "https://api.groq.com/openai/v1/chat/completions"
        self.model = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")

    async def run(self, transcript: List[Dict[str, Any]] = None, **kwargs) -> Dict[str, Any]:
        """RAIOS lifecycle entry point — delegates to the pedagogical evaluation."""
        if transcript is None:
            transcript = []
        return await self.evaluate(transcript)

    async def evaluate(self, transcript: List[Dict[str, Any]]) -> Dict[str, Any]:
        # Participation equity (token-weighted, primary; turn-based, reference)
        turn_counts: Dict[str, int] = {}
        for m in transcript:
            turn_counts[m["name"]] = turn_counts.get(m["name"], 0) + 1
        turn_entropy = shannon_entropy(list(turn_counts.values()))
        token_entropy = token_weighted_entropy(transcript)

        transcript_text = "\n".join(f"{m['name']}: {m['text']}" for m in transcript[-12:])
        feedback = await self._llm_evaluate(transcript_text)
        feedback["participation_equity"] = round(token_entropy, 3)          # primary
        feedback["participation_equity_turns"] = round(turn_entropy, 3)     # reference

        self.kernel.append_decision({
            "author": self.agent_id,
            "category": "Evaluation",
            "decision": json.dumps(feedback),
            "rationale": "5-criteria pedagogical assessment + equity entropy",
            "confidence": 75,
            "validation_status": "Validated",
        })
        return feedback

    async def _llm_evaluate(self, transcript_text: str) -> Dict[str, Any]:
        if not self.api_key:
            return {
                "engagement": 3, "reflection": 3, "application": 3,
                "scaffolding": 3, "collaboration": 3,
                "summary": "Fallback evaluation (no API key).",
            }
        prompt = (
            "Rate on 1-5: engagement, reflection, application, scaffolding, "
            "collaboration. Return JSON with those keys plus summary. "
            "Transcript:\n" + transcript_text
        )
        try:
            headers = {"Authorization": f"Bearer {self.api_key}",
                       "Content-Type": "application/json"}
            payload = {"model": self.model,
                       "messages": [{"role": "user", "content": prompt}],
                       "temperature": 0.2}
            async with httpx.AsyncClient() as client:
                resp = await client.post(self.api_url, headers=headers,
                                         json=payload, timeout=30.0)
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
                return json.loads(content)
        except Exception:
            return {
                "engagement": 3, "reflection": 3, "application": 3,
                "scaffolding": 3, "collaboration": 3,
                "summary": "Evaluation fallback due to API error.",
            }
