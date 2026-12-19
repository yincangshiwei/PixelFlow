"""由本机宿主启动，stdout 专用于协议，第三方库的普通打印转至 stderr。"""
import argparse
import sys
from pathlib import Path


def main():
    if sys.argv[1:2] == ["--agent"]:
        # Agent 只连接已启用的桌面服务，不创建引擎或访问桌面工作区。
        from engine.agent import main as agent_main
        raise SystemExit(agent_main(sys.argv[2:]))
    parser = argparse.ArgumentParser(description="PixelFlow 本地处理服务")
    parser.add_argument("--data-dir", required=True, type=Path, help="新版独立用户数据目录")
    parser.add_argument("--resource-root", type=Path, help="runtime 和 models 的共同父目录")
    parser.add_argument("--maintenance")
    parser.add_argument("--managed", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--model", choices=["ben3", "ben2", "rmbg2"])
    args = parser.parse_args()
    # 子进程须等父引擎接管整个进程树后才能写入。父进程提早退出则管道直接结束。
    if args.managed and (not args.maintenance or sys.stdin.buffer.readline(8) != b"start\n"):
        return
    from engine.bootstrap import configure
    configure(args.data_dir, args.resource_root)
    from engine.adapters.diagnostics import configure_diagnostics
    configure_diagnostics(args.data_dir.resolve(),bool(args.maintenance))
    sink = sys.stdout.buffer
    sys.stdout = sys.stderr
    if args.maintenance:
        from core.matting.model_manager import get_matting_manager
        from engine.adapters.maintenance import run_task
        run_task(args.maintenance, args.model or get_matting_manager().get_default_model_id(), sink)
        return
    from engine.interfaces.stdio import serve
    serve(sys.stdin.buffer, sink, args.data_dir.resolve())


if __name__ == "__main__":
    main()
