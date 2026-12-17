from functools import lru_cache

from fastapi import Depends, Header

from features.agent.context import AgentUserContext, build_agent_context
from features.agent.service import AgentService
from features.auth import extract_bearer_token


@lru_cache
def get_agent_service() -> AgentService:
    """FastAPI dependency managing the singleton LangGraph/Gemini AgentService."""
    return AgentService()


def get_authenticated_token(authorization: str | None = Header(default=None)) -> str:
    """FastAPI dependency extracting the authenticated user's Bearer JWT."""
    return extract_bearer_token(authorization)


async def get_agent_context(
    token: str = Depends(get_authenticated_token),
) -> AgentUserContext:
    """FastAPI dependency loading verified user and domain context for the agent."""
    return await build_agent_context(token)
