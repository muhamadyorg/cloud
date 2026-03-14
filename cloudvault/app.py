import os
import sys
import json
import asyncio
import aiofiles
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional, List

from fastapi import (
    FastAPI, Request, Response, WebSocket, WebSocketDisconnect,
    HTTPException, UploadFile, File, Form, Depends, Cookie
)
from fastapi.responses import (
    HTMLResponse, JSONResponse, RedirectResponse, FileResponse, StreamingResponse
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import auth as auth_module
import files as files_module
from database import init_db, get_pool
from websocket_manager import manager
from upload_queue import upload_queue, UploadTask

BASE_DIR = Path(__file__).parent
UPLOAD_DIR = os.environ.get("UPLOAD_DIR", str(BASE_DIR / "uploads"))
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = FastAPI(title="CloudVault")

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")

templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


async def get_current_user(request: Request) -> Optional[dict]:
    session_id = request.cookies.get("cv_session")
    if not session_id:
        return None
    session = await auth_module.get_session(session_id)
    if not session:
        return None
    if not session.get("is_active"):
        return None
    ok = await auth_module.check_user_time_access(session)
    if not ok:
        await auth_module.invalidate_session(session_id)
        return None
    await auth_module.update_session_activity(session_id)
    # Attach session_id for timer use
    session["session_id"] = session_id
    return session


@app.middleware("http")
async def attach_user(request: Request, call_next):
    user = await get_current_user(request)
    request.state.user = user
    response = await call_next(request)
    return response


@app.on_event("startup")
async def startup():
    await init_db()
    await upload_queue.start()

    async def broadcast_cb(event: dict):
        await manager.broadcast(event)

    upload_queue.add_callback(broadcast_cb)

    # Background task: check session expiry and broadcast timers
    asyncio.create_task(session_timer_task())


@app.on_event("shutdown")
async def shutdown():
    from database import close_pool
    await close_pool()


async def session_timer_task():
    """Periodically check session expiry and send timer updates."""
    while True:
        try:
            sessions = await auth_module.get_active_sessions()
            for s in sessions:
                sec = await auth_module.get_session_seconds_left(s)
                if sec is not None:
                    if sec <= 0:
                        await auth_module.invalidate_session(s["id"])
                        await manager.send_to_session(s["id"], {"type": "session_expired"})
                    else:
                        await manager.send_to_session(s["id"], {
                            "type": "session_timer",
                            "seconds_left": sec
                        })
        except Exception:
            pass
        await asyncio.sleep(10)


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    user = request.state.user
    if not user:
        return RedirectResponse("/login")
    return RedirectResponse("/files")


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if request.state.user:
        return RedirectResponse("/files")
    return templates.TemplateResponse("login.html", {"request": request})


@app.post("/login")
async def login_post(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    fingerprint: str = Form(default=""),
):
    user = await auth_module.authenticate_user(username, password)
    if not user:
        return templates.TemplateResponse("login.html", {
            "request": request, "error": "Noto'g'ri foydalanuvchi nomi yoki parol"
        })

    ok = await auth_module.check_user_time_access(user)
    if not ok:
        return templates.TemplateResponse("login.html", {
            "request": request,
            "error": "Bu vaqtda kirish ruxsat etilmagan. Ruxsat vaqtida urinib ko'ring."
        })

    if user["role"] != "admin":
        count = await auth_module.get_user_active_session_count(user["id"])
        if count > 0:
            return templates.TemplateResponse("login.html", {
                "request": request,
                "error": "Siz allaqachon boshqa qurilmada tizimga kirdingiz. Admin yordamida seansni tugatib qaytadan kiring."
            })

    ip = request.client.host if request.client else "unknown"
    ua = request.headers.get("user-agent", "")
    duration = user.get("session_duration_minutes")
    session_id = await auth_module.create_session(user["id"], fingerprint, ip, ua, duration)

    await manager.broadcast({
        "type": "session_update",
        "sessions": await auth_module.get_active_sessions()
    })

    resp = RedirectResponse("/files", status_code=303)
    resp.set_cookie("cv_session", session_id, httponly=True, samesite="lax", max_age=86400 * 7)
    return resp


@app.get("/logout")
async def logout(request: Request):
    session_id = request.cookies.get("cv_session")
    if session_id:
        await auth_module.invalidate_session(session_id)
        await manager.broadcast({
            "type": "session_update",
            "sessions": await auth_module.get_active_sessions()
        })
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie("cv_session")
    return resp


@app.get("/files", response_class=HTMLResponse)
async def files_page(request: Request, path: str = "/"):
    user = request.state.user
    if not user:
        return RedirectResponse("/login")
    is_admin = user.get("role") == "admin"
    file_list = await files_module.list_files(user["user_id"], path, is_admin)
    disk_free = files_module.get_disk_free(UPLOAD_DIR)
    disk_total = files_module.get_disk_total(UPLOAD_DIR)
    disk_used = files_module.get_disk_used(UPLOAD_DIR)
    return templates.TemplateResponse("files.html", {
        "request": request,
        "user": user,
        "files": file_list,
        "current_path": path,
        "disk_free": files_module.human_size(disk_free),
        "disk_used": files_module.human_size(disk_used),
        "disk_total": files_module.human_size(disk_total),
        "disk_percent": round(disk_used / disk_total * 100) if disk_total > 0 else 0,
        "is_admin": is_admin,
    })


@app.post("/api/upload")
async def upload_files_api(
    request: Request,
    path: str = Form(default="/"),
    files: List[UploadFile] = File(...),
):
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")

    tasks = []
    for f in files:
        data = await f.read()
        tasks.append(UploadTask(
            filename=f.filename or "unnamed",
            data=data,
            user_id=user["user_id"],
            parent_path=path,
            size=len(data),
        ))

    await upload_queue.enqueue(tasks)
    return JSONResponse({"status": "queued", "count": len(tasks)})


@app.post("/api/create-folder")
async def create_folder(
    request: Request,
    name: str = Form(...),
    path: str = Form(default="/"),
):
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = await files_module.create_folder(user["user_id"], name, path)
    await manager.broadcast({"type": "file_created", "file": {"name": result["name"], "is_folder": True}})
    return JSONResponse({"status": "ok", "folder": result["name"]})


@app.post("/api/create-file")
async def create_file(
    request: Request,
    name: str = Form(...),
    path: str = Form(default="/"),
):
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    result = await files_module.create_text_file(user["user_id"], name, path)
    await manager.broadcast({"type": "file_created", "file": {"name": result["name"]}})
    return JSONResponse({"status": "ok", "file_id": result["id"], "name": result["name"]})


@app.delete("/api/file/{file_id}")
async def delete_file(file_id: int, request: Request):
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    is_admin = user.get("role") == "admin"
    ok = await files_module.delete_file(file_id, user["user_id"], is_admin)
    if not ok:
        raise HTTPException(status_code=404, detail="File not found")
    await manager.broadcast({"type": "file_deleted", "file_id": file_id})
    return JSONResponse({"status": "ok"})


@app.post("/api/file/{file_id}/rename")
async def rename_file(file_id: int, request: Request, new_name: str = Form(...)):
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    is_admin = user.get("role") == "admin"
    result = await files_module.rename_file(file_id, new_name, user["user_id"], is_admin)
    if not result:
        raise HTTPException(status_code=404, detail="File not found")
    await manager.broadcast({"type": "file_renamed", "file_id": file_id, "new_name": new_name})
    return JSONResponse({"status": "ok", "new_name": result["name"]})


@app.post("/api/file/{file_id}/toggle-private")
async def toggle_private(file_id: int, request: Request):
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    is_admin = user.get("role") == "admin"
    result = await files_module.toggle_private(file_id, user["user_id"], is_admin)
    if not result:
        raise HTTPException(status_code=404, detail="File not found")
    await manager.broadcast({"type": "file_updated", "file_id": file_id, "is_private": result["is_private"]})
    return JSONResponse({"status": "ok", "is_private": result["is_private"]})


@app.post("/api/file/{file_id}/share")
async def share_file(file_id: int, request: Request):
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    is_admin = user.get("role") == "admin"
    token = await files_module.generate_share_link(file_id, user["user_id"], is_admin)
    if not token:
        raise HTTPException(status_code=404, detail="File not found")
    return JSONResponse({"status": "ok", "token": token})


@app.get("/share/{token}")
async def share_redirect(token: str):
    file = await files_module.get_file_by_share_token(token)
    if not file:
        raise HTTPException(status_code=404, detail="Link not found or expired")
    if file["is_private"]:
        raise HTTPException(status_code=403, detail="This file is private")
    abs_path = files_module.safe_join(UPLOAD_DIR, file["path"].lstrip("/"))
    return FileResponse(abs_path, filename=file["name"], media_type=file["mime_type"])


@app.get("/api/file/{file_id}/content")
async def get_file_content(file_id: int, request: Request):
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    content = await files_module.read_file_content(file_id)
    if content is None:
        raise HTTPException(status_code=404, detail="File not found")
    return JSONResponse({"content": content})


@app.post("/api/file/{file_id}/content")
async def save_file_content(file_id: int, request: Request):
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    body = await request.json()
    content = body.get("content", "")
    is_admin = user.get("role") == "admin"
    ok = await files_module.write_file_content(file_id, content, user["user_id"], is_admin)
    if not ok:
        raise HTTPException(status_code=404, detail="File not found or no permission")
    await manager.broadcast({"type": "file_updated", "file_id": file_id})
    return JSONResponse({"status": "ok"})


@app.get("/api/file/{file_id}/download")
async def download_file(file_id: int, request: Request):
    user = request.state.user
    row = await files_module.get_file_by_id(file_id)
    if not row:
        raise HTTPException(status_code=404, detail="File not found")
    if row["is_private"] and (not user or (user["user_id"] != row["user_id"] and user.get("role") != "admin")):
        raise HTTPException(status_code=403, detail="Access denied")
    abs_path = files_module.safe_join(UPLOAD_DIR, row["path"].lstrip("/"))
    if not os.path.exists(abs_path):
        raise HTTPException(status_code=404, detail="File not found on disk")

    async def file_iterator():
        chunk = 1024 * 1024
        async with aiofiles.open(abs_path, "rb") as f:
            while True:
                data = await f.read(chunk)
                if not data:
                    break
                yield data

    return StreamingResponse(
        file_iterator(),
        media_type=row["mime_type"],
        headers={"Content-Disposition": f'attachment; filename="{row["name"]}"'}
    )


@app.get("/api/file/{file_id}/preview")
async def preview_file(file_id: int, request: Request):
    user = request.state.user
    row = await files_module.get_file_by_id(file_id)
    if not row:
        raise HTTPException(status_code=404, detail="File not found")
    if row["is_private"] and (not user or (user["user_id"] != row["user_id"] and user.get("role") != "admin")):
        raise HTTPException(status_code=403, detail="Access denied")
    abs_path = files_module.safe_join(UPLOAD_DIR, row["path"].lstrip("/"))
    if not os.path.exists(abs_path):
        raise HTTPException(status_code=404, detail="File not on disk")
    return FileResponse(abs_path, media_type=row["mime_type"])


@app.get("/api/disk")
async def disk_info(request: Request):
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401)
    free = files_module.get_disk_free(UPLOAD_DIR)
    total = files_module.get_disk_total(UPLOAD_DIR)
    used = files_module.get_disk_used(UPLOAD_DIR)
    return JSONResponse({
        "free": free,
        "total": total,
        "used": used,
        "free_human": files_module.human_size(free),
        "total_human": files_module.human_size(total),
        "used_human": files_module.human_size(used),
        "percent": round(used / total * 100) if total > 0 else 0,
    })


