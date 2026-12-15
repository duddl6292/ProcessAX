import argparse
import logging

import uvicorn


def main():
    parser = argparse.ArgumentParser(description="Run the Internal Operations Workbench demo.")
    parser.add_argument("--port",type=int,help="HTTP port (8765 by default, 8766 for --weekly-demo).")
    parser.add_argument("--host",default="127.0.0.1")
    parser.add_argument("--weekly-demo",action="store_true",help="Open a fresh, isolated weekly report demo.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    app = "opsworkbench.app:create_app"
    default_port = 8765
    if args.weekly_demo:
        from .app import create_app

        app = create_app(weekly_demo=True)
        default_port = 8766
    uvicorn.run(app,factory=not args.weekly_demo,host=args.host,
                port=default_port if args.port is None else args.port,proxy_headers=False,access_log=False)


if __name__ == "__main__":
    main()
