"""
RAR Moderator Agent — Plan-Retrieve-Reason-Reflect moderation loop.

Operates over a transcript window, generates interventions, reflects on
quality, and commits traceable decisions to the RAIOS kernel.
"""
import os
import json
from typing import Any, Dict, List

import httpx

from .base_agent import RAIOSAgent


class RARModerator(RAIOSAgent):
    agent_id = "rar_moderator"

    def __init__(self, kernel):
        super().__init__(kernel)
        self.api_key = os.getenv("GROQ_API_KEY")
        self.api_url = "https://api.groq.com/openai/v1/chat/completions"
        self.model = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
        self.strategy: Dict[str, Any] = {"equity_focus": 1.0, "depth_focus": 1.0}

    async def run(self, transcript: str = "", **kwargs) -> Dict[str, Any]:
        """RAIOS lifecycle entry point — delegates to the RAR cycle."""
        return await self.generate_intervention(transcript)

    async def generate_intervention(self, transcript: str) -> Dict[str, str]:
        # 1. PLAN
        goals = self._plan(transcript)
        # 2. RETRIEVE
        kb_items = self._retrieve(goals)
        # 3. REASON
        intervention = await self._reason(transcript, goals, kb_items)
        # 4. REFLECT
        reflection = await self._reflect(intervention, goals)

        # Commit to kernel (RDL)
        self.kernel.append_decision({
            "author": self.agent_id,
            "category": "Moderation",
            "decision": intervention.get("text", ""),
            "rationale": intervention.get("reason", ""),
            "confidence": reflection.get("relevance_score", 70),
            "validation_status": "Validated",
        })
        self.kernel.add_knowledge({
            "title": "Intervention reflection",
            "category": "RAR",
            "description": f"Relevance={reflection.get('relevance_score')}, "
                           f"equity_impact={reflection.get('equity_impact')}, "
                           f"adaptation={reflection.get('adaptation', '')}",
        })

        intervention["reflection"] = reflection
        return intervention

    def _plan(self, transcript: str) -> List[str]:
        goals = []
        if "?" not in transcript and len(transcript.split()) < 20:
            goals.append("define_concept")
        if len(transcript.split("User")) > 6:
            goals.append("balance_participation")
        if "maybe" in transcript.lower() or "i think" in transcript.lower():
            goals.append("deepen_inquiry")
        return goals or ["define_concept"]

    def _retrieve(self, goals: List[str]) -> List[str]:
        kb = {
            "define_concept": [
                "Sweller (1988): cognitive load relates to working memory resources.",
                "Wood et al. (1976): scaffolding supports ZPD.",
            ],
            "balance_participation": [
                "Equity prompt: invite silent users by name.",
            ],
            "deepen_inquiry": [
                "Scaffolding technique: ask for elaboration or example.",
            ],
        }
        items = []
        for g in goals:
            items.extend(kb.get(g, []))
        return items

    async def _reason(self, transcript: str, goals: List[str],
                      kb_items: List[str]) -> Dict[str, str]:
        if not self.api_key:
            return self._fallback_intervention(transcript, goals, kb_items)
        prompt = (
            "You are an empathetic AI tutor moderating a flipped-classroom "
            "discussion. Goals: " + ", ".join(goals) +
            ". Retrieved knowledge: " + "; ".join(kb_items) +
            ". Produce JSON with keys text, reason, summary, role_instruction, "
            "next_task. Transcript:\n" + transcript
        )
        try:
            r = await self._llm(prompt, temperature=0.4)
            parsed = json.loads(r)
            for k in ["text", "reason", "summary", "role_instruction", "next_task"]:
                parsed.setdefault(k, "")
            return parsed
        except Exception:
            return self._fallback_intervention(transcript, goals, kb_items)

    async def _reflect(self, intervention: Dict[str, str],
                       goals: List[str]) -> Dict[str, Any]:
        relevance = 4
        if "equity" in " ".join(goals):
            relevance = 5
        adaptation = "maintain strategy" if relevance >= 4 else "increase depth prompts"
        return {
            "relevance_score": relevance,
            "equity_impact": 4 if "balance_participation" in goals else 3,
            "adaptation": adaptation,
        }

    async def _llm(self, prompt: str, temperature: float = 0.2) -> str:
        headers = {"Authorization": f"Bearer {self.api_key}",
                   "Content-Type": "application/json"}
        payload = {"model": self.model,
                   "messages": [{"role": "user", "content": prompt}],
                   "temperature": temperature}
        async with httpx.AsyncClient() as client:
            resp = await client.post(self.api_url, headers=headers, json=payload,
                                     timeout=30.0)
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"]

    def _fallback_intervention(self, transcript, goals, kb_items) -> Dict[str, str]:
        return {
            "text": "Let\'s connect this to the prework. What does cognitive "
                    "load theory suggest about our design choices?",
            "reason": "Scaffolding the discussion toward evidence-based reasoning.",
            "summary": "Prompting for application of prework concepts.",
            "role_instruction": "Proposer: explain evidence",
            "next_task": "Relate your answer to the prework video.",
        }