@app.get("/api/files")
async def api_list_files(request: Request, path: str = "/"):
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401)
    is_admin = user.get("role") == "admin"
    file_list = await files_module.list_files(user["user_id"], path, is_admin)
    return JSONResponse(file_list)


@app.get("/api/folders")
async def api_list_folders(request: Request, path: str = "/"):
    user = request.state.user
    if not user:
        raise HTTPException(status_code=401)
    is_admin = user.get("role") == "admin"
    folders = await files_module.list_folders(user["user_id"], path, is_admin)
    return JSONResponse(folders)


@app.get("/api/sessions")
async def list_sessions(request: Request):
    user = request.state.user
    if not user or user.get("role") != "admin":
        raise HTTPException(status_code=403)
    sessions = await auth_module.get_active_sessions()
    result = []
    for s in sessions:
        d = dict(s)
        d["created_at"] = d["created_at"].isoformat() if hasattr(d["created_at"], "isoformat") else str(d["created_at"])
        d["last_active"] = d["last_active"].isoformat() if hasattr(d["last_active"], "isoformat") else str(d["last_active"])
        if d.get("expires_at"):
            d["expires_at"] = d["expires_at"].isoformat()
        result.append(d)
    return JSONResponse(result)


@app.delete("/api/sessions/{session_id}")
async def kick_session(session_id: str, request: Request):
    user = request.state.user
    if not user or user.get("role") != "admin":
        raise HTTPException(status_code=403)
    await auth_module.invalidate_session(session_id)
    await manager.send_to_session(session_id, {"type": "kicked"})
    await manager.broadcast({
        "type": "session_update",
        "sessions": await auth_module.get_active_sessions()
    })
    return JSONResponse({"status": "ok"})


