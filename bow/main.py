from contextlib import asynccontextmanager

from fastapi import FastAPI
import logfire
import uvicorn

from config import init_config, settings
from features.agent import agent_router, get_agent_service
from features.auth import GatewayAuthASGIMiddleware
from features.health import health_router
from features.mcp_bridge import mcp_bridge_router, mcp_client


@asynccontextmanager
async def lifespan(_app: FastAPI):
    agent_svc = _app.dependency_overrides.get(get_agent_service, get_agent_service)()
    await agent_svc.startup()
    mcp_status = await mcp_client.check_health()
    if not mcp_status.get("reachable"):
        logfire.warn(
            "bow.startup.mcp_unavailable",
            mcp_server_url=settings.mcp_server_url,
            error=mcp_status.get("error"),
        )
    else:
        logfire.info(
            "bow.startup.mcp_connected",
            mcp_server_url=settings.mcp_server_url,
            latency_ms=mcp_status.get("latency_ms"),
        )
    try:
        yield
    finally:
        await agent_svc.shutdown()
        await mcp_client.aclose()
        logfire.info("bow.shutdown.completed", service=settings.logfire_service_name)


app = FastAPI(title="BOW Agent Service", version=settings.logfire_service_version, lifespan=lifespan)
init_config(app=app)
app.add_middleware(GatewayAuthASGIMiddleware, exempt_paths={"/health"})
app.include_router(health_router)
app.include_router(mcp_bridge_router)
app.include_router(agent_router)


def main() -> None:
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="info")


if __name__ == "__main__":
    main()
