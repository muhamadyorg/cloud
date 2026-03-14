#!/usr/bin/env python3
"""
CloudVault — Main entry point
Usage:
    python main.py           — Start server (default port 8080)
    python main.py --port 3000
    python main.py --host 0.0.0.0 --port 8080
    python main.py --stop    — Stop running server (sends SIGTERM)
    python main.py --help    — Show this help

Environment variables:
    DATABASE_URL             — PostgreSQL connection string (required)
    UPLOAD_DIR               — Directory to store uploads (default: ./uploads)
    PORT                     — Override server port
"""

import os
import sys
import signal
import argparse
import uvicorn

def get_args():
    parser = argparse.ArgumentParser(
        description="CloudVault — Personal Cloud Storage",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument("--host", default="0.0.0.0", help="Bind host (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 5000)), help="Bind port (default: 5000 or $PORT)")
    parser.add_argument("--reload", action="store_true", help="Enable hot-reload (dev mode)")
    parser.add_argument("--stop", action="store_true", help="Stop running server")
    parser.add_argument("--workers", type=int, default=1, help="Number of workers (default: 1)")
    return parser.parse_args()


def stop_server():
    import subprocess
    result = subprocess.run(
        ["pgrep", "-f", "cloudvault/main.py"],
        capture_output=True, text=True
    )
    pids = [p for p in result.stdout.strip().split("\n") if p and p != str(os.getpid())]
    if not pids:
        print("No running CloudVault process found.")
        return
    for pid in pids:
        try:
            os.kill(int(pid), signal.SIGTERM)
            print(f"Sent SIGTERM to PID {pid}")
        except Exception as e:
            print(f"Error stopping PID {pid}: {e}")


def check_requirements():
    missing = []
    if not os.environ.get("DATABASE_URL"):
        missing.append("DATABASE_URL")
    if missing:
        print(f"❌ Missing required environment variables: {', '.join(missing)}")
        print("   Set them before starting CloudVault.")
        sys.exit(1)

    upload_dir = os.environ.get("UPLOAD_DIR", os.path.join(os.path.dirname(__file__), "uploads"))
    os.makedirs(upload_dir, exist_ok=True)
    os.environ["UPLOAD_DIR"] = upload_dir
    print(f"📦 Upload directory: {upload_dir}")


def main():
    args = get_args()

    if args.stop:
        stop_server()
        return

    check_requirements()

    print("=" * 60)
    print("  ☁️  CloudVault — Personal Cloud Storage")
    print("=" * 60)
    print(f"  🌐 URL      : http://{args.host}:{args.port}")
    print(f"  📦 Uploads  : {os.environ.get('UPLOAD_DIR', './uploads')}")
    print(f"  🗄️  Database : {os.environ.get('DATABASE_URL', 'not set')[:40]}...")
    print(f"  👤 Default  : admin / admin123 (change after first login!)")
    print("=" * 60)
    print("  Press Ctrl+C to stop")
    print()

    sys.path.insert(0, os.path.dirname(__file__))

    uvicorn.run(
        "app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        workers=args.workers if not args.reload else 1,
        log_level="info",
        access_log=True,
        app_dir=os.path.dirname(__file__),
    )


if __name__ == "__main__":
    main()