@app.get("/admin", response_class=HTMLResponse)
async def admin_page(request: Request):
    user = request.state.user
    if not user or user.get("role") != "admin":
        return RedirectResponse("/login")
    users = await files_module.get_all_users()
    sessions = await auth_module.get_active_sessions()
    sessions_serialized = []
    for s in sessions:
        d = dict(s)
        d["created_at"] = d["created_at"].isoformat() if hasattr(d["created_at"], "isoformat") else str(d["created_at"])
        d["last_active"] = d["last_active"].isoformat() if hasattr(d["last_active"], "isoformat") else str(d["last_active"])
        if d.get("expires_at"):
            d["expires_at"] = d["expires_at"].isoformat()
        sessions_serialized.append(d)
    return templates.TemplateResponse("admin.html", {
        "request": request,
        "user": user,
        "users": users,
        "sessions": sessions_serialized,
        "is_admin": True,
    })


@app.post("/api/admin/users")
async def admin_create_user(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    role: str = Form(default="user"),
    access_start: str = Form(default=""),
    access_end: str = Form(default=""),
    session_duration_minutes: str = Form(default=""),
):
    user = request.state.user
    if not user or user.get("role") != "admin":
        raise HTTPException(status_code=403)
    if not username or not password:
        raise HTTPException(status_code=400, detail="Username and password required")
    duration = None
    if session_duration_minutes:
        try:
            duration = int(session_duration_minutes)
        except ValueError:
            duration = None
    result = await files_module.create_user(
        username, password, role,
        access_start or None, access_end or None, duration
    )
    return JSONResponse({"status": "ok", "user": result})


