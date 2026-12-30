import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api import routes_learning, routes_personas, routes_sessions, routes_voices, ws_chat
from app.config import BASE_DIR, Settings
from app.providers.registry import ProviderRegistry
from app.store.db import SessionStore


class WebFiles(StaticFiles):
    """每次都向服务器确认是否有新版本，避免更新后浏览器混用新旧脚本。"""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings = Settings()
        app.state.settings = settings
        app.state.store = SessionStore(settings.db_path)
        app.state.registry = ProviderRegistry(settings)
        asyncio.create_task(asyncio.to_thread(app.state.registry.warmup))
        yield

    app = FastAPI(title="AI 语音聊天", lifespan=lifespan)
    app.include_router(routes_personas.router)
    app.include_router(routes_voices.router)
    app.include_router(routes_sessions.router)
    app.include_router(routes_learning.router)
    app.include_router(ws_chat.router)
    app.mount("/static", WebFiles(directory=BASE_DIR / "web"), name="static")

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(BASE_DIR / "web" / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/manifest.json", include_in_schema=False)
    async def manifest():
        return FileResponse(BASE_DIR / "web" / "manifest.json", media_type="application/manifest+json")

    @app.get("/sw.js", include_in_schema=False)
    async def service_worker():
        return FileResponse(BASE_DIR / "web" / "sw.js", media_type="application/javascript")

    @app.get("/certs/{name}.crt", include_in_schema=False)
    async def dev_cert(name: str):
        # 供 iPhone 下载安装自签名证书描述文件（HTTP 下载，仅限开发证书）
        path = BASE_DIR / "certs" / f"{name}.crt"
        if not path.exists():
            return FileResponse(BASE_DIR / "web" / "index.html", status_code=404)
        return FileResponse(path, media_type="application/x-x509-ca-cert", filename=f"{name}.crt")

    @app.get("/api/health")
    async def health():
        settings = app.state.settings
        return {
            "stt": settings.stt_provider,
            "llm_model": settings.llm_model,
            "llm_key_set": bool(settings.llm_api_key),
            "tts": settings.tts_provider,
            "denoise": settings.denoise_provider,
            "denoise_model_ready": Path(settings.denoise_model_path).exists(),
        }

    return app


app = create_app()

if __name__ == "__main__":
    settings = Settings()
    uvicorn.run("app.main:app", host=settings.host, port=settings.port)
