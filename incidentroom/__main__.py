"""Start the application: python -m incidentroom [--port 8000]"""
import argparse

import uvicorn

from .api import create_app


def main():
    ap = argparse.ArgumentParser(prog="incidentroom")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args()
    print(f"IncidentRoom: http://127.0.0.1:{args.port}  (demo users: ana, ravi, vera; password in .env.example)")
    uvicorn.run(create_app(), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
