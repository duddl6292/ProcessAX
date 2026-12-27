import argparse
import logging

import uvicorn


def main():
    parser = argparse.ArgumentParser(description="Run the Internal Operations Workbench demo.")
    parser.add_argument("--port",type=int,help="HTTP port (8765 normally, 8766 for weekly, 8767 for decision demo).")
    parser.add_argument("--host",default="127.0.0.1")
    demo_modes = parser.add_mutually_exclusive_group()
    demo_modes.add_argument("--weekly-demo",action="store_true",help="Open a fresh, isolated weekly report demo.")
    demo_modes.add_argument("--decision-demo",action="store_true",help="Show two requests for the last available monitor.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    app = "opsworkbench.app:create_app"
    default_port = 8765
    demo = args.weekly_demo or args.decision_demo
    if demo:
        from .app import create_app

        app = create_app(weekly_demo=args.weekly_demo, decision_demo=args.decision_demo)
        default_port = 8767 if args.decision_demo else 8766
    uvicorn.run(app,factory=not demo,host=args.host,
                port=default_port if args.port is None else args.port,proxy_headers=False,access_log=False)


if __name__ == "__main__":
    main()
