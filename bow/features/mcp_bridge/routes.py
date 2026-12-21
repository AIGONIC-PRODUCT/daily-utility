from typing import Any

from fastapi import APIRouter, Header, HTTPException, status

from features.auth import extract_bearer_token
from features.mcp_bridge.client import (
    MCPAuthError,
    MCPToolCallError,
    MCPUnavailableError,
    mcp_client,
)
from features.mcp_bridge.schemas import ToolCallRequest

router = APIRouter(prefix="/mcp", tags=["mcp"])


@router.get("/tools")
async def list_mcp_tools(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    token = extract_bearer_token(authorization)
    try:
        tools = await mcp_client.list_tools(token)
        return {"tools": tools}
    except MCPAuthError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    except MCPUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc


@router.post("/call")
async def invoke_mcp_tool(
    payload: ToolCallRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    token = extract_bearer_token(authorization)
    try:
        result = await mcp_client.call_tool(payload.tool_name, payload.arguments, token)
        return {"tool_name": payload.tool_name, "result": result}
    except MCPAuthError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    except MCPToolCallError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except MCPUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
