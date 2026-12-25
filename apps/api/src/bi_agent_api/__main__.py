"""Run the API with the configured uvicorn host and port."""

import uvicorn

from bi_agent_api.app import create_app
from bi_agent_api.settings import Settings


def main() -> None:
    settings = Settings.from_env()
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
    )


if __name__ == "__main__":
    main()
