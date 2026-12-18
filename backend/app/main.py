from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.competition_routes import comp_router
from app.api.routes import router
from app.websocket.comp_ws import comp_ws_router
from app.websocket.sim_ws import ws_router

app = FastAPI(title="Micromouse Lab API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
app.include_router(comp_router)
app.include_router(ws_router)
app.include_router(comp_ws_router)
