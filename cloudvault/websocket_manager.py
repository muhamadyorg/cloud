import asyncio
import json
from typing import Dict, List
from fastapi import WebSocket


class ConnectionManager:
    def __init__(self):
        self.active_connections: Dict[str, WebSocket] = {}

    async def connect(self, websocket: WebSocket, session_id: str):
        await websocket.accept()
        self.active_connections[session_id] = websocket

    def disconnect(self, session_id: str):
        self.active_connections.pop(session_id, None)

    async def send_to_session(self, session_id: str, data: dict):
        ws = self.active_connections.get(session_id)
        if ws:
            try:
                await ws.send_text(json.dumps(data))
            except Exception:
                self.disconnect(session_id)

    async def broadcast(self, data: dict):
        disconnected = []
        for sid, ws in list(self.active_connections.items()):
            try:
                await ws.send_text(json.dumps(data))
            except Exception:
                disconnected.append(sid)
        for sid in disconnected:
            self.disconnect(sid)

    async def broadcast_to_user(self, user_id: int, data: dict):
        from auth import get_active_sessions
        sessions = await get_active_sessions()
        user_session_ids = [s["id"] for s in sessions if s["user_id"] == user_id]
        for sid in user_session_ids:
            await self.send_to_session(sid, data)

    def get_connected_count(self) -> int:
        return len(self.active_connections)


manager = ConnectionManager()
