"""Where research agents get their answers from.

ClaudeWebProvider = Claude + Anthropic's server-side web search tool. Claude runs the
searches itself; we send one request and get back text plus citations (source URLs).

Swap in your own provider (another search agent, a local model, a scraper) by writing
a class with the same `ask` method and passing it to the orchestrator.
"""
from __future__ import annotations

from typing import Protocol

import anthropic

from .. import config


class ResearchProvider(Protocol):
    async def ask(self, prompt: str, system: str | None = None, web: bool = True) -> tuple[str, list[dict]]:
        """Return (reply text, citations [{url, title}])."""
        ...


class ResearchUnavailable(RuntimeError):
    pass


class ClaudeWebProvider:
    def __init__(self, model: str = config.RESEARCH_MODEL, effort: str = config.RESEARCH_EFFORT):
        self.client = anthropic.AsyncAnthropic()  # credentials: ANTHROPIC_API_KEY or `ant auth login`
        self.model = model
        self.effort = effort

    async def ask(self, prompt: str, system: str | None = None, web: bool = True) -> tuple[str, list[dict]]:
        tools = [{"type": "web_search_20260318", "name": "web_search",
                  "max_uses": config.RESEARCH_MAX_SEARCHES}] if web else []
        messages = [{"role": "user", "content": prompt}]
        kwargs = dict(model=self.model, max_tokens=16000, messages=messages,
                      output_config={"effort": self.effort},
                      # If a safety classifier declines, the API retries on a fallback model.
                      betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        if system:
            kwargs["system"] = system
        if tools:
            kwargs["tools"] = tools
        try:
            response = await self.client.beta.messages.create(**kwargs)
            # Server-side search loops can pause; resume by sending the response back unchanged.
            container = None
            for _ in range(5):
                if response.stop_reason != "pause_turn":
                    break
                messages.append({"role": "assistant", "content": response.content})
                if getattr(response, "container", None):
                    container = response.container.id
                if container:
                    kwargs["container"] = container
                response = await self.client.beta.messages.create(**kwargs)
        except anthropic.AuthenticationError as e:
            raise ResearchUnavailable("Claude credentials are missing or invalid. Run `ant auth login` "
                                      "or set ANTHROPIC_API_KEY.") from e
        except TypeError as e:  # raised when no credentials can be resolved at all
            raise ResearchUnavailable(f"No Claude credentials found ({e}). Run `ant auth login` "
                                      "or set ANTHROPIC_API_KEY.") from e
        if response.stop_reason == "refusal":
            return "", []
        text, cites = [], []
        for block in response.content:
            if block.type == "text":
                text.append(block.text)
                for c in getattr(block, "citations", None) or []:
                    url = getattr(c, "url", None)
                    if url:
                        cites.append({"url": url, "title": getattr(c, "title", None)})
        return "\n".join(text), cites
