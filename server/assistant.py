"""Local-first conversation, research, and explicit AI handoff for Safora."""
import json
import re

PROVIDERS = {
    "ChatGPT": "https://chatgpt.com/",
    "Claude": "https://claude.ai/new",
    "Gemini": "https://gemini.google.com/app",
    "Perplexity": "https://www.perplexity.ai/",
    "Alexa": "https://alexa.amazon.com/",
}

EFFORT = {
    "low": "Be concise. Give a short answer and one review pass.",
    "standard": "Give a useful answer with practical steps and review it once.",
    "high": "Consider alternatives, check assumptions, and explain important tradeoffs.",
    "extra": "Use a thorough multi-pass review, identify risks and edge cases, and state uncertainty.",
}

CHAT_SYSTEM = """You are Safora AI, a friendly local-first assistant for building apps and games.
Respond directly to the user. Never claim to have edited files, run tests, searched the web,
or contacted another AI unless the supplied context proves that happened. If information is
missing or uncertain, state that plainly and identify what would resolve it. In Ask mode,
answer questions only. In Plan mode, provide a practical plan only; do not make project changes.
In Build mode, discuss implementation and testing, but do not claim changes were made.
Return one JSON object: {\"answer\": string, \"uncertain\": boolean, \"search_query\": string,
\"clarifying_questions\": [string], \"handoff_prompt\": string}."""


def _json_reply(value):
    if isinstance(value, dict):
        return value
    text = value or ""
    try:
        return json.loads(text)
    except (TypeError, json.JSONDecodeError):
        match = re.search(r"\{.*\}", text, re.S)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                pass
        return {"answer": text or "I couldn't get a usable response from the local model.",
                "uncertain": True, "search_query": "", "clarifying_questions": [],
                "handoff_prompt": ""}


class Assistant:
    """Uses Safora's configured Ollama model and optional free web search."""
    def __init__(self, brain, tools):
        self.brain = brain
        self.tools = tools

    def respond(self, message, mode="ask", effort="standard", history=None, research=True):
        mode = mode if mode in ("ask", "plan", "build") else "ask"
        effort = effort if effort in EFFORT else "standard"
        message = (message or "").strip()
        if not message:
            return {"answer": "Tell me what you're thinking about, and I'll help.", "sources": [],
                    "handoffs": [], "clarifying_questions": []}

        safe_history = []
        for item in (history or [])[-10:]:
            if isinstance(item, dict) and item.get("role") in ("user", "assistant"):
                safe_history.append({"role": item["role"], "content": str(item.get("content", ""))[:4000]})
        user_text = f"MODE: {mode.upper()}\nEFFORT: {effort.upper()} — {EFFORT[effort]}\n\nUSER: {message}"
        result = _json_reply(self.brain._chat(self.brain.model, [
            {"role": "system", "content": CHAT_SYSTEM}, *safe_history,
            {"role": "user", "content": user_text},
        ]))
        sources = []

        query = str(result.get("search_query") or "").strip()
        if research and result.get("uncertain") and query:
            try:
                found = self.tools.web_search(query)
                sources = found.get("results", [])[:5]
                if sources:
                    research_context = "\n".join(
                        f"- {s.get('title', '')} — {s.get('snippet', '')} ({s.get('url', '')})"
                        for s in sources)
                    result = _json_reply(self.brain._chat(self.brain.model, [
                        {"role": "system", "content": CHAT_SYSTEM +
                         "\nTreat search snippets as leads, not unquestionable facts. Cite supplied URLs and say if evidence is still insufficient."},
                        {"role": "user", "content": user_text + "\n\nWEB RESEARCH:\n" + research_context},
                    ]))
            except Exception as exc:
                result["answer"] = str(result.get("answer", "")) + (
                    "\n\nFree web search was unavailable: " + str(exc)[:240])

        answer = str(result.get("answer") or "I don't have a confident answer yet.")
        uncertain = bool(result.get("uncertain"))
        handoffs = []
        if uncertain:
            prompt = str(result.get("handoff_prompt") or "").strip() or (
                "Help Safora AI answer this question accurately. Explain assumptions and cite sources.\n\n" + message)
            handoffs = [{"name": name, "url": url, "prompt": prompt}
                        for name, url in PROVIDERS.items()]
            answer += ("\n\nI'm still not confident. You can ask another assistant using a handoff option; "
                       "Safora does not send your data automatically. Paste its response here and I'll help evaluate it.")

        questions = result.get("clarifying_questions", [])
        if not isinstance(questions, list):
            questions = []
        return {"answer": answer, "sources": sources, "handoffs": handoffs,
                "clarifying_questions": [str(q) for q in questions[:4]],
                "uncertain": uncertain, "mode": mode, "effort": effort}
