import asyncio
from typing import List, Tuple, Callable, Any
from dataclasses import dataclass


@dataclass
class UploadTask:
    filename: str
    data: bytes
    user_id: int
    parent_path: str
    size: int


class SequentialUploadQueue:
    def __init__(self):
        self._queue: asyncio.Queue = asyncio.Queue()
        self._current: str = ""
        self._progress: dict = {}
        self._running = False
        self._callbacks: List[Callable] = []

    def add_callback(self, cb: Callable):
        self._callbacks.append(cb)

    async def _notify(self, event: dict):
        for cb in self._callbacks:
            try:
                await cb(event)
            except Exception:
                pass

    async def enqueue(self, tasks: List[UploadTask]):
        sorted_tasks = sorted(tasks, key=lambda t: t.size)
        for task in sorted_tasks:
            await self._queue.put(task)
            self._progress[task.filename] = {
                "filename": task.filename,
                "size": task.size,
                "status": "queued",
                "progress": 0,
            }
        await self._notify({"type": "queue_update", "queue": self.get_status()})

    async def process(self):
        from files import save_uploaded_file
        while True:
            task: UploadTask = await self._queue.get()
            self._current = task.filename
            self._progress[task.filename]["status"] = "uploading"
            await self._notify({"type": "queue_update", "queue": self.get_status()})

            try:
                result = await save_uploaded_file(
                    task.user_id, task.filename, task.parent_path, task.data
                )
                self._progress[task.filename]["status"] = "done"
                self._progress[task.filename]["progress"] = 100
                await self._notify({
                    "type": "upload_complete",
                    "file": {
                        "id": result["id"],
                        "name": result["name"],
                        "path": result["path"],
                        "size": result["size"],
                        "mime_type": result["mime_type"],
                    }
                })
            except Exception as e:
                self._progress[task.filename]["status"] = "error"
                self._progress[task.filename]["error"] = str(e)
                await self._notify({"type": "upload_error", "filename": task.filename, "error": str(e)})
            finally:
                self._queue.task_done()
                await self._notify({"type": "queue_update", "queue": self.get_status()})

    def get_status(self) -> list:
        return list(self._progress.values())

    def clear_done(self):
        self._progress = {k: v for k, v in self._progress.items() if v["status"] not in ("done", "error")}

    async def start(self):
        if not self._running:
            self._running = True
            asyncio.create_task(self.process())


upload_queue = SequentialUploadQueue()
