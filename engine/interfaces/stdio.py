"""UTF-8 JSON Lines；超长行完整丢弃后继续读取下一条请求。"""
from concurrent.futures import ThreadPoolExecutor, CancelledError
from pathlib import Path
from threading import BoundedSemaphore
from threading import Lock
from typing import BinaryIO

from .protocol import MAX_BYTES, decode, encode, request_id, validate
from .service import Engine, PREVIEW_METHODS, failure


def serve(source: BinaryIO, sink: BinaryIO, data_dir: Path):
    output = Lock()

    def write(message):
        try:
            line = encode(message)
        except (ValueError, RecursionError):
            line = encode(failure(message.get("request_id"), "invalid_response",
                                  "响应过长或无法序列化，请减小单次请求范围"))
        sink.write(line)
        sink.flush()

    def publish(event):
        with output:
            write(event)

    engine = Engine(data_dir, publish)
    previews = ThreadPoolExecutor(max_workers=1, thread_name_prefix="preview")
    limit = BoundedSemaphore(32)

    def schedule(request):
        # 先校验再登记，避免无效请求撤销正在计算的同槽预览。
        key = None
        try:
            key = request_id(request)
            _, params = validate(request)
            task = engine.previews.register(params.get("slot"), params.get("revision", 0))
        except (ValueError, RecursionError) as exc:
            publish(failure(key, "invalid_request", exc, request))
            return
        except InterruptedError as exc:
            publish(failure(key, "cancelled", exc))
            return
        if not limit.acquire(blocking=False):
            engine.previews.forget(task)
            publish(failure(key, "busy", "预览排队中，请稍后刷新"))
            return
        task.future = previews.submit(engine.handle, request, task)

        def complete(done):
            engine.previews.forget(task)
            limit.release()
            try:
                publish(done.result())
            except CancelledError:
                publish(failure(key, "cancelled", "已丢弃过期预览"))
        task.future.add_done_callback(complete)

    try:
        while raw := source.readline(MAX_BYTES + 2):
            try:
                if len(raw.removesuffix(b"\n").removesuffix(b"\r")) > MAX_BYTES:
                    while raw and not raw.endswith(b"\n"):
                        raw = source.readline(MAX_BYTES + 2)
                    raise ValueError("请求超过单行长度上限")
                request = decode(raw)
            except (ValueError, RecursionError) as exc:
                publish(failure(None, "invalid_message", exc))
                continue
            if request.get("method") in PREVIEW_METHODS:
                schedule(request)
                continue
            if request.get("method") == "preview.cancel":
                # 排队任务的取消回调会立刻发布原请求的应答。
                publish(engine.handle(request))
                continue
            # 轮次的首条事件必须在启动应答之后送达。
            with output:
                write(engine.handle(request))
    finally:
        engine.previews.cancel()
        previews.shutdown(wait=True, cancel_futures=True)
        engine.close()
