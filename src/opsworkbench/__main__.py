import argparse
import logging

import uvicorn


def main():
    parser = argparse.ArgumentParser(description="Run the Internal Operations Workbench demo.")
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--host",default="127.0.0.1")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    uvicorn.run("opsworkbench.app:create_app",factory=True,host=args.host,port=args.port,
                proxy_headers=False,access_log=False)


if __name__ == "__main__":
    main()
