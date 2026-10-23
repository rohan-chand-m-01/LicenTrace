import os
import logging
from groq import Groq

from services.api.config import settings

logger = logging.getLogger("groq_client")

SYSTEM_PROMPT = (
    "You are a compliance expert for Indian SMBs. Always cite which regulation you are referencing. "
    "Never make up due dates or rates — use only the provided context. If uncertain, say so explicitly."
)

class GroqComplianceClient:
    def __init__(self) -> None:
        self.client = Groq(api_key=settings.groq_api_key)
        self.model = settings.groq_model or "openai/gpt-oss-120b"

    def _resolve_available_model(self) -> str:
        try:
            available_models = [m.id for m in self.client.models.list().data]
            priority_list = [
                self.model,
                "openai/gpt-oss-120b",
                "openai/gpt-oss-20b",
                "qwen/qwen3.8-27b",
                "llama-3.3-70b-versatile",
                "llama-3.1-70b-versatile",
                "llama-3.1-8b-instant",
            ]
            for p in priority_list:
                if p in available_models:
                    logger.info("Resolved active Groq model: %s", p)
                    self.model = p
                    return p
            # Filter non-audio/guard models
            chat_candidates = [m for m in available_models if "whisper" not in m and "guard" not in m]
            if chat_candidates:
                self.model = chat_candidates[0]
                return self.model
        except Exception as e:
            logger.warning("Could not query Groq models list: %s", str(e))
        return self.model

    def _create_completion(self, messages: list[dict], temperature: float = 0.1, max_tokens: int = 1024):
        try:
            return self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except Exception as e:
            err_str = str(e).lower()
            if "model" in err_str and ("not found" in err_str or "does not exist" in err_str or "404" in err_str):
                logger.warning("Model '%s' not accessible (%s). Auto-resolving available model...", self.model, e)
                fallback_model = self._resolve_available_model()
                return self.client.chat.completions.create(
                    model=fallback_model,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
            raise

    def generate_compliance_response(self, system_prompt: str, user_query: str, context: str) -> dict:
        prompt = f"Context:\n{context}\n\nUser Query:\n{user_query}"
        
        response = self._create_completion(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt}
            ],
            temperature=0.1,
            max_tokens=1024,
        )
        
        text = response.choices[0].message.content
        tokens = response.usage.total_tokens if response.usage else len(prompt.split()) + len(text.split())
        return {"response": text, "model_used": self.model, "tokens_used": tokens}

    def generate_plain_language_card(self, regulation_changes: list, business_profile: dict) -> str:
        business_name = business_profile.get("name", "the business")
        change_text = "; ".join([str(c) for c in regulation_changes])
        prompt = f"Create a concise plain-language compliance card for {business_name}. Changes: {change_text}"
        
        response = self._create_completion(
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt}
            ],
            temperature=0.1,
            max_tokens=1024,
        )
        return response.choices[0].message.content

    def generate_audit_packet_summary(self, audit_entries: list) -> str:
        prompt = f"Summarize these audit entries for an auditor:\n{audit_entries[:30]}"
        
        response = self._create_completion(
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt}
            ],
            temperature=0.1,
            max_tokens=1024,
        )
        return response.choices[0].message.content