@app.put("/api/admin/users/{target_id}")
async def admin_update_user(target_id: int, request: Request):
    user = request.state.user
    if not user or user.get("role") != "admin":
        raise HTTPException(status_code=403)
    body = await request.json()
    allowed = ["is_active", "role", "access_start", "access_end", "password", "session_duration_minutes"]
    kwargs = {k: v for k, v in body.items() if k in allowed}
    result = await files_module.update_user(target_id, **kwargs)
    if not result:
        raise HTTPException(status_code=404, detail="User not found")
    if "is_active" in kwargs and not kwargs["is_active"]:
        await auth_module.invalidate_user_sessions(target_id)
        await manager.broadcast({
            "type": "session_update",
            "sessions": await auth_module.get_active_sessions()
        })
    return JSONResponse({"status": "ok"})


@app.delete("/api/admin/users/{target_id}")
async def admin_delete_user(target_id: int, request: Request):
    user = request.state.user
    if not user or user.get("role") != "admin":
        raise HTTPException(status_code=403)
    await auth_module.invalidate_user_sessions(target_id)
    await files_module.delete_user(target_id)
    return JSONResponse({"status": "ok"})


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    session_id = websocket.cookies.get("cv_session")
    if not session_id:
        await websocket.close(code=4001)
        return
    session = await auth_module.get_session(session_id)
    if not session:
        await websocket.close(code=4001)
        return

    await manager.connect(websocket, session_id)
    try:
        while True:
            data = await websocket.receive_text()
            try:
                msg = json.loads(data)
                if msg.get("type") == "ping":
                    await websocket.send_text(json.dumps({"type": "pong"}))
                    await auth_module.update_session_activity(session_id)
            except Exception:
                pass
    except WebSocketDisconnect:
        manager.disconnect(session_id)


@app.get("/manifest.json")
async def manifest():
    return JSONResponse({
        "name": "CloudVault",
        "short_name": "CloudVault",
        "description": "Shaxsiy bulut fayl xotirasi",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#080810",
        "theme_color": "#7c3aed",
        "icons": [
            {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
        ]
    })


@app.get("/sw.js")
async def service_worker():
    content = """
const CACHE_NAME = 'cloudvault-v2';
const ASSETS = ['/static/css/app.css', '/static/js/app.js', '/static/js/icons.js', '/login'];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE_NAME).then(c => c.addAll(ASSETS).catch(()=>{})));
  self.skipWaiting();
});

self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(keys =>
    Promise.all(keys.filter(k => k !== CACHE_NAME).map(k => caches.delete(k)))
  ));
  self.clients.claim();
});

self.addEventListener('fetch', e => {
  if (e.request.method !== 'GET') return;
  e.respondWith(
    fetch(e.request).catch(() => caches.match(e.request))
  );
});
"""
    return Response(content=content, media_type="application/javascript")
